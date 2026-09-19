"""Beltoforion-compatible procedural galaxy with RIOptiX 3-D materials.

The public parameters and orbit construction follow the original
Galaxy-Renderer-Typescript demo. Source radii are expressed in parsecs (the
reference code uses the parsec-to-km conversion for its velocity curve); GPU
world coordinates are expressed in kiloparsecs. Gaussian scale height, gas
volume and bloom metadata are RIOptiX extensions.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np


STAR, GAS, DUST, HII = 0.0, 1.0, 2.0, 3.0
PC_TO_KM = 3.08567758129e13
SECONDS_PER_YEAR = 365.25 * 86400.0
G = 4.30091e-3


@dataclass(frozen=True)
class GalaxyPreset:
    name: str
    radius_pc: float
    core_radius_pc: float
    angular_offset: float
    inner_eccentricity: float
    outer_eccentricity: float
    stars: int
    dark_matter: bool
    ellipse_disturbances: int
    disturbance_damping: float
    dust_render_size: float
    base_temperature: float


# Nine presets shipped by Galaxy-Renderer-Typescript, in source order.
BELTOFORION_PRESETS: tuple[GalaxyPreset, ...] = (
    GalaxyPreset("Beltoforion 1", 13000, 4000, .0004, .85, .95, 40000, True, 2, 40, 70, 4000),
    GalaxyPreset("Beltoforion 2", 16000, 4000, .0003, .80, .85, 40000, True, 0, 40, 58, 4500),
    GalaxyPreset("Beltoforion 3", 13000, 4000, .00064, .90, .90, 40000, True, 0, 0, 75, 4100),
    GalaxyPreset("Beltoforion 4", 13000, 4000, .0004, 1.35, 1.05, 40000, True, 0, 0, 70, 4500),
    GalaxyPreset("Beltoforion 5", 13000, 4500, .0002, .65, .95, 40000, True, 3, 72, 80, 4000),
    GalaxyPreset("Beltoforion 6", 15000, 4000, .0003, 1.45, 1.00, 40000, True, 0, 0, 80, 4500),
    GalaxyPreset("Beltoforion 7", 14000, 12500, .0002, .65, .95, 40000, True, 3, 72, 85, 2200),
    GalaxyPreset("Beltoforion 8", 13000, 1500, .0004, 1.10, 1.00, 40000, True, 1, 20, 80, 2800),
    GalaxyPreset("Beltoforion 9", 13000, 4000, .0004, .85, .95, 40000, True, 1, 20, 80, 4500),
)


@dataclass(frozen=True)
class GalaxyParameters:
    """Reference parameters plus explicit RIOptiX three-dimensional controls."""

    radius: float = 13000.0                 # pc
    core_radius: float = 4000.0             # pc
    angular_offset: float = .0004           # radians / pc
    core_eccentricity: float = .85
    edge_eccentricity: float = .95
    ellipse_disturbances: int = 2
    disturbance_damping: float = 40.0
    dark_matter: bool = True
    base_temperature: float = 4000.0        # K
    time_step_years: float = 100000.0
    dust_render_size: float = 70.0
    disk_sigma: float = 300.0               # pc, RIOptiX Gaussian scale height
    stars: int = 40000                      # reference/source count
    sample_multiplier: float = 4.0          # RIOptiX display quality
    gas: int = 12000                        # RIOptiX 3-D gaseous volume
    dust: int = 40000
    hii_regions: int = 400
    hii_particles: int = 8
    show_stars: bool = True
    show_gas: bool = True
    show_dust: bool = True
    show_filaments: bool = True
    show_hii: bool = True
    seed: int = 731_947
    pattern_speed: float = 0.0

    @classmethod
    def from_preset(cls, preset: int | str = 0, **extensions) -> "GalaxyParameters":
        if isinstance(preset, str):
            index = next((i for i, item in enumerate(BELTOFORION_PRESETS)
                          if item.name == preset), 0)
        else:
            index = max(0, min(len(BELTOFORION_PRESETS) - 1, int(preset)))
        item = BELTOFORION_PRESETS[index]
        result = cls(
            radius=item.radius_pc, core_radius=item.core_radius_pc,
            angular_offset=item.angular_offset,
            core_eccentricity=item.inner_eccentricity,
            edge_eccentricity=item.outer_eccentricity,
            stars=item.stars, dust=item.stars, dark_matter=item.dark_matter,
            ellipse_disturbances=item.ellipse_disturbances,
            disturbance_damping=item.disturbance_damping,
            dust_render_size=item.dust_render_size,
            base_temperature=item.base_temperature,
        )
        return replace(result, **extensions) if extensions else result

    def normalized(self) -> "GalaxyParameters":
        radius = max(1000.0, min(100000.0, float(self.radius)))
        return GalaxyParameters(
            radius=radius,
            core_radius=min(radius * .98, max(100.0, float(self.core_radius))),
            angular_offset=max(-.01, min(.01, float(self.angular_offset))),
            core_eccentricity=max(.25, min(2.0, float(self.core_eccentricity))),
            edge_eccentricity=max(.25, min(2.0, float(self.edge_eccentricity))),
            ellipse_disturbances=max(0, min(12, int(self.ellipse_disturbances))),
            disturbance_damping=max(0.0, min(500.0, float(self.disturbance_damping))),
            dark_matter=bool(self.dark_matter),
            base_temperature=max(1000.0, min(10000.0, float(self.base_temperature))),
            time_step_years=max(1.0, min(10_000_000.0, float(self.time_step_years))),
            dust_render_size=max(1.0, min(250.0, float(self.dust_render_size))),
            disk_sigma=max(5.0, min(radius * .25, float(self.disk_sigma))),
            stars=max(1000, min(500000, int(self.stars))),
            sample_multiplier=max(.25, min(8.0, float(self.sample_multiplier))),
            gas=max(0, min(500000, int(self.gas))),
            dust=max(0, min(500000, int(self.dust))),
            hii_regions=max(0, min(20000, int(self.hii_regions))),
            hii_particles=max(2, min(64, int(self.hii_particles))),
            show_stars=bool(self.show_stars), show_gas=bool(self.show_gas),
            show_dust=bool(self.show_dust), show_filaments=bool(self.show_filaments),
            show_hii=bool(self.show_hii),
            seed=int(self.seed) & 0x7FFF_FFFF,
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
    """Reference-style bulge + disc + far-field radial probability curve."""
    p = parameters
    r = np.linspace(0.0, p.radius * 2.0, bins, dtype=np.float64)
    core = max(p.core_radius, 1.0)
    bulge = .02 * np.exp(-7.669 * (np.power(np.maximum(r, 1.0) / core, .25) - 1.0))
    disc = np.exp(-r / max(p.radius / 3.0, 1.0))
    far = .03 * np.exp(-np.square((r - p.radius) / max(p.radius * .75, 1.0)))
    intensity = np.maximum(bulge + disc + far, 1e-18)
    cdf = np.cumsum((intensity[:-1] + intensity[1:]) * np.diff(r) * .5)
    cdf = np.concatenate(([0.0], cdf)); cdf /= cdf[-1]
    return r.astype(np.float32), cdf.astype(np.float32)


def _sample_radius(rng: np.random.Generator, count: int, grid: np.ndarray,
                   cdf: np.ndarray, *, uniform_outer: bool = False) -> np.ndarray:
    if count <= 0:
        return np.empty(0, dtype=np.float32)
    if uniform_outer:
        xy = rng.uniform(-1.0, 1.0, (count, 2))
        return (np.linalg.norm(xy, axis=1) * grid[-1] * .5).astype(np.float32)
    return np.interp(rng.random(count), cdf, grid).astype(np.float32)


def _eccentricity(radius: np.ndarray, p: GalaxyParameters) -> np.ndarray:
    radius = np.asarray(radius, dtype=np.float32)
    inner = 1.0 + (radius / max(p.core_radius, 1.0)) * (p.core_eccentricity - 1.0)
    middle = p.core_eccentricity + ((radius - p.core_radius) /
             max(p.radius - p.core_radius, 1.0)) * (p.edge_eccentricity - p.core_eccentricity)
    outer = p.edge_eccentricity + ((radius - p.radius) / max(p.radius, 1.0)) * (1.0 - p.edge_eccentricity)
    return np.where(radius < p.core_radius, inner,
                    np.where(radius <= p.radius, middle, outer)).astype(np.float32)


def _orbit(radius: np.ndarray, theta: np.ndarray, p: GalaxyParameters) -> tuple[np.ndarray, np.ndarray]:
    eccentricity = _eccentricity(radius, p)
    a, b = radius, radius * eccentricity
    beta = -radius * p.angular_offset
    ct, st, cb, sb = np.cos(theta), np.sin(theta), np.cos(beta), np.sin(beta)
    x = a * ct * cb - b * st * sb
    z = a * ct * sb + b * st * cb
    if p.ellipse_disturbances and p.disturbance_damping > 0:
        phase = theta * (2.0 * p.ellipse_disturbances)
        x += (a / p.disturbance_damping) * np.sin(phase)
        z += (a / p.disturbance_damping) * np.cos(phase)
    return x.astype(np.float32), z.astype(np.float32)


def _angular_velocity(radius: np.ndarray, p: GalaxyParameters) -> np.ndarray:
    """Beltoforion dark-matter/disc velocity curve, returned as rad/display-s."""
    r = np.maximum(np.asarray(radius, dtype=np.float64), 1.0)
    mass_disc = .1 * np.exp(-r / 2000.0) * r * r * np.pi * 2000.0
    mass_halo = .15 / (1.0 + np.square(r / 2500.0)) * (4.0 * np.pi * r ** 3 / 3.0)
    mass = mass_disc + 100.0 + (mass_halo if p.dark_matter else 0.0)
    velocity_km_s = 20000.0 * np.sqrt(G * mass / r)
    radians_per_year = velocity_km_s * SECONDS_PER_YEAR / (r * PC_TO_KM)
    # One realtime second represents one hundredth of a reference time step.
    # This keeps the physically derived differential curve while avoiding a
    # visually distracting many-radian jump at the compact centre.
    return np.clip(radians_per_year * p.time_step_years * .01, 0.0, 6.0).astype(np.float32)


def _component(rng: np.random.Generator, count: int, component: float,
               p: GalaxyParameters, grid: np.ndarray, cdf: np.ndarray,
               height_scale: float, *, uniform_outer: bool = False,
               filament_groups: bool = False) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if count <= 0:
        return (np.empty((0, 3), np.float32), np.empty(0, np.float32),
                np.empty((0, 4), np.float32))
    if filament_groups:
        group = 100
        centers = max(1, int(np.ceil(count / group)))
        center_r = _sample_radius(rng, centers, grid, cdf)
        center_t = rng.uniform(0, 2 * np.pi, centers)
        radius = np.repeat(center_r, group)[:count]
        theta = np.repeat(center_t, group)[:count]
        radius += rng.normal(0, p.radius / 50.0, count)
        theta += rng.normal(0, np.pi / 80.0, count)
        radius = np.clip(radius, 0, p.radius * 2)
    else:
        radius = _sample_radius(rng, count, grid, cdf, uniform_outer=uniform_outer)
        theta = rng.uniform(0, 2 * np.pi, count).astype(np.float32)
    x, z = _orbit(radius, theta, p)
    flare = .65 + .45 * np.clip(radius / p.radius, 0, 2)
    y = rng.normal(0, p.disk_sigma * height_scale * flare, count)
    positions = (np.column_stack((x, y, z)) / 1000.0).astype(np.float32)
    rn = np.clip(radius / p.radius, 0, 2)
    if component == STAR:
        brightness = rng.uniform(.10, .50, count)
        bright = rng.random(count) < (1.0 / 60.0)
        brightness[bright] += rng.uniform(.10, .40, int(np.count_nonzero(bright)))
        temperature_k = p.base_temperature + radius / 4.5 + rng.normal(0, 350, count)
        size = np.clip(rng.lognormal(-.30, .42, count), .32, 3.5)
    elif component == GAS:
        brightness = rng.uniform(.035, .16, count) * (1.15 - .25 * np.minimum(rn, 1))
        temperature_k = rng.normal(6500, 900, count)
        size = np.clip(rng.lognormal(.40, .25, count), .9, 5.0)
    else:
        brightness = rng.uniform(.02, .17, count)
        temperature_k = p.base_temperature + radius / 4.5
        size = np.clip((p.dust_render_size / 70.0) * rng.lognormal(.42, .22, count), .8, 5.5)
    temperature = np.clip((temperature_k - 1000.0) / 9000.0, 0, 1)
    metadata = np.column_stack((np.full(count, component), temperature,
                                _angular_velocity(radius, p), size)).astype(np.float32)
    return positions, np.asarray(brightness, np.float32), metadata


def generate_galaxy(parameters: GalaxyParameters = GalaxyParameters()) -> GalaxyScene:
    """Generate the reference density wave as a glowing three-dimensional scene."""
    p = parameters.normalized(); rng = np.random.default_rng(p.seed)
    grid, cdf = _radial_cdf(p)
    quality = p.sample_multiplier
    star_count = max(1000, int(round(p.stars * quality)))
    gas_count = int(round(p.gas * quality))
    dust_count = int(round(p.dust * quality))

    stars = _component(rng, star_count if p.show_stars else 0, STAR, p, grid, cdf, 1.0)
    gas = _component(rng, gas_count, GAS, p, grid, cdf, .60)
    diffuse = _component(rng, dust_count // 2 if p.show_dust else 0, DUST, p, grid, cdf, .38,
                         uniform_outer=True)
    filaments = _component(rng, dust_count - dust_count // 2 if p.show_filaments else 0,
                           DUST, p, grid, cdf, .28,
                           filament_groups=True)

    hii_count = p.hii_regions * p.hii_particles
    if p.show_hii and hii_count and len(gas[0]):
        centers = gas[0][rng.choice(len(gas[0]), p.hii_regions,
                                    replace=len(gas[0]) < p.hii_regions)]
        repeated = np.repeat(centers, p.hii_particles, axis=0)
        sigma_kpc = rng.uniform(.018, .075, p.hii_regions)
        scatter = np.repeat(sigma_kpc, p.hii_particles)
        offsets = rng.normal(0, 1, (hii_count, 3)).astype(np.float32) * scatter[:, None]
        offsets[:, 1] *= .6
        hii_pos = repeated + offsets
        local = np.linalg.norm(offsets, axis=1) / np.maximum(scatter, 1e-6)
        hii_light = (.15 + 1.20 * np.exp(-.35 * local * local)).astype(np.float32)
        radii_pc = np.linalg.norm(hii_pos[:, (0, 2)], axis=1) * 1000.0
        hii_meta = np.column_stack((np.full(hii_count, HII),
                                    np.clip(rng.normal(.60, .09, hii_count), 0, 1),
                                    _angular_velocity(radii_pc, p),
                                    np.clip(2.8 - .48 * local, .75, 3.0))).astype(np.float32)
        hii = (hii_pos.astype(np.float32), hii_light, hii_meta)
    else:
        hii = (np.empty((0, 3), np.float32), np.empty(0, np.float32),
               np.empty((0, 4), np.float32))

    visible_gas = gas if p.show_gas else (np.empty((0, 3), np.float32), np.empty(0, np.float32),
                                         np.empty((0, 4), np.float32))
    components = (stars, visible_gas, diffuse, filaments, hii)
    positions = np.ascontiguousarray(np.concatenate([item[0] for item in components]))
    brightness = np.ascontiguousarray(np.concatenate([item[1] for item in components]))
    metadata = np.ascontiguousarray(np.concatenate([item[2] for item in components]))
    return GalaxyScene(positions, brightness, metadata, p)
