"""Headless visual QA for the Beltoforion-compatible galaxy geometry."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))
from galaxy_scene import DUST, GAS, HII, STAR, GalaxyParameters, generate_galaxy  # noqa: E402


def main() -> None:
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "artifacts" / "galaxy_geometry.png"
    scene = generate_galaxy(GalaxyParameters())
    size = 1200
    extent = 28.0
    x, z = scene.positions[:, 0], scene.positions[:, 2]
    component = scene.metadata[:, 0]
    rgb = np.zeros((size, size, 3), np.float32)
    palette = {STAR: (1.0, .82, .58), GAS: (.08, .38, .92),
               DUST: (.72, .10, .035), HII: (1.0, .05, .25)}
    for key, color in palette.items():
        mask = component == key
        layer, _, _ = np.histogram2d(z[mask], x[mask], bins=size,
                                     range=((-extent, extent), (-extent, extent)),
                                     weights=scene.brightness[mask])
        layer = np.log1p(layer * (26 if key == STAR else 42))
        layer /= max(float(np.percentile(layer[layer > 0], 99.8)) if np.any(layer > 0) else 1, 1e-6)
        for channel in range(3):
            rgb[:, :, channel] += layer * color[channel]
    rgb = np.clip(rgb, 0, 1)
    core = Image.fromarray(np.uint8(np.power(rgb, .70) * 255), "RGB")
    glow = core.filter(ImageFilter.GaussianBlur(5))
    result = Image.blend(core, glow, .28)
    output.parent.mkdir(parents=True, exist_ok=True)
    result.save(output)
    print(f"saved {output} · {scene.particle_count:,} particles")


if __name__ == "__main__":
    main()
