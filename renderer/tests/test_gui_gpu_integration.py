from __future__ import annotations

import sys
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from render_gui import (RenderWindow, XInputGamepad, XINPUT_LB, XINPUT_RB,
                        XINPUT_RT_VIRTUAL)  # noqa: E402


def main() -> None:
    original_picker = RenderWindow.show_session_picker
    RenderWindow.show_session_picker = lambda self, startup=False: True
    try:
        window = RenderWindow()
    finally:
        RenderWindow.show_session_picker = original_picker
    # Exercise the new high-refresh default even when the developer machine
    # has an older persisted 60 Hz controller preference.
    window.preview_refresh_rate_var.set(120)
    result: dict[str, float] = {}
    hud_probe: dict[str, int] = {}
    settings_probe: dict[str, object] = {}

    def adjust_setting() -> None:
        settings_probe["renderer"] = window.gpu_preview
        settings_probe["surface"] = window.gpu_surface.winfo_id()
        window.opacity_var.set(max(.01, min(1.0, window.opacity_var.get() + .01)))
        window.schedule_preview()

    def open_hud() -> None:
        window.gamepad_hud_open = True
        window.draw_gamepad_overlay()
        window.root.update_idletasks()
        assert window.gpu_controller_overlay.winfo_ismapped()
        assert "CONTROL HUD" in window.gpu_controller_title.cget("text")
        assert window.gpu_controller_rows.winfo_children()
        overlay_id = window.gpu_controller_overlay.winfo_id()
        window.gamepad_hud_index = min(1, len(window.hud_items()) - 1)
        window.draw_gamepad_overlay()
        window.root.update_idletasks()
        assert window.gpu_controller_overlay.winfo_ismapped()
        assert window.gpu_controller_overlay.winfo_id() == overlay_id
        assert window.gpu_controller_panel_mode == "hud"
        hud_probe["start"] = window.gpu_preview_frame_count

    def close_hud() -> None:
        assert window.gpu_preview_frame_count > hud_probe["start"]
        hud_probe["frames"] = window.gpu_preview_frame_count - hud_probe["start"]
        window.gamepad_hud_open = False
        window.draw_gamepad_overlay()

    def verify() -> None:
        try:
            assert window.gpu_preview is not None and not window.gpu_preview_failed
            assert not hasattr(window, "preview_badge") and not hasattr(window, "interaction_hint")
            assert "GPU REALTIME" in window.preview_hud.cget("text")
            assert settings_probe["renderer"] is window.gpu_preview
            assert settings_probe["surface"] == window.gpu_surface.winfo_id()
            assert window.gpu_surface_visible
            assert window.binding_vars["roll_left"].get() != window.binding_vars["roll_right"].get()
            pad = XInputGamepad()
            roll_before = window.cam_roll_var.get()
            window.apply_gamepad_camera(pad, .1, XINPUT_RB)
            roll_right = window.cam_roll_var.get()
            window.apply_gamepad_camera(pad, .1, XINPUT_LB)
            assert roll_right > roll_before and window.cam_roll_var.get() < roll_right
            saved_camera, saved_target = window.camera_values()
            saved_roll = window.cam_roll_var.get()
            saved_invert_x = window.gamepad_invert_x_var.get()
            window.gamepad_invert_x_var.set(False)
            window.set_camera_values((0.0, 0.0, 10.0), (0.0, 0.0, 0.0), False)
            window.cam_roll_var.set(90.0)
            look_pad = XInputGamepad()
            look_pad.sThumbLX = 32767
            window.apply_gamepad_camera(look_pad, .1, 0)
            look_camera, look_target = window.camera_values()
            looked_forward = np.asarray(look_target) - np.asarray(look_camera)
            looked_forward /= np.linalg.norm(looked_forward)
            assert looked_forward[1] > .05 and abs(looked_forward[0]) < 1e-5
            window.set_camera_values((0.0, 0.0, 10.0), (0.0, 0.0, 0.0), False)
            window.cam_roll_var.set(90.0)
            pad = XInputGamepad()
            pad.bRightTrigger = 255
            window.apply_gamepad_camera(pad, .1, XINPUT_RT_VIRTUAL)
            moved_camera, _moved_target = window.camera_values()
            assert moved_camera[0] < 0.0 and abs(moved_camera[1]) < 1e-5
            window.set_camera_values(saved_camera, saved_target, False)
            window.cam_roll_var.set(saved_roll)
            window.gamepad_invert_x_var.set(saved_invert_x)
            image = window.current_preview_image()
            assert image is not None
            pixels = np.asarray(image)
            assert pixels.max() > 10 and pixels.mean() > .01
            assert window.gpu_preview_fps >= 30.0
            result["fps"] = window.gpu_preview_fps
            result["mean"] = float(pixels.mean())
            assert hud_probe.get("frames", 0) > 0
        finally:
            window.close()

    window.root.after(300, adjust_setting)
    window.root.after(500, open_hud)
    window.root.after(1300, close_hud)
    window.root.after(1900, verify)
    window.run()
    assert "fps" in result
    print(f"GUI GPU integration OK: {result['fps']:.1f} FPS · mean={result['mean']:.3f}")


if __name__ == "__main__":
    main()
