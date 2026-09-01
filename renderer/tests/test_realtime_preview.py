from __future__ import annotations

import sys
import re
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from render_gui import RenderWindow, default_output_path  # noqa: E402


points, density = RenderWindow._synthetic_web_sample()
settings = {
    "fov": 60.0, "roll": 0.0, "viewrange": 500.0, "iso": 80.0,
    "opacity": .18, "structsize": 2.5, "pointsize": 1.0, "sample": .5,
    "floor": .4, "delta": -.2, "dark": 800.0, "box_wire": True,
    "compression": 1.25, "bloom_strength": .35, "bloom_radius": .4,
    "bloom_threshold": .35, "glow_sharpness": 5.0, "far_glow": .35,
    "sharpen": .3, "sharpen_radius": 2.0,
    "alpha_x1": .3, "alpha_x2": .65, "alpha_y0": .04,
    "alpha_y1": .9, "alpha_y2": .9, "alpha_y3": .41,
    "continuous": True,
    "preview_width_cap": 640,
    "colors": [(0.0, (0.0, .01, .04)), (.6, (.08, .42, .72)), (1.0, (1.0, 1.0, 1.0))],
    "halo_marker": True, "halo": (125.0, 125.0, 125.0),
}
image = RenderWindow._render_realtime_frame(
    640, 360, (188.0, 151.0, 163.0), (125.0, 125.0, 125.0), settings, points, density
)
pixels = np.asarray(image)
assert image.size == (640, 360)
assert pixels.dtype == np.uint8
assert int(pixels.max()) > 20
assert float(pixels.mean()) > .05
axis_x, axis_y = RenderWindow.gamepad_stick(16384, 0, .20, 1.45)
diagonal_x, diagonal_y = RenderWindow.gamepad_stick(23170, 23170, .20, 1.45)
assert 0 < axis_x < 1 and axis_y == 0
assert 0.98 <= (diagonal_x ** 2 + diagonal_y ** 2) ** .5 <= 1.0
assert RenderWindow.gamepad_stick(3000, 3000, .20, 1.45) == (0.0, 0.0)
assert RenderWindow.trigger_value(10, .10) == 0.0
assert RenderWindow._hex_rgb_unit("#ffffff") == (1.0, 1.0, 1.0)
motion = RenderWindow.adaptive_preview_profile(760, .55, True)
refined = RenderWindow.adaptive_preview_profile(760, .55, False)
lowest_setting = RenderWindow.adaptive_preview_profile(760, .08, True)
assert not motion["fast_mode"] and motion["motion_mode"] and motion["preview_width_cap"] == 760
assert motion["point_budget"] == refined["point_budget"] == 120_000
assert refined["preview_width_cap"] == 760 and not refined["fast_mode"]
assert not refined["motion_mode"]
assert lowest_setting["preview_width_cap"] == motion["preview_width_cap"]
assert not motion["fast_upscale"]
generated_output = default_output_path()
assert generated_output.parent.name == "RIOptiX_videos"
assert re.fullmatch(r"\d{4}_\d{2}_\d{2}_\d{2}_\d{2}\.mp4", generated_output.name)
print("realtime preview OK", image.size, int(pixels.max()), round(float(pixels.mean()), 3))
