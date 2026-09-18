from __future__ import annotations

import sys
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from render_gui import RenderWindow  # noqa: E402


def main() -> None:
    original_picker = RenderWindow.show_session_picker
    RenderWindow.show_session_picker = lambda self, startup=False: True
    try:
        window = RenderWindow()
    finally:
        RenderWindow.show_session_picker = original_picker
    window.preview_refresh_rate_var.set(120)
    result: dict[str, float] = {}

    def enter_galaxy() -> None:
        window.scene_mode_var.set(window.localized_option("程序化星系"))
        window.on_scene_mode_changed()

    def verify() -> None:
        try:
            assert window.is_galaxy_mode()
            assert window.gpu_preview is not None and not window.gpu_preview_failed
            assert window.galaxy_metadata is not None
            assert window.realtime_points is not None and window.realtime_density is not None
            assert len(window.realtime_points) > 300_000
            assert set(np.unique(window.galaxy_metadata[:, 0]).tolist()) == {0.0, 1.0, 2.0, 3.0}
            assert "particles" in window.galaxy_count_label.cget("text")
            image = window.current_preview_image()
            assert image is not None
            pixels = np.asarray(image)
            assert pixels.max() > 80 and pixels.mean() > .01
            assert window.gpu_preview_fps >= 30.0
            result["fps"] = window.gpu_preview_fps
            result["mean"] = float(pixels.mean())
        finally:
            window.close()

    window.root.after(100, enter_galaxy)
    window.root.after(2300, verify)
    window.run()
    assert "fps" in result
    print(f"Galaxy GUI integration OK: {result['fps']:.1f} FPS · mean={result['mean']:.3f}")


if __name__ == "__main__":
    main()
