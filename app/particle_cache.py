"""Build a deterministic path-aware cache for very large density files."""
from __future__ import annotations

import os
import hashlib
import json
import struct
from pathlib import Path
from typing import Callable

import numpy as np


ALGORITHM_VERSION = "pathlod_v11_csv_focus_regions"
BOX_SIZE = 250.0
PROXY_GRID_SIZE = 96


def _hash_indices_u32(start: int, end: int) -> np.ndarray:
    """Return a deterministic avalanche hash for sequential particle IDs.

    The source volume is stored in a spatially coherent order.  A linear
    congruential mapping of those IDs therefore leaves visible lattice bands
    after threshold sampling.  This reversible-style integer finalizer mixes
    every input bit while keeping the temporary array at four bytes per row.
    """
    values = np.arange(start, end, dtype=np.uint32)
    values ^= values >> np.uint32(16)
    values *= np.uint32(0x7FEB352D)
    values ^= values >> np.uint32(15)
    values *= np.uint32(0x846CA68B)
    values ^= values >> np.uint32(16)
    return values


def cache_name(source: Path, sample: float = 0.0, delta_cutoff: float = 0.0,
               camera_points: np.ndarray | None = None) -> str:
    """Use one stable cache filename per source; metadata decides when it is rebuilt."""
    del sample, delta_cutoff, camera_points
    return f"{source.stem}_path_lod.bin"


def _valid_cache(path: Path, metadata_path: Path | None = None,
                 expected: dict[str, object] | None = None) -> bool:
    # Do not reopen a finished cache here. On this Windows installation the
    # packaged GUI can receive a transient sharing denial while antivirus is
    # inspecting the file, which previously triggered a needless 7.25 GiB
    # rescan. The native renderer performs the strict header/length check just
    # before GPU upload; here an atomic-renamed, record-aligned file is enough.
    try:
        size = path.stat().st_size
        aligned = size >= 36 and (size - 4) % 16 == 0
        if not aligned or metadata_path is None or expected is None:
            return aligned
        actual = json.loads(metadata_path.read_text(encoding="utf-8"))
        # Compare only fields that define the prepared particle content.  Older
        # metadata may contain display controls such as sample/delta_cutoff;
        # those extra keys must not invalidate an otherwise reusable cache.
        return all(actual.get(key) == value for key, value in expected.items())
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False


def _density_companion(source: Path) -> Path | None:
    suffix = "_full_density.bin"
    if not source.name.endswith(suffix):
        return None
    candidate = source.with_name(source.name.removesuffix(suffix) + "_density.bin")
    return candidate if candidate.is_file() else None


def _cache_metadata(source: Path, signature_points: np.ndarray) -> dict[str, object]:
    stat = source.stat()
    digest = hashlib.sha1(np.asarray(signature_points, dtype="<f4").tobytes()).hexdigest()
    metadata: dict[str, object] = {
        "algorithm": ALGORITHM_VERSION,
        "source": str(source.resolve()),
        "source_size": stat.st_size,
        "source_mtime_ns": stat.st_mtime_ns,
        "camera_path_sha1": digest,
        "box_size": BOX_SIZE,
    }
    companion = _density_companion(source)
    if companion is not None:
        companion_stat = companion.stat()
        metadata.update({
            "density_proxy": str(companion.resolve()),
            "density_proxy_size": companion_stat.st_size,
            "density_proxy_mtime_ns": companion_stat.st_mtime_ns,
        })
    return metadata


def _lod_signature_points(camera_points: np.ndarray | None,
                          focus_points: np.ndarray | None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return bounded camera/focus samples and their cache signature payload."""
    anchors = np.empty((0, 3), dtype=np.float32)
    if camera_points is not None:
        points = np.asarray(camera_points, dtype=np.float32).reshape(-1, 3)
        points = points[np.all(np.isfinite(points), axis=1)]
        if len(points):
            take = np.linspace(0, len(points) - 1, min(32, len(points)), dtype=np.int64)
            anchors = points[take]
    focuses = np.empty((0, 3), dtype=np.float32)
    if focus_points is not None:
        points = np.asarray(focus_points, dtype=np.float32).reshape(-1, 3)
        points = points[np.all(np.isfinite(points), axis=1)]
        if len(points):
            # Repeated halox/y/z columns are common.  Deduplicate before the
            # bounded sampling so one tracked halo does not crowd out another.
            points = np.unique(np.round(points, decimals=5), axis=0).astype(np.float32)
            take = np.linspace(0, len(points) - 1, min(16, len(points)), dtype=np.int64)
            focuses = points[take]
    signature = np.vstack((anchors, focuses)) if len(focuses) else anchors
    return anchors, focuses, signature


def cache_matches_lod(path: Path, source: Path,
                      camera_points: np.ndarray | None = None,
                      focus_points: np.ndarray | None = None) -> bool:
    """Check that a prepared cache belongs to the currently uploaded CSV path."""
    _anchors, focuses, signature = _lod_signature_points(camera_points, focus_points)
    expected = dict(_cache_metadata(Path(source), signature), focus_count=int(len(focuses)))
    return _valid_cache(Path(path), Path(path).with_suffix(".json"), expected)


def _build_density_proxy(path: Path) -> tuple[np.ndarray, float]:
    """Build a smooth periodic spatial density field from a complete companion."""
    with path.open("rb") as handle:
        count = struct.unpack("<i", handle.read(4))[0]
    if count <= 1 or path.stat().st_size != 4 + count * 16:
        raise ValueError("完整密度代理文件格式或长度无效")
    records = np.memmap(path, dtype="<f4", mode="r", offset=4, shape=(count, 4))
    grid_cells = PROXY_GRID_SIZE ** 3
    sums = np.zeros(grid_cells, dtype=np.float64)
    counts = np.zeros(grid_cells, dtype=np.int64)
    density_sum, density_count = 0.0, 0
    chunk = 1_000_000
    for start in range(0, count, chunk):
        block = np.asarray(records[start:min(count, start + chunk)])
        valid = np.all(np.isfinite(block), axis=1) & (block[:, 3] > 0.0)
        if not np.any(valid):
            continue
        position = np.mod(block[valid, :3], BOX_SIZE)
        density = block[valid, 3].astype(np.float64)
        density_sum += float(density.sum(dtype=np.float64))
        density_count += len(density)
        cell = np.floor(position * (PROXY_GRID_SIZE / BOX_SIZE)).astype(np.int64)
        cell = np.minimum(cell, PROXY_GRID_SIZE - 1)
        flat = (cell[:, 0] * PROXY_GRID_SIZE + cell[:, 1]) * PROXY_GRID_SIZE + cell[:, 2]
        sums += np.bincount(flat, weights=density, minlength=grid_cells)
        counts += np.bincount(flat, minlength=grid_cells)
    del records
    mean_density = density_sum / max(1, density_count)
    grid = np.zeros(grid_cells, dtype=np.float32)
    occupied = counts > 0
    grid[occupied] = (sums[occupied] / counts[occupied] / max(mean_density, 1e-20)).astype(np.float32)
    grid = grid.reshape((PROXY_GRID_SIZE,) * 3)
    known = grid > 0
    # Periodic neighbour diffusion fills sampling holes without creating a hard
    # Cartesian boundary. The final log-space blur makes trilinear lookup smooth.
    for _ in range(12):
        if np.all(known):
            break
        neighbour_sum = np.zeros_like(grid)
        neighbour_count = np.zeros_like(grid, dtype=np.int16)
        for axis in range(3):
            for shift in (-1, 1):
                shifted = np.roll(grid, shift, axis=axis)
                available = np.roll(known, shift, axis=axis)
                neighbour_sum += np.where(available, shifted, 0.0)
                neighbour_count += available
        fill = ~known & (neighbour_count > 0)
        grid[fill] = neighbour_sum[fill] / neighbour_count[fill]
        known[fill] = True
    grid[~known] = 0.01
    log_grid = np.log(np.maximum(grid, 1e-4))
    smooth = np.zeros_like(log_grid)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                smooth += np.roll(log_grid, (dx, dy, dz), axis=(0, 1, 2))
    proxy = np.exp(smooth / 27.0).astype(np.float32)
    # Log-space smoothing preserves filament topology but lowers the arithmetic
    # mean (Jensen's inequality).  Delta is defined against mean density, so a
    # proxy labelled as contrast must be renormalized back to <rho>/<rho>=1.
    # Without this step the default delta=-0.2 threshold discarded nearly the
    # entire filament network and left only isolated halo nodes in far views.
    proxy_mean = float(np.mean(proxy, dtype=np.float64))
    if np.isfinite(proxy_mean) and proxy_mean > 1e-20:
        proxy /= proxy_mean
    return proxy, mean_density


def _sample_density_proxy(grid: np.ndarray, positions: np.ndarray) -> np.ndarray:
    """Trilinearly sample a periodic density-contrast grid."""
    scaled = np.mod(positions, BOX_SIZE) * (PROXY_GRID_SIZE / BOX_SIZE)
    base = np.floor(scaled).astype(np.int64)
    fraction = scaled - base
    upper = (base + 1) % PROXY_GRID_SIZE
    base %= PROXY_GRID_SIZE
    result = np.zeros(len(positions), dtype=np.float32)
    for ox in (0, 1):
        wx = fraction[:, 0] if ox else 1.0 - fraction[:, 0]
        ix = upper[:, 0] if ox else base[:, 0]
        for oy in (0, 1):
            wy = fraction[:, 1] if oy else 1.0 - fraction[:, 1]
            iy = upper[:, 1] if oy else base[:, 1]
            for oz in (0, 1):
                wz = fraction[:, 2] if oz else 1.0 - fraction[:, 2]
                iz = upper[:, 2] if oz else base[:, 2]
                result += (wx * wy * wz * grid[ix, iy, iz]).astype(np.float32)
    return np.maximum(result, np.float32(1e-4))


def _remove_obsolete_source_caches(cache_dir: Path, source: Path, keep: set[Path]) -> None:
    """Delete only superseded cache artifacts belonging to this exact source stem."""
    prefix = source.stem + "_"
    for candidate in cache_dir.glob(prefix + "*"):
        if candidate in keep or not candidate.is_file():
            continue
        if candidate.suffix.lower() in {".bin", ".json", ".building", ".tmp"}:
            try:
                candidate.unlink()
            except OSError:
                pass


def prepare_particle_cache(source: Path, cache_dir: Path, sample: float, delta_cutoff: float,
                           progress: Callable[[float, str], None] | None = None,
                           camera_points: np.ndarray | None = None,
                           halo: tuple[float, float, float] | None = None,
                           focus_points: np.ndarray | None = None) -> Path:
    """Return a compact path-aware LOD cache for a large particle file.

    Particles near the camera path, the tracked halo, and dense web nodes receive
    progressively higher deterministic sample probabilities. Distant low-density
    particles remain as a sparse context layer instead of consuming equal GPU work.
    """
    source, cache_dir = Path(source), Path(cache_dir)
    # Display sampling and delta transparency are deliberately applied later by
    # the native renderer. Baking either into this reusable cache makes GUI
    # changes irreversible and can carve axis-aligned holes out of the web.
    del sample, delta_cutoff
    # ``halo`` remains a compatibility input for older callers, but the GUI
    # only supplies focus_points parsed from an explicitly uploaded CSV.
    if focus_points is None and halo is not None:
        focus_points = np.asarray(halo, dtype=np.float32).reshape(1, 3)
    anchors, focuses, signature_points = _lod_signature_points(camera_points, focus_points)
    cache_dir.mkdir(parents=True, exist_ok=True)
    output = cache_dir / cache_name(source, camera_points=signature_points)
    metadata_path = output.with_suffix(".json")
    # Cache invalidation is deliberately limited to the source data and camera
    # path/focus signature.  Render/display controls reuse the prepared data.
    expected_metadata = dict(_cache_metadata(source, signature_points), focus_count=int(len(focuses)))
    if _valid_cache(output, metadata_path, expected_metadata):
        _remove_obsolete_source_caches(cache_dir, source, {output, metadata_path})
        if progress:
            progress(100.0, f"复用相机路径 LOD 缓存 · {output.stat().st_size / 1048576:.1f} MiB")
        return output

    with source.open("rb") as handle:
        count = struct.unpack("<i", handle.read(4))[0]
    if count <= 1 or source.stat().st_size != 4 + count * 16:
        raise ValueError("粒子数据格式或文件长度无效")

    records = np.memmap(source, dtype="<f4", mode="r", offset=4, shape=(count, 4))
    chunk = 2_000_000
    density_sum, density_count = 0.0, 0
    for start in range(0, count, chunk):
        rho = np.asarray(records[start:min(count, start + chunk), 3], dtype=np.float64)
        valid = np.isfinite(rho) & (rho > 0)
        density_sum += float(rho[valid].sum(dtype=np.float64))
        density_count += int(valid.sum())
        if progress:
            progress(45.0 * min(count, start + chunk) / count, "扫描平均密度")
    mean_density = density_sum / max(1, density_count)
    companion = _density_companion(source)
    incomplete_density = density_count < count * 0.95
    density_proxy = None
    if incomplete_density and companion is not None:
        if progress:
            progress(45.0, "检测到不完整密度体，正在重建连续密度场")
        density_proxy, _ = _build_density_proxy(companion)

    building = output.with_suffix(output.suffix + ".building")
    selected = 0
    with building.open("wb") as target:
        target.write(struct.pack("<i", 0))
        # Fixed geometry LOD: GUI sampling remains a cheap second-stage control
        # and never forces this expensive source scan to run again.
        base_rate = .025
        for start in range(0, count, chunk):
            end = min(count, start + chunk)
            block = np.asarray(records[start:end])
            # Avalanche-mixed IDs behave like stable blue-noise threshold
            # samples even when source indices follow a Cartesian grid.  The
            # old linear congruential hash exposed that grid as missing blocks
            # in distant video frames.
            hashed = _hash_indices_u32(start, end)
            valid = np.all(np.isfinite(block[:, :3]), axis=1)
            rates = np.full(end - start, max(.006, base_rate * .32), dtype=np.float32)
            positions = block[:, :3]
            periodic_positions = np.mod(positions, BOX_SIZE)
            if len(anchors):
                distance2 = np.full(end - start, np.inf, dtype=np.float32)
                for anchor in anchors:
                    delta = np.abs(periodic_positions - np.mod(anchor, BOX_SIZE))
                    delta = np.minimum(delta, BOX_SIZE - delta)
                    distance2 = np.minimum(distance2, np.einsum("ij,ij->i", delta, delta))
                rates = np.where(distance2 < 110.0**2, np.maximum(rates, base_rate), rates)
                rates = np.where(distance2 < 55.0**2, np.maximum(rates, max(.10, base_rate * 2.0)), rates)
                rates = np.where(distance2 < 24.0**2, np.maximum(rates, max(.22, base_rate * 4.0)), rates)
            focus_distance2 = None
            if len(focuses):
                focus_distance2 = np.full(end - start, np.inf, dtype=np.float32)
                for focus in focuses:
                    focus_delta = np.abs(periodic_positions - np.mod(focus, BOX_SIZE))
                    focus_delta = np.minimum(focus_delta, BOX_SIZE - focus_delta)
                    focus_distance2 = np.minimum(
                        focus_distance2, np.einsum("ij,ij->i", focus_delta, focus_delta))
                rates = np.where(focus_distance2 < 42.0**2, np.maximum(rates, .18), rates)
                rates = np.where(focus_distance2 < 18.0**2, np.maximum(rates, .42), rates)
                rates = np.where(focus_distance2 <= 10.0**2, 1.0, rates)
            if density_proxy is not None:
                # Select only the largest rate any density class can receive,
                # then reconstruct density for those candidates. This avoids
                # evaluating a 96^3 field for all 768^3 source particles.
                candidate_rates = np.maximum(rates, .06)
                candidate = valid & (hashed.astype(np.float64) <=
                                     candidate_rates.astype(np.float64) * float(2**32 - 1))
                candidate_indices = np.flatnonzero(candidate)
                contrast = np.empty(end - start, dtype=np.float32)
                contrast.fill(np.nan)
                if len(candidate_indices):
                    contrast[candidate_indices] = _sample_density_proxy(
                        density_proxy, positions[candidate_indices])
            else:
                valid &= np.isfinite(block[:, 3]) & (block[:, 3] > 0.0)
                contrast = block[:, 3] / max(mean_density, 1e-20)
            # Filaments (roughly 0.8–8 times the mean density) carry the web
            # silhouette, so preserve them more heavily than remote background.
            rates = np.where((contrast >= .8) & (contrast < 2.0), np.maximum(rates, .12), rates)
            rates = np.where((contrast >= 2.0) & (contrast < 8.0), np.maximum(rates, .16), rates)
            # Dense nodes need fewer samples: additive splats otherwise become
            # white blobs and conceal their internal web structure.
            rates = np.where(contrast >= 8.0, np.minimum(rates, .025), rates)
            rates = np.where(contrast >= 32.0, np.minimum(rates, .008), rates)
            # The opening shot resolves the selected halo itself.  Reapply the
            # core override after density LOD so even its densest particles are
            # retained at 100%; surrounding/far particles stay path-LOD sampled.
            if focus_distance2 is not None:
                rates = np.where(focus_distance2 <= 10.0**2, 1.0, rates)
            limits = rates.astype(np.float64) * float(2**32 - 1)
            keep = valid & (hashed.astype(np.float64) <= limits)
            kept = np.ascontiguousarray(block[keep], dtype="<f4")
            # Preserve raw density so delta_cutoff remains reversible. The
            # renderer performs the logarithmic colour/opacity transfer.
            if density_proxy is not None:
                kept[:, 3] = contrast[keep]
            kept.tofile(target)
            selected += int(kept.shape[0])
            if progress:
                progress(45.0 + 55.0 * end / count, f"筛选粒子 {selected:,}")
        target.seek(0)
        target.write(struct.pack("<i", selected))
    if selected < 2:
        raise ValueError("δ 阈值和采样率筛选后没有足够粒子")
    os.replace(building, output)
    metadata_building = metadata_path.with_suffix(metadata_path.suffix + ".building")
    actual_metadata = dict(
        expected_metadata,
        mean_density=1.0 if density_proxy is not None else float(mean_density),
        density_encoding="reconstructed_contrast" if density_proxy is not None else "raw",
        source_positive_fraction=float(density_count / count),
    )
    metadata_building.write_text(json.dumps(actual_metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(metadata_building, metadata_path)
    _remove_obsolete_source_caches(cache_dir, source, {output, metadata_path})
    del records
    return output
