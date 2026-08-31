from __future__ import annotations

import struct
import sys
import tempfile
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from particle_import import (ParticleImportError, inspect_particle_source,  # noqa: E402
                             prepare_particle_source, sample_particle_source)


with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    source = root / "particles.csv"
    source.write_text("Position_X,Position_Y,Position_Z,Density\n1,2,3,4\n5,6,7,8\n", encoding="utf-8")
    schema = inspect_particle_source(source)
    assert (schema.x, schema.y, schema.z, schema.density) == ("Position_X", "Position_Y", "Position_Z", "Density")
    converted = prepare_particle_source(source, root / "cache")
    assert converted == prepare_particle_source(source, root / "cache"), "import cache was not reused"
    with converted.open("rb") as handle:
        assert struct.unpack("<i", handle.read(4))[0] == 2
        records = np.frombuffer(handle.read(), dtype="<f4").reshape(-1, 4)
    assert np.allclose(records, [[1, 2, 3, 4], [5, 6, 7, 8]])
    positions, density = sample_particle_source(source)
    assert positions.shape == (2, 3) and np.allclose(density, [4, 8])

    contrast = root / "contrast.dat"
    contrast.write_text("# pos_x pos_y pos_z delta\n1 2 3 -0.5\n4 5 6 2\n", encoding="utf-8")
    contrast_bin = prepare_particle_source(contrast, root / "cache")
    values = np.memmap(contrast_bin, dtype="<f4", mode="r", offset=4, shape=(2, 4))
    assert np.allclose(values[:, 3], [.5, 3.0])
    del values

    invalid = root / "invalid.txt"
    invalid.write_text("ra dec distance\n1 2 3\n", encoding="utf-8")
    try:
        inspect_particle_source(invalid)
    except ParticleImportError as exc:
        assert "识别 X" in str(exc)
    else:
        raise AssertionError("unrecognised XYZ header was accepted")

    try:
        import h5py
    except ImportError:
        h5py = None
    if h5py is not None:
        h5_path = root / "particles.h5"
        with h5py.File(h5_path, "w") as target:
            group = target.create_group("particles")
            for name, data in (("x", [1, 2]), ("y", [3, 4]), ("z", [5, 6]), ("rho", [7, 8])):
                group.create_dataset(name, data=np.asarray(data, dtype=np.float32))
        assert inspect_particle_source(h5_path).kind == "hdf5"
        assert prepare_particle_source(h5_path, root / "cache").is_file()

    try:
        from astropy.io import fits
    except ImportError:
        fits = None
    if fits is not None:
        fits_path = root / "particles.fits"
        columns = [fits.Column(name=name, format="E", array=np.asarray(column_values, dtype=np.float32))
                   for name, column_values in (("X", [1, 2]), ("Y", [3, 4]), ("Z", [5, 6]), ("density", [7, 8]))]
        fits.BinTableHDU.from_columns(columns).writeto(fits_path)
        assert inspect_particle_source(fits_path).kind == "fits"
        assert prepare_particle_source(fits_path, root / "cache").is_file()

print("particle import OK")
