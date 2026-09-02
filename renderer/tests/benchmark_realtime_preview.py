"""Repeatable CPU benchmark for RIOptiX's adaptive motion preview."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from render_gui import RenderWindow  # noqa: E402


rng = np.random.default_rng(7)
points = rng.uniform(0.0, 250.0, (458_752, 3)).astype(np.float32)
density = rng.random(len(points), dtype=np.float32)
settings: dict[str, object] = {
    "fov": 60.0, "roll": 0.0, "viewrange": 500.0, "iso": 80.0,
    "opacity": .18, "structsize": 2.5, "pointsize": 1.0, "sample": .125,
    "floor": .4, "delta": -.2, "dark": 800.0, "box_wire": False,
    "compression": 1.25, "bloom_strength": .35, "bloom_radius": .4,
    "bloom_threshold": .35, "glow_sharpness": 5.0, "far_glow": .35,
    "sharpen": .3, "sharpen_radius": 2.0,
    "alpha_x1": .3, "alpha_x2": .65, "alpha_y0": .04,
    "alpha_y1": .9, "alpha_y2": .9, "alpha_y3": .41,
    "continuous": True,
    "high_detail": True,
    "colors": [(0.0, (0.0, .01, .04)), (.6, (.08, .42, .72)), (1.0, (1.0, 1.0, 1.0))],
    "halo_marker": False, "halo": (125.0, 125.0, 125.0),
}
positive = density[density > 0]
settings.update({
    "density_mean": float(np.mean(positive)),
    "density_lmin": float(np.percentile(np.log(positive), 2)),
    "density_lmax": float(np.percentile(np.log(positive), 98)),
    "source_particle_count": len(points), "web_parity": False,
})


def benchmark(quality: float, frames: int = 10) -> tuple[float, dict[str, object]]:
    profile = RenderWindow.adaptive_preview_profile(760, quality, True, high_detail=True)
    active = dict(settings); active.update(profile)
    RenderWindow._render_realtime_frame(
        1600, 900, (188.0, 151.0, 163.0), (125.0, 125.0, 125.0), active, points, density
    )
    started = time.perf_counter()
    for _ in range(frames):
        RenderWindow._render_realtime_frame(
            1600, 900, (188.0, 151.0, 163.0), (125.0, 125.0, 125.0), active, points, density
        )
    elapsed = (time.perf_counter() - started) / frames
    return 1.0 / elapsed, profile


motion_fps, motion = benchmark(1.0, frames=3)
settled = RenderWindow.adaptive_preview_profile(760, 1.0, False, high_detail=True)
print(f"motion/refined matched profile: {motion_fps:.1f} fps · {motion}")
assert motion == settled
assert not motion["motion_mode"] and not motion["fast_upscale"]
