"""Render one deterministic realtime-preview frame for visual regression checks."""
from __future__ import annotations

import sys
import csv
import os
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from render_gui import RenderWindow  # noqa: E402


if len(sys.argv) not in (4, 5):
    raise SystemExit("usage: render_realtime_probe.py <particles> <camera.csv> <output.png> [frame]")

data_path, csv_path, output_path = map(Path, sys.argv[1:4])
if data_path.name.endswith("_full_density.bin"):
    prepared = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "RIOptiX" / "particle_cache" / \
        f"{data_path.stem}_path_lod.bin"
    companion = data_path.with_name(data_path.name.replace("_full_density.bin", "_density.bin"))
    if prepared.is_file():
        data_path = prepared
    elif companion.is_file():
        data_path = companion
with csv_path.open("r", encoding="utf-8-sig", newline="") as source:
    rows = list(csv.DictReader(source))
if not rows:
    raise SystemExit("camera CSV has no rows")
requested_frame = float(sys.argv[4]) if len(sys.argv) == 5 else float(rows[0].get("frame") or 0)
first = min(rows, key=lambda row: abs(float(row.get("frame") or 0) - requested_frame))
number = lambda key, default: float(first.get(key) or default)
halo = np.asarray(tuple(number(key, value) for key, value in zip(
    ("halox", "haloy", "haloz"), (193.0, 152.0, 149.0))), dtype=np.float32)
points, density, density_mean, log_reference, source_count = RenderWindow._load_realtime_particles(
    data_path, halo)
web_parity = number("webparity", 0) >= .5
color_low, color_high = ((2.0, 98.0) if web_parity else
                         (number("colorlow", 2.0), number("colorhigh", 98.0)))
last = len(log_reference) - 1
lmin = float(log_reference[max(0, min(last, int(np.floor(last * color_low / 100.0))))])
lmax = float(log_reference[max(0, min(last, int(np.ceil(last * color_high / 100.0))))])
color_hex = [value for value in (first.get("color") or "#00020a|#006fae|#ffffff").split("|") if value]
color_positions = [float(value) for value in (first.get("colorpos") or "").split("|") if value]
if len(color_positions) != len(color_hex):
    color_positions = list(np.linspace(0.0, 1.0, len(color_hex)))
settings: dict[str, object] = {
    "fov": number("fov", 60), "roll": number("roll", 0),
    "viewrange": number("viewrange", 500), "iso": number("iso", 80),
    "opacity": number("opacity", .18), "structsize": number("structsize", 2.5),
    "pointsize": number("ptsize", 1), "sample": number("sample", .125),
    "floor": number("floor", .4), "delta": number("delta_cutoff", -.2),
    "dark": number("dark", 800), "box_wire": False,
    "compression": number("highlightcompression", 1.25),
    "bloom_strength": number("bloomstrength", .35), "bloom_radius": number("bloomradius", .4),
    "bloom_threshold": number("bloomthreshold", .35), "glow_sharpness": number("glowsharp", 5),
    "far_glow": number("farglow", .35), "sharpen": number("sharpen", .3),
    "sharpen_radius": number("sharpenradius", 2),
    "alpha_x1": number("alphax1", .3), "alpha_x2": number("alphax2", .65),
    "alpha_y0": number("alphay0", .04), "alpha_y1": number("alphay1", .9),
    "alpha_y2": number("alphay2", .9), "alpha_y3": number("alphay3", .41),
    "continuous": number("mode", 1) >= .5,
    "colors": [(position, RenderWindow._hex_rgb_unit(color))
               for position, color in zip(color_positions, color_hex)],
    "halo_marker": False, "halo": tuple(halo), "web_parity": web_parity,
    "high_detail": True,
    "density_mean": density_mean, "density_lmin": lmin, "density_lmax": max(lmin + 1e-9, lmax),
    "source_particle_count": source_count,
}
settings.update(RenderWindow.adaptive_preview_profile(1080, 1.0, False, high_detail=True))
camera = tuple(number(key, default) for key, default in zip(("x", "y", "z"), (188, 151, 163)))
target = tuple(number(key, default) for key, default in zip(("tx", "ty", "tz"), (193, 152, 149)))
image = RenderWindow._render_realtime_frame(1920, 1080, camera, target, settings, points, density)
output_path.parent.mkdir(parents=True, exist_ok=True)
image.save(output_path)
print(f"realtime probe: {output_path} · frame={first.get('frame')} · representatives={len(points):,}")
