from __future__ import annotations

import sys
import time
import tkinter as tk
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from gpu_preview import GpuRealtimePreview  # noqa: E402


def main() -> None:
    root = tk.Tk()
    root.title("RIOptiX GPU preview smoke")
    root.geometry("960x540+40+40")
    surface = tk.Frame(root, bg="black")
    surface.pack(fill="both", expand=True)
    root.update_idletasks()
    root.update()
    preview = GpuRealtimePreview(surface)
    rng = np.random.default_rng(20260902)
    count = 900_000
    points = rng.uniform(0.0, 250.0, (count, 3)).astype(np.float32)
    density = np.exp(rng.normal(0.0, 1.3, count)).astype(np.float32)
    points[0] = (193.0, 152.0, 149.0)
    density[0] = 100.0
    preview.upload(points, density, (count, 1, 1))
    assert preview.position_buffer_bytes == count * 4 * np.dtype(np.float32).itemsize
    assert preview.metadata_buffer_bytes == 0
    assert preview.orbit_buffer_bytes == 0
    log_density = np.sort(np.log(density[::5]))
    settings = {
        "roll": 0.0, "fov": 60.0, "viewrange": 500.0,
        "density_mean": float(np.mean(density, dtype=np.float64)),
        "density_lmin": float(np.percentile(log_density, 2)),
        "density_lmax": float(np.percentile(log_density, 98)),
        "delta": -0.2, "sample": .125, "pointsize": 1.0,
        "structsize": 2.5, "opacity": .22, "iso": 100.0,
        "dark": 800.0, "floor": .4, "glow_sharpness": 5.0,
        "far_glow": .35, "bloom_strength": .35, "bloom_radius": .4,
        "bloom_threshold": .49, "compression": 1.25,
        "sharpen": .4, "sharpen_radius": 2.0, "web_parity": False,
        "source_particle_count": count,
        "continuous": True, "alpha_x1": .3, "alpha_x2": .65,
        "alpha_y0": .04, "alpha_y1": .9, "alpha_y2": .9, "alpha_y3": .41,
        "colors": [(0.0, (0.0, .01, .04)), (.45, (.04, .31, .55)),
                   (.8, (.35, .72, .92)), (1.0, (1.0, 1.0, 1.0))],
    }
    camera, target = (193.0, 152.0, 190.0), (193.0, 152.0, 149.0)
    for _ in range(4):
        preview.render(960, 540, camera, target, settings)
        root.update()
    started = time.perf_counter()
    frames = 60
    for index in range(frames):
        angle = index * .003
        moving_camera = (camera[0] + np.sin(angle) * 2.0, camera[1],
                         camera[2] + np.cos(angle) * 2.0)
        preview.render(960, 540, moving_camera, target, settings)
        root.update()
    elapsed = time.perf_counter() - started
    capture = preview.capture()
    pixels = np.asarray(capture)
    fps = frames / elapsed
    assert capture.size == (960, 540)
    assert pixels.max() > 10 and pixels.mean() > .01
    assert fps >= 30.0, f"GPU preview below interactive floor: {fps:.1f} FPS"
    preview.close()
    root.destroy()
    print(f"GPU preview OK: {count:,} resident particles · {fps:.1f} FPS · mean={pixels.mean():.3f}")


if __name__ == "__main__":
    main()
