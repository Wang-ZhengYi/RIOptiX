from __future__ import annotations

import sys
import re
import tempfile
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from render_gui import (RenderWindow, XINPUT_DPAD_LEFT, XINPUT_L3, XINPUT_LB,
                        XINPUT_R3, XINPUT_RB, default_output_path)  # noqa: E402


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
positive = density[density > 0]
settings.update({
    "density_mean": float(np.mean(positive)),
    "density_lmin": float(np.percentile(np.log(positive), 2)),
    "density_lmax": float(np.percentile(np.log(positive), 98)),
    "source_particle_count": len(points), "web_parity": False,
})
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
assert RenderWindow.gamepad_roll_axis(0x0200, 0x0100, 0x0200) == 1.0
assert RenderWindow.gamepad_roll_axis(0x0100, 0x0100, 0x0200) == -1.0
assert RenderWindow.gamepad_roll_axis(0x0300, 0x0100, 0x0200) == 0.0
# Duplicate bindings from older controller.json files must recover to the
# physical Xbox shoulder layout instead of cancelling both directions.
assert RenderWindow.gamepad_roll_axis(XINPUT_RB, XINPUT_RB, XINPUT_RB) == 1.0
assert RenderWindow.gamepad_roll_axis(XINPUT_LB, XINPUT_RB, XINPUT_RB) == -1.0
assert RenderWindow.gamepad_stick_boost_buttons(False) == (XINPUT_L3, XINPUT_R3)
assert RenderWindow.gamepad_stick_boost_buttons(True) == (XINPUT_R3, XINPUT_L3)
# All translation axes are camera-local. At 90 degrees of roll, viewport up
# points along world -X, so RT must no longer add world +Y.
local_forward, local_right, local_up = RenderWindow.camera_local_basis((0.0, 0.0, -1.0), 90.0)
assert np.allclose(local_forward, (0.0, 0.0, -1.0), atol=1e-7)
assert np.allclose(local_right, (0.0, 1.0, 0.0), atol=1e-7)
assert np.allclose(local_up, (-1.0, 0.0, 0.0), atol=1e-7)
assert np.allclose(RenderWindow._rotate_vector((0.0, 0.0, -1.0), (0.0, 1.0, 0.0), -.1),
                   (np.sin(.1), 0.0, -np.cos(.1)), atol=1e-7)
# Transported local axes can be encoded back into forward+roll without being
# re-aligned to world Y on the next input sample.
transport_forward = RenderWindow._norm(RenderWindow._rotate_vector(local_forward, local_up, -.17))
transport_right = RenderWindow._norm(RenderWindow._rotate_vector(local_right, local_up, -.17))
transport_forward = RenderWindow._norm(RenderWindow._rotate_vector(
    transport_forward, transport_right, .11))
transport_roll = RenderWindow.camera_roll_from_basis(transport_forward, transport_right)
_rebuilt_forward, rebuilt_right, _rebuilt_up = RenderWindow.camera_local_basis(
    transport_forward, transport_roll)
assert np.allclose(rebuilt_right, transport_right, atol=1e-6)
assert abs(RenderWindow.wrap_camera_roll(181.0) + 179.0) < 1e-9
assert abs(RenderWindow.wrap_camera_roll(-181.0) - 179.0) < 1e-9

# Keyboard and XInput feed this same six-degree-of-freedom integrator.  Verify
# its vertical translation follows a rolled camera frame instead of world Y.
class _Var:
    def __init__(self, value): self.value = value
    def get(self): return self.value
    def set(self, value): self.value = value


pilot = RenderWindow.__new__(RenderWindow)
pilot.mode = "idle"
pilot.gamepad_invert_x_var = _Var(False)
pilot.gamepad_invert_y_var = _Var(False)
pilot.gamepad_look_sensitivity_var = _Var(1.0)
pilot.gamepad_move_sensitivity_var = _Var(1.0)
pilot.gamepad_look_acceleration_var = _Var(.25)
pilot.gamepad_move_acceleration_var = _Var(.20)
pilot.gamepad_look_boost_var = _Var(2.0)
pilot.gamepad_move_boost_var = _Var(2.0)
pilot.cam_roll_var = _Var(90.0)
pilot._test_camera = (0.0, 0.0, 1.0)
pilot._test_target = (0.0, 0.0, 0.0)
pilot.camera_values = lambda: (pilot._test_camera, pilot._test_target)
def _capture_camera(camera, target, _schedule):
    pilot._test_camera, pilot._test_target = camera, target
pilot.set_camera_values = _capture_camera
pilot.interactive_camera_changed = lambda: None
pilot.cancel_native_preview = lambda: None
pilot.apply_camera_motion(0.0, 0.0, 0.0, 0.0, 1.0, 0.0, .1)
assert pilot._test_camera[0] < -.04
assert abs(pilot._test_camera[1]) < 1e-7

# HUD D-pad values change once on the physical edge, then repeat after a
# deliberate hold and accelerate without leaving queued input after release.
repeat_window = RenderWindow.__new__(RenderWindow)
repeat_window.gamepad_dpad_repeat_mask = 0
repeat_window.gamepad_dpad_repeat_started = 0.0
repeat_window.gamepad_dpad_repeat_last = 0.0
assert repeat_window.gamepad_dpad_repeat(XINPUT_DPAD_LEFT, XINPUT_DPAD_LEFT, 10.0) == 0
assert repeat_window.gamepad_dpad_repeat(0, XINPUT_DPAD_LEFT, 10.2) == 0
assert repeat_window.gamepad_dpad_repeat(0, XINPUT_DPAD_LEFT, 10.34) == XINPUT_DPAD_LEFT
assert repeat_window.gamepad_dpad_repeat(0, 0, 10.35) == 0
assert repeat_window.gamepad_dpad_repeat_mask == 0

# The realtime colour range must be sampled from the same full-source indices
# as particles.cpp, including when a 500k streaming block starts between two
# stride-aligned records.  Otherwise cyan/white balance changes after clicking
# the native OptiX preview button.
with tempfile.TemporaryDirectory(prefix="rioptix_palette_") as temporary:
    source = Path(temporary) / "density.bin"
    count = 600_003
    records = np.empty((count, 4), dtype="<f4")
    records[:, :3] = 0.0
    records[:, 3] = np.linspace(.05, 20.0, count, dtype=np.float32)
    with source.open("wb") as stream:
        stream.write(int(count).to_bytes(4, "little", signed=True))
        records.tofile(stream)
    _, _, _, full_reference, source_count = RenderWindow._load_realtime_particles(
        source, np.asarray((125.0, 125.0, 125.0), dtype=np.float32))
    reference_step = max(1, count // 200_000)
    expected_reference = np.sort(np.log(np.maximum(records[::reference_step, 3], 1e-12)))
    assert source_count == count
    assert np.array_equal(full_reference, expected_reference)
    camera_csv = Path(temporary) / "camera.csv"
    camera_csv.write_text(
        "frame,x,y,z,tx,ty,tz\n0,1,2,3,10,20,30\n1,2,3,4,11,21,31\n",
        encoding="utf-8",
    )
    camera_points, focus_points = RenderWindow.camera_path(camera_csv)
    assert camera_points.shape == (2, 3)
    assert np.array_equal(focus_points, np.asarray(((10, 20, 30), (11, 21, 31)), dtype=np.float32))
    invalid_halo_csv = Path(temporary) / "invalid_halo.csv"
    invalid_halo_csv.write_text(
        "frame,x,y,z,tx,ty,tz,halox,haloy,haloz\n"
        "0,1,2,3,10,20,30,nan,nan,nan\n"
        "1,2,3,4,11,21,31,nan,nan,nan\n",
        encoding="utf-8",
    )
    _, fallback_focus = RenderWindow.camera_path(invalid_halo_csv)
    assert np.array_equal(
        fallback_focus, np.asarray(((10, 20, 30), (11, 21, 31)), dtype=np.float32))
    no_path_csv = Path(temporary) / "no_path.csv"
    no_path_csv.write_text("frame,x,y,z,tx,ty,tz\n0,1,2,3,10,20,30\n", encoding="utf-8")
    no_camera, no_focus = RenderWindow.camera_path(no_path_csv)
    assert no_camera.shape == (0, 3) and no_focus.shape == (0, 3)
motion = RenderWindow.adaptive_preview_profile(760, .55, True)
refined = RenderWindow.adaptive_preview_profile(760, .55, False)
lowest_setting = RenderWindow.adaptive_preview_profile(760, .08, True)
detail_motion = RenderWindow.adaptive_preview_profile(760, .55, True, high_detail=True)
detail_refined = RenderWindow.adaptive_preview_profile(760, .55, False, high_detail=True)
assert not motion["fast_mode"] and not motion["motion_mode"]
assert motion == refined
assert not refined["fast_mode"]
assert not refined["motion_mode"]
assert lowest_setting == motion
assert not motion["fast_upscale"]
assert detail_motion == detail_refined
assert detail_refined["preview_width_cap"] > refined["preview_width_cap"]
assert detail_refined["point_budget"] == 750_000
generated_output = default_output_path()
assert generated_output.parent.name == "RIOptiX_videos"
assert re.fullmatch(r"\d{4}_\d{2}_\d{2}_\d{2}_\d{2}\.mp4", generated_output.name)
print("realtime preview OK", image.size, int(pixels.max()), round(float(pixels.mean()), 3))
