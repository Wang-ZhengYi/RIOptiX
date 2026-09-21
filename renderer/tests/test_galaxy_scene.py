from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from galaxy_scene import (BELTOFORION_PRESETS, DUST, GAS, HII, STAR,  # noqa: E402
                          GalaxyParameters, _eccentricity, _orbit, generate_galaxy)


class GalaxySceneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parameters = GalaxyParameters.from_preset(
            0, stars=3000, gas=1000, dust=1200, sample_multiplier=1,
            hii_regions=24, hii_particles=4, seed=20260919,
        )

    def test_reference_defaults_and_presets_are_physical(self) -> None:
        default = GalaxyParameters()
        self.assertEqual(default.radius, 13000)
        self.assertEqual(default.core_radius, 4000)
        self.assertAlmostEqual(default.angular_offset, .0004)
        self.assertEqual(len(BELTOFORION_PRESETS), 9)
        seventh = GalaxyParameters.from_preset(6)
        self.assertEqual((seventh.radius, seventh.core_radius), (14000, 12500))
        self.assertEqual(seventh.ellipse_disturbances, 3)

    def test_generation_is_deterministic_and_gpu_ready(self) -> None:
        first = generate_galaxy(self.parameters)
        second = generate_galaxy(self.parameters)
        self.assertEqual(first.positions.dtype, np.float32)
        self.assertEqual(first.brightness.dtype, np.float32)
        self.assertEqual(first.metadata.shape, (first.particle_count, 4))
        self.assertEqual(first.orbits.shape, (first.particle_count, 4))
        np.testing.assert_array_equal(first.positions, second.positions)
        np.testing.assert_array_equal(first.metadata, second.metadata)
        np.testing.assert_array_equal(first.orbits, second.orbits)
        self.assertTrue(first.positions.flags.c_contiguous)
        self.assertTrue(first.orbits.flags.c_contiguous)
        # World coordinates are kpc even though controls are parsecs.
        self.assertLess(float(np.percentile(np.linalg.norm(first.positions[:, (0, 2)], axis=1), 99.9)), 30)
        # The visible disc must taper near the configured optical radius.  A
        # previous double-wound density wave created an artificial one-sided
        # streamer extending far outside the galaxy.
        radial = np.linalg.norm(first.positions[:, (0, 2)], axis=1)
        self.assertLess(float(np.percentile(radial, 99.5)),
                        self.parameters.radius / 1000.0 * 1.32)

    def test_all_3d_material_components_are_present(self) -> None:
        scene = generate_galaxy(self.parameters)
        self.assertEqual(set(np.unique(scene.metadata[:, 0]).tolist()), {STAR, GAS, DUST, HII})
        self.assertEqual(int(np.count_nonzero(scene.metadata[:, 0] == STAR)), self.parameters.stars)
        self.assertTrue(np.isfinite(scene.positions).all())
        self.assertGreater(float(scene.brightness.min()), 0.0)
        gas_y = scene.positions[scene.metadata[:, 0] == GAS, 1]
        dust_y = scene.positions[scene.metadata[:, 0] == DUST, 1]
        self.assertGreater(float(np.std(gas_y)), .01)
        self.assertLess(float(np.std(dust_y)), float(np.std(gas_y)))

    def test_reference_eccentricity_has_three_radial_regions(self) -> None:
        p = self.parameters.normalized()
        radii = np.array([0, p.core_radius, p.radius, 2 * p.radius], np.float32)
        eccentricity = _eccentricity(radii, p)
        np.testing.assert_allclose(eccentricity,
                                   [1, p.core_eccentricity, p.edge_eccentricity, 1],
                                   atol=1e-5)

    def test_orbit_elements_follow_reference_ellipse_equation(self) -> None:
        p = self.parameters.normalized()
        radius = np.array([500.0, p.core_radius, p.radius], np.float32)
        theta = np.array([.2, 1.1, 2.4], np.float32)
        x, z, elements = _orbit(radius, theta, p)
        np.testing.assert_allclose(elements[:, 0], radius / 1000.0, atol=1e-6)
        np.testing.assert_allclose(elements[:, 1], radius * _eccentricity(radius, p) / 1000.0,
                                   atol=1e-6)
        np.testing.assert_allclose(elements[:, 2], theta, atol=1e-6)
        np.testing.assert_allclose(elements[:, 3], -radius * p.angular_offset, atol=1e-6)
        self.assertTrue(np.isfinite(x).all() and np.isfinite(z).all())

    def test_dark_matter_changes_reference_velocity_curve(self) -> None:
        with_halo = generate_galaxy(self.parameters)
        no_halo = generate_galaxy(GalaxyParameters.from_preset(
            0, stars=3000, gas=1000, dust=1200, sample_multiplier=1,
            hii_regions=24, hii_particles=4, seed=20260919, dark_matter=False,
        ))
        self.assertGreater(float(np.median(with_halo.metadata[:, 2])),
                           float(np.median(no_halo.metadata[:, 2])))

    def test_visual_controls_have_observable_scene_effects(self) -> None:
        """Guard against UI controls silently becoming decorative again."""
        base = generate_galaxy(self.parameters)
        star = base.metadata[:, 0] == STAR
        dust = base.metadata[:, 0] == DUST

        hotter = generate_galaxy(replace(self.parameters, base_temperature=9000))
        self.assertGreater(float(np.median(hotter.metadata[star, 1])),
                           float(np.median(base.metadata[star, 1])) + .04)

        faster = generate_galaxy(replace(self.parameters, time_step_years=300000))
        self.assertGreater(float(np.median(faster.metadata[:, 2])),
                           float(np.median(base.metadata[:, 2])) * 2.5)

        larger_dust = generate_galaxy(replace(self.parameters, dust_render_size=130))
        self.assertGreater(float(np.median(larger_dust.metadata[dust, 3])),
                           float(np.median(base.metadata[dust, 3])) * 1.45)

        thicker = generate_galaxy(replace(self.parameters, disk_sigma=900))
        base_disc = base.metadata[:, 0] != HII
        thick_disc = thicker.metadata[:, 0] != HII
        self.assertGreater(float(np.std(thicker.positions[thick_disc, 1])),
                           float(np.std(base.positions[base_disc, 1])) * 1.7)

        # Arm count, pitch and strength must alter material placement while all
        # particles continue to carry valid closed elliptical orbit elements.
        for changed in (
                replace(self.parameters, arms=4),
                replace(self.parameters, pitch_angle_deg=29),
                replace(self.parameters, arm_strength=.95)):
            scene = generate_galaxy(changed)
            self.assertGreater(float(np.mean(np.abs(scene.positions - base.positions))), .01)
            self.assertTrue(np.isfinite(scene.orbits).all())


if __name__ == "__main__":
    unittest.main()
