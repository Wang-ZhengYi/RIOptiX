from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from galaxy_scene import DUST, GAS, HII, STAR, GalaxyParameters, generate_galaxy  # noqa: E402


class GalaxySceneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parameters = GalaxyParameters(
            radius=80.0, core_radius=18.0, arms=3, winding=4.8,
            stars=12_000, gas=4_000, dust=5_000,
            hii_regions=24, hii_particles=10, seed=20260919,
        )

    def test_generation_is_deterministic_and_gpu_ready(self) -> None:
        first = generate_galaxy(self.parameters)
        second = generate_galaxy(self.parameters)
        self.assertEqual(first.positions.dtype, np.float32)
        self.assertEqual(first.brightness.dtype, np.float32)
        self.assertEqual(first.metadata.dtype, np.float32)
        self.assertEqual(first.positions.shape[1], 3)
        self.assertEqual(first.metadata.shape, (first.particle_count, 4))
        np.testing.assert_array_equal(first.positions, second.positions)
        np.testing.assert_array_equal(first.metadata, second.metadata)
        self.assertTrue(first.positions.flags.c_contiguous)
        self.assertTrue(first.metadata.flags.c_contiguous)

    def test_all_requested_material_components_are_present(self) -> None:
        scene = generate_galaxy(self.parameters)
        components = set(np.unique(scene.metadata[:, 0]).tolist())
        self.assertEqual(components, {STAR, GAS, DUST, HII})
        self.assertTrue(np.isfinite(scene.positions).all())
        self.assertTrue(np.isfinite(scene.brightness).all())
        self.assertGreater(float(scene.brightness.min()), 0.0)

    def test_disc_has_gaussian_vertical_extent(self) -> None:
        scene = generate_galaxy(self.parameters)
        component = scene.metadata[:, 0]
        gas_y = scene.positions[component == GAS, 1]
        dust_y = scene.positions[component == DUST, 1]
        self.assertGreater(float(np.std(gas_y)), 0.05)
        # Dust is deliberately thinner than the gas layer.
        self.assertLess(float(np.std(dust_y)), float(np.std(gas_y)))
        self.assertLess(float(np.percentile(np.abs(gas_y), 99.9)), self.parameters.radius * .2)


if __name__ == "__main__":
    unittest.main()

