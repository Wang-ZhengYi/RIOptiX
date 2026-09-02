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
    result: dict[str, float] = {}

    def verify() -> None:
        try:
            assert window.gpu_preview is not None and not window.gpu_preview_failed
            image = window.current_preview_image()
            assert image is not None
            pixels = np.asarray(image)
            assert pixels.max() > 10 and pixels.mean() > .01
            assert window.gpu_preview_fps >= 30.0
            result["fps"] = window.gpu_preview_fps
            result["mean"] = float(pixels.mean())
        finally:
            window.close()

    window.root.after(1800, verify)
    window.run()
    assert "fps" in result
    print(f"GUI GPU integration OK: {result['fps']:.1f} FPS · mean={result['mean']:.3f}")


if __name__ == "__main__":
    main()
