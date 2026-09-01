"""Short interactive Tk smoke test for the realtime frame scheduler."""
from __future__ import annotations

import math
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from render_gui import RenderWindow  # noqa: E402


RenderWindow.show_session_picker = lambda self, startup=False: True  # type: ignore[method-assign]
window = RenderWindow()
target_hz = int(sys.argv[1]) if len(sys.argv) > 1 else 60
window.preview_refresh_rate_var.set(target_hz)
steps = int(sys.argv[2]) if len(sys.argv) > 2 else 150


def animate(index: int = 0) -> None:
    phase = index * .035
    target = (125.0, 125.0, 125.0)
    camera = (target[0] + 70.0 * math.sin(phase), target[1] + 18.0 * math.sin(phase * .7),
              target[2] + 70.0 * math.cos(phase))
    window.set_camera_values(camera, target, False)
    window.interactive_camera_changed()
    if index < steps:
        window.root.after(8, animate, index + 1)
    else:
        window.root.after(320, finish)


def finish() -> None:
    print(f"GUI dynamic preview ({target_hz} Hz target): {window.realtime_interactive_fps:.1f} fps · "
          f"quality={window.realtime_quality:.2f} · render={window.realtime_frame_ms:.1f} ms · "
          f"present={window.realtime_present_ms:.1f} ms", flush=True)
    # Full-quality motion intentionally prioritizes fidelity over a hard FPS
    # target; the smoke test verifies that frames continue to present.
    passed = window.realtime_interactive_fps > 0.0
    window.close()
    assert passed


window.root.after(50, animate)
window.run()
