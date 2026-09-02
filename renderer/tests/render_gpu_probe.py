"""Render a real-data WGL preview frame for visual/performance QA."""
from __future__ import annotations

import csv
import sys
import time
import tkinter as tk
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from gpu_preview import GpuRealtimePreview  # noqa: E402
from render_gui import RenderWindow  # noqa: E402


if len(sys.argv) not in (4, 5):
    raise SystemExit("usage: render_gpu_probe.py <particles.bin> <camera.csv> <output.png> [frame]")

data_path, csv_path, output_path = map(Path, sys.argv[1:4])
requested_frame = float(sys.argv[4]) if len(sys.argv) == 5 else 0.0
with csv_path.open("r", encoding="utf-8-sig", newline="") as source:
    rows = list(csv.DictReader(source))
row = min(rows, key=lambda item: abs(float(item.get("frame") or 0) - requested_frame))
number = lambda key, default: float(row.get(key) or default)
focus = np.asarray([[number("halox", number("tx", 193)),
                     number("haloy", number("ty", 152)),
                     number("haloz", number("tz", 149))]], dtype=np.float32)
points, density, density_mean, reference, source_count = RenderWindow._load_realtime_particles(
    data_path, focus)
color_low, color_high = number("colorlow", 2), number("colorhigh", 98)
last = len(reference) - 1
lmin = float(reference[max(0, min(last, int(last * color_low / 100)))])
lmax = float(reference[max(0, min(last, int(np.ceil(last * color_high / 100))))])
hexes = [value for value in (row.get("color") or "#00030a|#0b4773|#56a8d6|#ffffff").split("|") if value]
positions = [float(value) for value in (row.get("colorpos") or "").split("|") if value]
if len(positions) != len(hexes):
    positions = list(np.linspace(0.0, 1.0, len(hexes)))
settings = {
    "roll": number("roll", 0), "fov": number("fov", 60),
    "viewrange": number("viewrange", 500), "density_mean": density_mean,
    "density_lmin": lmin, "density_lmax": max(lmin + 1e-8, lmax),
    "delta": number("delta_cutoff", -.2), "sample": number("sample", .125),
    "pointsize": number("ptsize", 1), "structsize": number("structsize", 2.5),
    "opacity": number("opacity", .18), "iso": number("iso", 100),
    "dark": number("dark", 800), "floor": number("floor", .4),
    "glow_sharpness": number("glowsharp", 5), "far_glow": number("farglow", .35),
    "bloom_strength": number("bloomstrength", .35), "bloom_radius": number("bloomradius", .4),
    "bloom_threshold": number("bloomthreshold", .49),
    "compression": number("highlightcompression", 1.25),
    "sharpen": number("sharpen", .4), "sharpen_radius": number("sharpenradius", 2),
    "continuous": number("mode", 1) >= .5,
    "alpha_x1": number("alphax1", .3), "alpha_x2": number("alphax2", .65),
    "alpha_y0": number("alphay0", .04), "alpha_y1": number("alphay1", .9),
    "alpha_y2": number("alphay2", .9), "alpha_y3": number("alphay3", .41),
    "colors": [(position, RenderWindow._hex_rgb_unit(color))
               for position, color in zip(positions, hexes)],
    "source_particle_count": source_count,
}
camera = tuple(number(key, default) for key, default in zip(("x", "y", "z"), (188, 151, 163)))
target = tuple(number(key, default) for key, default in zip(("tx", "ty", "tz"), (193, 152, 149)))
root = tk.Tk(); root.geometry("1280x720+20+20")
surface = tk.Frame(root, bg="black"); surface.pack(fill="both", expand=True)
root.update_idletasks(); root.update()
gpu = GpuRealtimePreview(surface)
upload_started = time.perf_counter(); gpu.upload(points, density); upload_ms = (time.perf_counter()-upload_started)*1000
for _ in range(5): gpu.render(1280, 720, camera, target, settings, focus)
started = time.perf_counter()
for _ in range(60): gpu.render(1280, 720, camera, target, settings, focus)
fps = 60 / (time.perf_counter()-started)
image = gpu.capture(); output_path.parent.mkdir(parents=True, exist_ok=True); image.save(output_path)
gpu.close(); root.destroy()
print(f"GPU probe: {output_path} · {len(points):,}/{source_count:,} resident · upload {upload_ms:.1f} ms · {fps:.1f} FPS")
