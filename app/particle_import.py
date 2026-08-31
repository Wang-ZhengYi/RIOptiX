"""Import table-style particle sources into RIOptiX's compact density binary."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import struct
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Iterator

import numpy as np


SUPPORTED_SUFFIXES = {".bin", ".csv", ".tsv", ".dat", ".txt", ".h5", ".hdf5", ".fit", ".fits"}
TEXT_SUFFIXES = {".csv", ".tsv", ".dat", ".txt"}


class ParticleImportError(ValueError):
    """A source exists but cannot be interpreted as an XYZ particle table."""


@dataclass(frozen=True)
class ParticleSchema:
    kind: str
    count: int
    columns: tuple[str, ...]
    x: str
    y: str
    z: str
    density: str | None
    density_mode: str
    locator: str

    @property
    def description(self) -> str:
        density = self.density or "常数 1"
        return f"{self.kind.upper()} · {self.count if self.count else '未知'} 行 · XYZ=({self.x}, {self.y}, {self.z}) · density={density}"


_AXIS_ALIASES = {
    "x": {"x", "px", "posx", "positionx", "coordx", "coordinatex", "xcoord", "xposition"},
    "y": {"y", "py", "posy", "positiony", "coordy", "coordinatey", "ycoord", "yposition"},
    "z": {"z", "pz", "posz", "positionz", "coordz", "coordinatez", "zcoord", "zposition"},
}
_DENSITY_ALIASES = {"rho", "density", "dens", "mass", "weight", "intensity", "scalar", "value"}
_DELTA_ALIASES = {"delta", "densitycontrast", "overdensity"}


def _normalise_name(value: object) -> str:
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return re.sub(r"[^a-z0-9]+", "", str(value).strip().lower())


def _resolve_columns(names: list[object], kind: str, count: int, locator: dict[str, object]) -> ParticleSchema:
    display = [str(name.decode("utf-8", errors="replace") if isinstance(name, bytes) else name).strip() for name in names]
    normalised: dict[str, str] = {}
    for name in display:
        key = _normalise_name(name)
        if key and key not in normalised:
            normalised[key] = name
    axes: dict[str, str] = {}
    for axis, aliases in _AXIS_ALIASES.items():
        matches = [normalised[name] for name in aliases if name in normalised]
        if not matches:
            available = ", ".join(display[:24]) or "（空表头）"
            raise ParticleImportError(f"无法从表头识别 {axis.upper()} 坐标列。可用列：{available}")
        axes[axis] = matches[0]
    if len(set(axes.values())) != 3:
        raise ParticleImportError("X/Y/Z 坐标列发生冲突，请使用独立的坐标列名。")
    density = next((normalised[name] for name in _DENSITY_ALIASES if name in normalised), None)
    density_mode = "rho"
    if density is None:
        density = next((normalised[name] for name in _DELTA_ALIASES if name in normalised), None)
        density_mode = "delta" if density else "constant"
    return ParticleSchema(kind, int(count), tuple(display), axes["x"], axes["y"], axes["z"],
                          density, density_mode, json.dumps(locator, ensure_ascii=False, sort_keys=True))


def _validate_density_bin(path: Path) -> ParticleSchema:
    try:
        with path.open("rb") as handle:
            raw = handle.read(4)
        if len(raw) != 4:
            raise ParticleImportError("二进制粒子文件缺少 int32 数量头。")
        count = struct.unpack("<i", raw)[0]
        if count <= 0 or path.stat().st_size != 4 + count * 16:
            raise ParticleImportError("BIN 必须是 int32(N) + N×float32[x,y,z,rho]。")
        return ParticleSchema("bin", count, ("x", "y", "z", "rho"), "x", "y", "z", "rho", "rho", "{}")
    except OSError as exc:
        raise ParticleImportError(f"无法读取二进制粒子文件：{exc}") from exc


def _text_header(path: Path) -> tuple[list[str], int, str]:
    try:
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
            for line_number, line in enumerate(handle):
                stripped = line.strip()
                if not stripped:
                    continue
                candidate = stripped[1:].strip() if stripped.startswith("#") else stripped
                if "," in candidate:
                    delimiter = ","
                    names = next(csv.reader([candidate], delimiter=delimiter))
                elif "\t" in candidate:
                    delimiter = "\t"
                    names = next(csv.reader([candidate], delimiter=delimiter))
                elif ";" in candidate:
                    delimiter = ";"
                    names = next(csv.reader([candidate], delimiter=delimiter))
                else:
                    delimiter = "whitespace"
                    names = re.split(r"\s+", candidate)
                try:
                    _resolve_columns(names, "text", 0, {})
                    return [name.strip().strip("\"'") for name in names], line_number, delimiter
                except ParticleImportError:
                    if not stripped.startswith("#"):
                        raise
            raise ParticleImportError("文本粒子文件中没有可识别的表头。")
    except UnicodeError as exc:
        raise ParticleImportError(f"文本编码无法读取：{exc}") from exc


def _inspect_text(path: Path) -> ParticleSchema:
    names, header_line, delimiter = _text_header(path)
    return _resolve_columns(names, "text", 0, {"header_line": header_line, "delimiter": delimiter})


def _require_h5py():
    try:
        import h5py  # type: ignore
        return h5py
    except ImportError as exc:
        raise ParticleImportError("缺少 HDF5 组件 h5py；请重新安装完整版 RIOptiX。") from exc


def _inspect_hdf5(path: Path) -> ParticleSchema:
    h5py = _require_h5py()
    candidates: list[ParticleSchema] = []
    with h5py.File(path, "r") as source:
        def inspect_dataset(name, dataset) -> None:
            if not isinstance(dataset, h5py.Dataset) or not dataset.shape:
                return
            if dataset.dtype.names:
                try:
                    candidates.append(_resolve_columns(list(dataset.dtype.names), "hdf5", len(dataset),
                                                       {"layout": "compound", "path": dataset.name}))
                except ParticleImportError:
                    pass
            if len(dataset.shape) == 2:
                for attribute in ("columns", "column_names", "fields", "header"):
                    if attribute not in dataset.attrs:
                        continue
                    names = list(np.asarray(dataset.attrs[attribute]).reshape(-1))
                    if len(names) != dataset.shape[1]:
                        continue
                    try:
                        candidates.append(_resolve_columns(names, "hdf5", dataset.shape[0],
                                                           {"layout": "matrix", "path": dataset.name}))
                    except ParticleImportError:
                        pass
        source.visititems(inspect_dataset)
        groups = [source]
        source.visititems(lambda _name, value: groups.append(value) if isinstance(value, h5py.Group) else None)
        for group in groups:
            datasets = {key: value for key, value in group.items()
                        if isinstance(value, h5py.Dataset) and len(value.shape) == 1}
            if not datasets:
                continue
            lengths = {len(value) for value in datasets.values()}
            if len(lengths) != 1:
                continue
            try:
                candidates.append(_resolve_columns(list(datasets), "hdf5", lengths.pop(),
                                                   {"layout": "group", "path": group.name}))
            except ParticleImportError:
                pass
    if not candidates:
        raise ParticleImportError("HDF5 中未找到带可识别 X/Y/Z 表头的复合表、二维表或同组一维数据集。")
    return max(candidates, key=lambda item: item.count)


def _require_fits():
    try:
        from astropy.io import fits  # type: ignore
        return fits
    except ImportError as exc:
        raise ParticleImportError("缺少 FITS 组件 astropy；请重新安装完整版 RIOptiX。") from exc


def _inspect_fits(path: Path) -> ParticleSchema:
    fits = _require_fits()
    with fits.open(path, memmap=True, lazy_load_hdus=True) as source:
        for index, hdu in enumerate(source):
            names = list(getattr(getattr(hdu, "columns", None), "names", None) or [])
            data = getattr(hdu, "data", None)
            if not names or data is None:
                continue
            try:
                return _resolve_columns(names, "fits", len(data), {"hdu": index})
            except ParticleImportError:
                continue
    raise ParticleImportError("FITS 中没有带可识别 X/Y/Z 表头的二进制表或 ASCII 表。")


def inspect_particle_source(path: Path) -> ParticleSchema:
    path = Path(path).expanduser()
    if not path.is_file():
        raise ParticleImportError(f"粒子数据文件不存在：{path}")
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ParticleImportError(f"不支持 {suffix or '无扩展名'}；请选择 BIN/HDF5/H5/FIT/FITS/CSV/TSV/DAT/TXT。")
    if suffix == ".bin":
        return _validate_density_bin(path)
    if suffix in TEXT_SUFFIXES:
        return _inspect_text(path)
    if suffix in {".h5", ".hdf5"}:
        return _inspect_hdf5(path)
    return _inspect_fits(path)


def _column_indices(schema: ParticleSchema) -> tuple[int, int, int, int | None]:
    return (schema.columns.index(schema.x), schema.columns.index(schema.y), schema.columns.index(schema.z),
            schema.columns.index(schema.density) if schema.density else None)


def _compose_chunk(x, y, z, density, density_mode: str) -> np.ndarray:
    arrays = [np.asarray(value, dtype=np.float32).reshape(-1) for value in (x, y, z)]
    length = len(arrays[0])
    if any(len(value) != length for value in arrays):
        raise ParticleImportError("X/Y/Z 坐标列长度不一致。")
    if density is None:
        rho = np.ones(length, dtype=np.float32)
    else:
        rho = np.asarray(density, dtype=np.float32).reshape(-1)
        if len(rho) != length:
            raise ParticleImportError("密度列与坐标列长度不一致。")
        if density_mode == "delta":
            rho = np.maximum(np.float32(1e-12), rho + np.float32(1.0))
    result = np.column_stack((*arrays, rho)).astype("<f4", copy=False)
    invalid_xyz = ~np.all(np.isfinite(result[:, :3]), axis=1)
    invalid_rho = ~np.isfinite(result[:, 3]) | (result[:, 3] <= 0)
    if np.any(invalid_xyz):
        raise ParticleImportError(f"发现 {int(invalid_xyz.sum())} 行非有限 XYZ 坐标。")
    if np.any(invalid_rho):
        raise ParticleImportError(f"发现 {int(invalid_rho.sum())} 行无效密度；密度必须为有限正数。")
    return np.ascontiguousarray(result)


def _iter_text(path: Path, schema: ParticleSchema, chunk_size: int) -> Iterator[np.ndarray]:
    locator = json.loads(schema.locator)
    header_line, delimiter = int(locator["header_line"]), str(locator["delimiter"])
    ix, iy, iz, irho = _column_indices(schema)
    batch: list[list[float]] = []
    with path.open("r", encoding="utf-8-sig", errors="strict", newline="") as handle:
        for line_number, line in enumerate(handle):
            if line_number <= header_line:
                continue
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            cells = re.split(r"\s+", stripped) if delimiter == "whitespace" else next(csv.reader([line], delimiter=delimiter))
            try:
                indices = (ix, iy, iz) + ((irho,) if irho is not None else ())
                values = [float(cells[index].strip()) for index in indices]
            except (IndexError, ValueError) as exc:
                raise ParticleImportError(f"第 {line_number + 1} 行无法按已识别表头读取数值。") from exc
            batch.append(values)
            if len(batch) >= chunk_size:
                values = np.asarray(batch, dtype=np.float32)
                yield _compose_chunk(values[:, 0], values[:, 1], values[:, 2],
                                     values[:, 3] if irho is not None else None, schema.density_mode)
                batch.clear()
    if batch:
        values = np.asarray(batch, dtype=np.float32)
        yield _compose_chunk(values[:, 0], values[:, 1], values[:, 2],
                             values[:, 3] if irho is not None else None, schema.density_mode)


def _iter_hdf5(path: Path, schema: ParticleSchema, chunk_size: int) -> Iterator[np.ndarray]:
    h5py = _require_h5py()
    locator = json.loads(schema.locator)
    with h5py.File(path, "r") as source:
        if locator["layout"] == "group":
            group = source[locator["path"]]
            count = schema.count
            for start in range(0, count, chunk_size):
                end = min(count, start + chunk_size)
                yield _compose_chunk(group[schema.x][start:end], group[schema.y][start:end], group[schema.z][start:end],
                                     group[schema.density][start:end] if schema.density else None, schema.density_mode)
        else:
            dataset = source[locator["path"]]
            ix, iy, iz, irho = _column_indices(schema)
            for start in range(0, schema.count, chunk_size):
                end = min(schema.count, start + chunk_size)
                block = dataset[start:end]
                if locator["layout"] == "compound":
                    yield _compose_chunk(block[schema.x], block[schema.y], block[schema.z],
                                         block[schema.density] if schema.density else None, schema.density_mode)
                else:
                    yield _compose_chunk(block[:, ix], block[:, iy], block[:, iz],
                                         block[:, irho] if irho is not None else None, schema.density_mode)


def _iter_fits(path: Path, schema: ParticleSchema, chunk_size: int) -> Iterator[np.ndarray]:
    fits = _require_fits()
    locator = json.loads(schema.locator)
    with fits.open(path, memmap=True, lazy_load_hdus=True) as source:
        data = source[int(locator["hdu"])].data
        for start in range(0, schema.count, chunk_size):
            block = data[start:min(schema.count, start + chunk_size)]
            yield _compose_chunk(block[schema.x], block[schema.y], block[schema.z],
                                 block[schema.density] if schema.density else None, schema.density_mode)


def iter_particle_chunks(path: Path, schema: ParticleSchema, chunk_size: int = 262_144) -> Iterator[np.ndarray]:
    if schema.kind == "text":
        yield from _iter_text(path, schema, chunk_size)
    elif schema.kind == "hdf5":
        yield from _iter_hdf5(path, schema, chunk_size)
    elif schema.kind == "fits":
        yield from _iter_fits(path, schema, chunk_size)
    else:
        records = np.memmap(path, dtype="<f4", mode="r", offset=4, shape=(schema.count, 4))
        for start in range(0, schema.count, chunk_size):
            yield np.asarray(records[start:min(schema.count, start + chunk_size)])


def sample_particle_source(path: Path, maximum: int = 458_752) -> tuple[np.ndarray, np.ndarray]:
    schema = inspect_particle_source(path)
    chunks: list[np.ndarray] = []
    count = 0
    for block in iter_particle_chunks(path, schema, min(maximum, 131_072)):
        take = min(len(block), maximum - count)
        if take:
            chunks.append(np.asarray(block[:take]))
            count += take
        if count >= maximum:
            break
    if count < 2:
        raise ParticleImportError("粒子数据至少需要两行有效记录。")
    sample = np.concatenate(chunks, axis=0)
    return np.ascontiguousarray(sample[:, :3], dtype=np.float32), np.ascontiguousarray(sample[:, 3], dtype=np.float32)


def prepare_particle_source(path: Path, cache_dir: Path,
                            progress: Callable[[float, str], None] | None = None) -> Path:
    path, cache_dir = Path(path).expanduser(), Path(cache_dir)
    schema = inspect_particle_source(path)
    if schema.kind == "bin":
        if progress:
            progress(100.0, "原生 BIN 无需转换")
        return path
    stat = path.stat()
    signature = json.dumps({"path": str(path.resolve()), "size": stat.st_size, "mtime": stat.st_mtime_ns,
                            "schema": asdict(schema)}, ensure_ascii=False, sort_keys=True)
    path_digest = hashlib.sha1(str(path.resolve()).encode("utf-8")).hexdigest()[:8]
    digest = hashlib.sha1(signature.encode("utf-8")).hexdigest()[:8]
    cache_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"{path.stem}_{path_digest}_"
    output = cache_dir / f"{prefix}{digest}.bin"
    metadata = output.with_suffix(".json")
    try:
        if output.is_file() and metadata.is_file() and json.loads(metadata.read_text(encoding="utf-8")) == json.loads(signature):
            _validate_density_bin(output)
            if progress:
                progress(100.0, "复用表格导入缓存")
            return output
    except (OSError, ValueError, json.JSONDecodeError, ParticleImportError):
        pass
    building = output.with_suffix(".bin.building")
    count = 0
    try:
        with building.open("wb") as target:
            target.write(struct.pack("<i", 0))
            for block in iter_particle_chunks(path, schema):
                if count + len(block) > 2_147_483_647:
                    raise ParticleImportError("粒子数量超过 RIOptiX int32 格式上限。")
                target.write(np.asarray(block, dtype="<f4").tobytes(order="C"))
                count += len(block)
                if progress and schema.count:
                    progress(100.0 * count / schema.count, f"转换 {schema.kind.upper()} · {count:,} / {schema.count:,}")
            if count < 2:
                raise ParticleImportError("粒子数据至少需要两行有效记录。")
            target.seek(0)
            target.write(struct.pack("<i", count))
        os.replace(building, output)
        metadata_building = metadata.with_suffix(".json.building")
        metadata_building.write_text(signature, encoding="utf-8")
        os.replace(metadata_building, metadata)
        for candidate in cache_dir.glob(prefix + "*"):
            if candidate not in {output, metadata} and candidate.is_file():
                try:
                    candidate.unlink()
                except OSError:
                    pass
    except Exception:
        building.unlink(missing_ok=True)
        raise
    if progress:
        progress(100.0, f"表格导入完成 · {count:,} 粒子")
    return output
