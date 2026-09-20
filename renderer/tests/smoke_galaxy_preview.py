"""Manual Windows WGL smoke test for the procedural galaxy preview."""
from __future__ import annotations

import math
import sys
import time
import tkinter as tk
from pathlib import Path

import numpy as np
from PIL import ImageChops


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from galaxy_scene import GalaxyParameters, generate_galaxy  # noqa: E402
from gpu_preview import GpuRealtimePreview  # noqa: E402


def main() -> int:
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "artifacts" / "galaxy_preview_smoke.png"
    output.parent.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    root.title("RIOptiX galaxy WGL smoke")
    root.geometry("1280x720")
    surface = tk.Frame(root, bg="#010307")
    surface.pack(fill="both", expand=True)
    root.update_idletasks(); root.update()
    preview = GpuRealtimePreview(surface)
    scene = generate_galaxy(GalaxyParameters(seed=20260919))
    preview.upload(scene.positions, scene.brightness, (scene.particle_count,),
                   scene.metadata, scene.orbits)
    expected_stream_bytes = scene.particle_count * 4 * np.dtype(np.float32).itemsize
    if (preview.position_buffer_bytes != expected_stream_bytes or
            preview.metadata_buffer_bytes != expected_stream_bytes or
            preview.orbit_buffer_bytes != expected_stream_bytes):
        raise RuntimeError("galaxy GPU streams are not compact float4 buffers")
    logs = np.sort(np.log(np.maximum(scene.brightness, 1e-12)))
    settings = {
        "roll": 0.0, "fov": 58.0, "viewrange": 100.0,
        "density_mean": float(np.mean(scene.brightness)),
        "density_lmin": float(np.percentile(logs, 2)),
        "density_lmax": float(np.percentile(logs, 98)),
        "delta": -.2, "pointsize": .9, "structsize": 2.5,
        "opacity": .64, "iso": 145.0, "dark": 800.0, "floor": .48,
        "glow_sharpness": 4.2, "far_glow": .45, "bloom_strength": .52,
        "bloom_radius": .46, "bloom_threshold": .48, "compression": 1.35,
        "sharpen": .35, "sharpen_radius": 1.8, "sample": 1.0,
        "source_particle_count": scene.particle_count, "continuous": False,
        "web_parity": False, "alpha_x1": .3, "alpha_x2": .65,
        "alpha_y0": .04, "alpha_y1": .9, "alpha_y2": .9, "alpha_y3": .41,
        "colors": [(0.0, (0.0, .02, .05)), (1.0, (1.0, 1.0, 1.0))],
        "galaxy_mode": True, "galaxy_time": 8.0,
        "galaxy_pattern_speed": scene.parameters.pattern_speed,
        "galaxy_orbit_speed": 1.0,
        "galaxy_perturb_n": scene.parameters.ellipse_disturbances,
        "galaxy_perturb_damping": scene.parameters.disturbance_damping,
    }
    root.update_idletasks(); root.update()
    settings["galaxy_time"] = 0.0
    preview.render(1280, 720, (0.0, 16.6, 18.5), (0.0, 0.0, 0.0), settings)
    first = preview.capture()
    settings["galaxy_time"] = 8.0
    elapsed = preview.render(1280, 720, (0.0, 16.6, 18.5), (0.0, 0.0, 0.0), settings)
    root.update_idletasks(); root.update()
    image = preview.capture()
    if image is None:
        raise RuntimeError("WGL capture returned no image")
    if first is None or ImageChops.difference(first, image).getbbox() is None:
        raise RuntimeError("galaxy time uniform did not animate the scene")
    # A very long session must not wind the density wave into a different
    # radial structure. Rigid pattern rotation is allowed; secular shear is
    # not, so integrated energy and the radial light moment stay bounded.
    settings["galaxy_pattern_speed"] = scene.parameters.pattern_speed
    settings["galaxy_time"] = 0.0
    preview.render(1280, 720, (0.0, 16.6, 18.5), (0.0, 0.0, 0.0), settings)
    stable_start = np.asarray(preview.capture(), dtype=np.float32).mean(axis=2)
    settings["galaxy_time"] = 10_000_000.0
    preview.render(1280, 720, (0.0, 16.6, 18.5), (0.0, 0.0, 0.0), settings)
    stable_long_image = preview.capture()
    if stable_long_image is None:
        raise RuntimeError("long-running galaxy capture returned no image")
    stable_long = np.asarray(stable_long_image, dtype=np.float32).mean(axis=2)
    yy, xx = np.indices(stable_start.shape)
    radius = np.hypot(xx - stable_start.shape[1] * .5, yy - stable_start.shape[0] * .5)
    moment_start = float(np.sum(radius * stable_start) / max(np.sum(stable_start), 1.0))
    moment_long = float(np.sum(radius * stable_long) / max(np.sum(stable_long), 1.0))
    energy_ratio = float(np.sum(stable_long) / max(np.sum(stable_start), 1.0))
    if not .96 <= moment_long / max(moment_start, 1e-6) <= 1.04:
        raise RuntimeError("long-running galaxy changed radial structure")
    if not .88 <= energy_ratio <= 1.12:
        raise RuntimeError("long-running galaxy changed integrated brightness")
    image.save(output)
    stable_long_image.save(output.with_name(f"{output.stem}_long{output.suffix}"))
    preview.close(); root.destroy()
    print(f"galaxy WGL smoke OK: {scene.particle_count:,} particles, {elapsed:.2f} ms, {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
