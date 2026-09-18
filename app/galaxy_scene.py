"""Procedural three-dimensional galaxy scene used by the realtime preview.

The radial light profile and the radius-dependent family of elliptical orbits
follow the density-wave construction demonstrated by beltoforion's
Galaxy-Renderer-Typescript.  RIOptiX extends that two-dimensional model with
component-specific Gaussian scale heights, a central bulge and material
metadata consumed directly by the GPU preview shader.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


STAR, GAS, DUST, HII = 0.0, 1.0, 2.0, 3.0


@dataclass(frozen=True)
class GalaxyParameters:
    """Parameters for a deterministic, fake but physically inspired galaxy."""

    radius: float = 120.0
    core_radius: float = 30.0
    arms: int = 4
    winding: float = 5.4
    core_eccentricity: float = 0.78
    edge_eccentricity: float = 0.96
    disk_sigma: float = 0.028
    stars: int = 170_000
    gas: int = 62_000
    dust: int = 72_000
    hii_regions: int = 520
    hii_particles: int = 24
    seed: int = 731_947
    rotation_speed: float = 0.035
    pattern_speed: float = 0.012

    def normalized(self) -> "GalaxyParameters":
        radius = max(10.0, float(self.radius))
        return GalaxyParameters(
            radius=radius,
            core_radius=min(radius * .85, max(radius * .03, float(self.core_radius))),
            arms=max(1, min(8, int(self.arms))),
            winding=max(.2, min(12.0, float(self.winding))),
            core_eccentricity=max(.35, min(1.0, float(self.core_eccentricity))),
            edge_eccentricity=max(.35, min(1.0, float(self.edge_eccentricity))),
            disk_sigma=max(.001, min(.25, float(self.disk_sigma))),
            stars=max(1_000, min(2_000_000, int(self.stars))),
            gas=max(0, min(1_000_000, int(self.gas))),
            dust=max(0, min(1_000_000, int(self.dust))),
            hii_regions=max(0, min(20_000, int(self.hii_regions))),
            hii_particles=max(1, min(128, int(self.hii_particles))),
            seed=int(self.seed) & 0x7FFF_FFFF,
            rotation_speed=max(0.0, min(2.0, float(self.rotation_speed))),
            pattern_speed=max(-2.0, min(2.0, float(self.pattern_speed))),
        )


@dataclass(frozen=True)
class GalaxyScene:
    positions: np.ndarray
    brightness: np.ndarray
    metadata: np.ndarray
    parameters: GalaxyParameters

    @property
    def particle_count(self) -> int:
        return int(len(self.positions))


def _radial_cdf(parameters: GalaxyParameters, bins: int = 8192) -> tuple[np.ndarray, np.ndarray]:
    """Build the bulge + exponential-disc cumulative radial distribution."""
    p = parameters
    r = np.linspace(0.0, p.radius, bins, dtype=np.float64)
    # A softened de Vaucouleurs-like central profile joined continuously to
    # an exponential disc, matching the construction of the reference model.
    bulge = np.exp(-3.25 * np.power(r / max(p.core_radius, 1e-6), .25))
    core_value = float(np.exp(-3.25))
    scale = p.radius / 3.0
    disc = core_value * np.exp(-(r - p.core_radius) / max(scale, 1e-6))
    intensity = np.where(r <= p.core_radius, bulge, disc)
    # Annular area is part of the sampling measure.
    pdf = np.maximum(intensity * np.maximum(r, p.radius / bins), 1e-18)
    cdf = np.cumsum((pdf[:-1] + pdf[1:]) * np.diff(r) * .5)
    cdf = np.concatenate(([0.0], cdf))
    cdf /= cdf[-1]
    return r.astype(np.float32), cdf.astype(np.float32)


def _sample_radius(rng: np.random.Generator, count: int, grid: np.ndarray,
                   cdf: np.ndarray, outer_bias: float = 0.0) -> np.ndarray:
    if count <= 0:
        return np.empty(0, dtype=np.float32)
    quantiles = rng.random(count)
    if outer_bias:
        quantiles = np.power(quantiles, max(.2, 1.0 - outer_bias))
    return np.interp(quantiles, cdf, grid).astype(np.float32)


def _eccentricity(radius: np.ndarray, p: GalaxyParameters) -> np.ndarray:
    core_t = np.clip(radius / p.core_radius, 0.0, 1.0)
    outer_t = np.clip((radius - p.core_radius) / max(p.radius - p.core_radius, 1e-6), 0.0, 1.0)
    inner = 1.0 + (p.core_eccentricity - 1.0) * core_t
    outer = p.core_eccentricity + (p.edge_eccentricity - p.core_eccentricity) * outer_t
    return np.where(radius <= p.core_radius, inner, outer).astype(np.float32)


def _disc_component(rng: np.random.Generator, count: int, component: float,
                    p: GalaxyParameters, radial_grid: np.ndarray, radial_cdf: np.ndarray,
                    arm_strength: float, arm_width: float, scale_height: float,
                    radial_jitter: float = 0.0, outer_bias: float = 0.0
                    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Sample one Gaussian-disc component from the shared density wave."""
    if count <= 0:
        empty = np.empty((0, 3), dtype=np.float32)
        return empty, np.empty(0, np.float32), np.empty((0, 4), np.float32), np.empty(0, np.float32)
    radius = _sample_radius(rng, count, radial_grid, radial_cdf, outer_bias)
    if radial_jitter:
        radius = np.clip(radius + rng.normal(0.0, radial_jitter * p.radius, count), 0.0, p.radius)
    rn = radius / p.radius
    random_phase = rng.uniform(0.0, 2.0 * np.pi, count).astype(np.float32)
    # The reference renderer rotates every elliptical orbit as a function of
    # radius.  Here that orbit tilt is also the phase of an explicit density
    # wave.  A component-dependent fraction is drawn close to one of its arm
    # crests; the remainder stays diffuse, so arms are continuous without
    # becoming rigid particle tubes.
    orbit_tilt = (rn * p.winding).astype(np.float32)
    arm_index = rng.integers(0, p.arms, count)
    arm_phase = orbit_tilt + arm_index.astype(np.float32) * (2.0 * np.pi / p.arms)
    arm_phase += rng.normal(0.0, arm_width, count).astype(np.float32)
    on_arm = rng.random(count) < arm_strength
    orbit_phase = np.where(on_arm, arm_phase, random_phase).astype(np.float32)
    wave = .5 + .5 * np.cos(p.arms * (orbit_phase - orbit_tilt))
    eccentricity = _eccentricity(radius, p)
    # Convert the radius-dependent eccentricity into the polar radius of the
    # corresponding tilted ellipse.  This retains the reference orbit family
    # while keeping the wave crest geometrically explicit.
    relative_phase = orbit_phase - orbit_tilt
    polar_scale = eccentricity / np.sqrt(
        np.square(eccentricity * np.cos(relative_phase)) + np.square(np.sin(relative_phase)))
    orbital_radius = radius * polar_scale
    x = orbital_radius * np.cos(orbit_phase)
    z = orbital_radius * np.sin(orbit_phase)
    # The requested Gaussian-disc assumption.  Scale height gently flares in
    # the outer disc, as real gas and stellar discs commonly do.
    sigma = p.radius * scale_height * (.55 + .75 * rn)
    y = rng.normal(0.0, sigma, count).astype(np.float32)
    positions = np.column_stack((x, y, z)).astype(np.float32)

    wave_density = np.power(np.clip(wave, 0.0, 1.0), .65)
    central = np.exp(-2.2 * rn)
    brightness = (.18 + .82 * wave_density) * (.45 + .55 * central)
    brightness *= rng.lognormal(mean=-.04, sigma=.30, size=count)
    brightness = np.maximum(brightness, .01).astype(np.float32)

    if component == STAR:
        # Temperature metadata is normalized 2500 K -> 12000 K.  The shader
        # converts it to a warm-white/blue-white stellar palette.
        temperature = np.clip(rng.normal(.48 + .18 * (1.0 - rn), .18, count), 0.0, 1.0)
        size = np.clip(rng.lognormal(-.18, .48, count), .35, 4.5)
    elif component == GAS:
        temperature = np.clip(.35 + .25 * wave_density + rng.normal(0, .08, count), 0.0, 1.0)
        size = np.clip(rng.lognormal(.35, .28, count), .8, 5.0)
    else:  # dust
        temperature = np.clip(.10 + .18 * wave_density + rng.normal(0, .05, count), 0.0, 1.0)
        size = np.clip(rng.lognormal(.55, .25, count), 1.1, 6.0)
    # Differential rotation is evaluated in the vertex shader.  The soft core
    # avoids a singular angular velocity at r=0.
    angular_speed = p.rotation_speed / np.sqrt(.08 + rn)
    metadata = np.column_stack((np.full(count, component), temperature,
                                angular_speed, size)).astype(np.float32)
    return positions, brightness, metadata, radius


def generate_galaxy(parameters: GalaxyParameters = GalaxyParameters()) -> GalaxyScene:
    """Generate all galaxy components into GPU-ready contiguous arrays."""
    p = parameters.normalized()
    rng = np.random.default_rng(p.seed)
    radial_grid, radial_cdf = _radial_cdf(p)

    star_pos, star_light, star_meta, _ = _disc_component(
        rng, p.stars, STAR, p, radial_grid, radial_cdf,
        arm_strength=.46, arm_width=.055, scale_height=p.disk_sigma,
    )
    gas_pos, gas_light, gas_meta, _ = _disc_component(
        rng, p.gas, GAS, p, radial_grid, radial_cdf,
        arm_strength=.84, arm_width=.030, scale_height=p.disk_sigma * .58,
        radial_jitter=.006, outer_bias=.12,
    )
    dust_pos, dust_light, dust_meta, _ = _disc_component(
        rng, p.dust, DUST, p, radial_grid, radial_cdf,
        arm_strength=.90, arm_width=.022, scale_height=p.disk_sigma * .42,
        radial_jitter=.004, outer_bias=.18,
    )

    # A compact old-star bulge keeps the centre three-dimensional even when
    # the camera dives through the otherwise thin Gaussian disc.
    bulge_count = max(2_000, p.stars // 7)
    bulge_sigma = p.core_radius * .42
    bulge_pos = rng.normal(0.0, bulge_sigma, (bulge_count, 3)).astype(np.float32)
    bulge_pos[:, 1] *= .72
    bulge_radius = np.linalg.norm(bulge_pos, axis=1)
    keep = bulge_radius <= p.core_radius * 1.8
    bulge_pos = bulge_pos[keep]
    bulge_radius = bulge_radius[keep]
    bulge_light = np.clip(1.7 * np.exp(-bulge_radius / max(1.0, p.core_radius)), .08, 1.7).astype(np.float32)
    bulge_meta = np.column_stack((
        np.full(len(bulge_pos), STAR),
        np.clip(rng.normal(.34, .10, len(bulge_pos)), 0.0, 1.0),
        np.full(len(bulge_pos), p.rotation_speed * .32),
        np.clip(rng.lognormal(.05, .42, len(bulge_pos)), .5, 5.0),
    )).astype(np.float32)

    # HII regions are coherent little volumes embedded in the gas arms rather
    # than isolated points.  This yields a visible red/magenta core and a
    # broader ionized-gas halo with one draw buffer.
    hii_count = p.hii_regions * p.hii_particles
    hii_pos = np.empty((0, 3), np.float32)
    hii_light = np.empty(0, np.float32)
    hii_meta = np.empty((0, 4), np.float32)
    if hii_count and len(gas_pos):
        center_indices = rng.choice(len(gas_pos), size=p.hii_regions, replace=len(gas_pos) < p.hii_regions)
        centers = gas_pos[center_indices]
        repeated = np.repeat(centers, p.hii_particles, axis=0)
        cluster_sigma = p.radius * rng.uniform(.0012, .0045, p.hii_regions)
        scatter = np.repeat(cluster_sigma, p.hii_particles)
        offsets = rng.normal(0.0, 1.0, (hii_count, 3)).astype(np.float32)
        offsets *= scatter[:, None].astype(np.float32)
        offsets[:, 1] *= .55
        hii_pos = repeated + offsets
        local_distance = np.linalg.norm(offsets, axis=1) / np.maximum(scatter, 1e-6)
        hii_light = (1.25 * np.exp(-.32 * local_distance * local_distance) + .15).astype(np.float32)
        rn = np.linalg.norm(hii_pos[:, (0, 2)], axis=1) / p.radius
        hii_meta = np.column_stack((
            np.full(hii_count, HII), np.clip(rng.normal(.72, .10, hii_count), 0.0, 1.0),
            p.rotation_speed / np.sqrt(.08 + rn),
            np.clip(2.5 - .50 * local_distance, .65, 2.7),
        )).astype(np.float32)

    positions = np.ascontiguousarray(np.concatenate((star_pos, bulge_pos, gas_pos, dust_pos, hii_pos)))
    brightness = np.ascontiguousarray(np.concatenate((star_light, bulge_light, gas_light, dust_light, hii_light)))
    metadata = np.ascontiguousarray(np.concatenate((star_meta, bulge_meta, gas_meta, dust_meta, hii_meta)))
    return GalaxyScene(positions, brightness, metadata, p)
