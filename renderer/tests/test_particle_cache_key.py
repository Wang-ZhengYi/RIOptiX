from __future__ import annotations

import json
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np


SCRIPTS = Path(__file__).resolve().parents[2] / "app"
sys.path.insert(0, str(SCRIPTS))

from particle_cache import (  # noqa: E402
    _build_density_proxy,
    _cache_metadata,
    _hash_indices_u32,
    _valid_cache,
    prepare_particle_cache,
)


def main() -> None:
    # Sequential source IDs must be thoroughly decorrelated.  This catches the
    # former linear hash whose threshold mask became a visible Cartesian grid.
    hashes = _hash_indices_u32(0, 200_000)
    assert hashes.dtype == np.uint32
    assert np.array_equal(hashes, _hash_indices_u32(0, 200_000)), "LOD hash is not deterministic"
    selected = hashes <= np.uint32(round(0.05 * (2**32 - 1)))
    for lag in (1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024):
        correlation = np.corrcoef(selected[:-lag], selected[lag:])[0, 1]
        assert abs(float(correlation)) < 0.02, \
            f"LOD hash retains index correlation at lag {lag}"

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        source = root / "particles.bin"
        source.write_bytes(struct.pack("<i4f", 1, 1.0, 2.0, 3.0, 4.0))
        cache = root / "particles_path_lod.bin"
        cache.write_bytes(struct.pack("<i", 2) + bytes(32))
        metadata_path = cache.with_suffix(".json")

        path_a = np.asarray([[1, 2, 3], [4, 5, 6]], dtype=np.float32)
        path_b = np.asarray([[1, 2, 3], [4, 5, 7]], dtype=np.float32)
        expected_a = _cache_metadata(source, path_a)
        expected_b = _cache_metadata(source, path_b)

        legacy = dict(expected_a, sample=0.05, delta_cutoff=-0.2)
        metadata_path.write_text(json.dumps(legacy), encoding="utf-8")

        assert _valid_cache(cache, metadata_path, expected_a), "display-only legacy keys invalidated the cache"
        assert not _valid_cache(cache, metadata_path, expected_b), "camera path change did not invalidate the cache"
        assert "sample" not in expected_a and "delta_cutoff" not in expected_a

        # Delta is a reversible display control: even an aggressive threshold
        # must not permanently delete low-density records from the path cache.
        records = np.zeros((1000, 4), dtype="<f4")
        records[:, :3] = np.linspace(0.0, 1.0, len(records), dtype=np.float32)[:, None]
        records[:500, 3] = 0.1
        records[500:, 3] = 10.0
        source = root / "reversible.bin"
        with source.open("wb") as handle:
            handle.write(struct.pack("<i", len(records)))
            records.tofile(handle)
        camera = np.asarray([[0.5, 0.5, 0.5]], dtype=np.float32)
        result = prepare_particle_cache(source, root / "cache", 1.0, 0.5,
                                        camera_points=camera, halo=(0.5, 0.5, 0.5))
        count = struct.unpack("<i", result.read_bytes()[:4])[0]
        cached = np.memmap(result, dtype="<f4", mode="r", offset=4, shape=(count, 4))
        assert np.any(cached[:, 3] == np.float32(0.1)), "delta was baked into the cache"
        assert np.any(cached[:, 3] == np.float32(10.0)), "raw density was not preserved"
        metadata = json.loads(result.with_suffix(".json").read_text(encoding="utf-8"))
        assert abs(float(metadata["mean_density"]) - 5.05) < 1e-5
        del cached
        same = prepare_particle_cache(source, root / "cache", 0.05, -0.99,
                                      camera_points=camera, halo=(0.5, 0.5, 0.5))
        assert same == result, "display controls unexpectedly changed the cache path"

        # The opening halo core must survive both the generic path LOD and the
        # dense-node cap.  Use deliberately extreme density so this fails if
        # the 10 Mpc/h override is applied before (rather than after) that cap.
        core = np.zeros((4096, 4), dtype="<f4")
        core[:, :3] = np.linspace(120.0, 130.0, len(core), dtype=np.float32)[:, None]
        core[:, 3] = 1.0
        core[-1, 3] = 1000.0
        core_path = root / "halo_core.bin"
        with core_path.open("wb") as handle:
            handle.write(struct.pack("<i", len(core)))
            core.tofile(handle)
        no_focus_cache = prepare_particle_cache(
            core_path, root / "no_focus_cache", 1.0, -0.2,
            camera_points=np.asarray([[125, 125, 125]], dtype=np.float32),
        )
        no_focus_count = struct.unpack("<i", no_focus_cache.read_bytes()[:4])[0]
        assert no_focus_count < len(core), \
            "camera path without a parsed CSV focus created a default 100% sphere"
        core_cache = prepare_particle_cache(
            core_path, root / "halo_cache", 1.0, -0.2,
            camera_points=np.asarray([[125, 125, 125]], dtype=np.float32),
            focus_points=np.asarray([[125, 125, 125]], dtype=np.float32),
        )
        core_count = struct.unpack("<i", core_cache.read_bytes()[:4])[0]
        assert core_count == len(core), "halo core inside 10 Mpc/h is not retained at 100%"

        # A partially populated "full" density volume must use its complete
        # companion as a spatial proxy instead of preserving zero-density slabs.
        proxy = np.zeros((4096, 4), dtype="<f4")
        coordinates = np.linspace(0.0, 249.0, 16, dtype=np.float32)
        proxy[:, :3] = np.asarray(np.meshgrid(coordinates, coordinates, coordinates,
                                             indexing="ij")).reshape(3, -1).T
        proxy[:, 3] = 1.0 + proxy[:, 0] / 250.0
        full = np.repeat(proxy, 4, axis=0)
        full[:, :3] += np.tile(np.asarray([[0, 0, 0], [.1, 0, 0], [0, .1, 0], [0, 0, .1]],
                                         dtype=np.float32), (len(proxy), 1))
        full[:, 3] = 0.0
        full[::8, 3] = 10.0
        full_path = root / "grid_full_density.bin"
        proxy_path = root / "grid_density.bin"
        for path, values in ((full_path, full), (proxy_path, proxy)):
            with path.open("wb") as handle:
                handle.write(struct.pack("<i", len(values)))
                values.tofile(handle)
        normalized_proxy, _ = _build_density_proxy(proxy_path)
        assert abs(float(np.mean(normalized_proxy, dtype=np.float64)) - 1.0) < 1e-5, \
            "log-smoothed density contrast no longer has physical mean 1"
        reconstructed = prepare_particle_cache(
            full_path, root / "reconstructed", 1.0, -0.2,
            camera_points=np.asarray([[125, 125, 125]], dtype=np.float32),
            halo=(125, 125, 125),
        )
        rebuilt_count = struct.unpack("<i", reconstructed.read_bytes()[:4])[0]
        rebuilt = np.memmap(reconstructed, dtype="<f4", mode="r", offset=4,
                            shape=(rebuilt_count, 4))
        rebuilt_values = np.asarray(rebuilt).copy()
        reconstructed_source_rows = np.any(
            np.min(np.abs(rebuilt_values[:, :3, None] - coordinates[None, None, :]), axis=2) > 0.05,
            axis=1,
        )
        assert np.any(reconstructed_source_rows), "zero-density source rows were not reconstructed"
        assert np.all(rebuilt_values[:, 3] > 0), "reconstructed cache still contains zero-density holes"
        rebuilt_metadata = json.loads(reconstructed.with_suffix(".json").read_text(encoding="utf-8"))
        assert rebuilt_metadata["density_encoding"] == "reconstructed_contrast"
        assert rebuilt_metadata["mean_density"] == 1.0
        del rebuilt

    print("particle cache key OK")


if __name__ == "__main__":
    main()
