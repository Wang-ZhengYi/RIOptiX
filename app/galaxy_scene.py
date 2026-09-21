"""Physically layered, Beltoforion-compatible realtime galaxy scene.

The reference density-wave presets remain available, while the 3-D structure
follows the local ``cosmic_blender_treck/galaxy`` model: stellar populations,
young/intermediate/old stellar populations with different scale heights, a
Hernquist bulge, a triaxial bar, thin gas and dust discs, and arm-bound HII
regions.  Spiral geometry and motion use Beltoforion's tilted elliptical orbit
family. Source controls use parsecs; GPU world coordinates use kiloparsecs.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np


STAR, GAS, DUST, HII = 0.0, 1.0, 2.0, 3.0
PC_TO_KM = 3.08567758129e13
SECONDS_PER_YEAR = 365.25 * 86400.0
G = 4.30091e-3

# OBAFGKM main-sequence anchors and relative luminosity proxies adapted from
# cosmic_blender_treck/galaxy/spectra.py. Temperature, not the label, is sent
# to the GPU so the final colour comes from a continuous blackbody model.
SPECTRAL_TEMPERATURE = np.array([40000, 17000, 8500, 6700, 5600, 4300, 3000], np.float32)
SPECTRAL_BRIGHTNESS = np.array([12.0, 6.5, 3.0, 2.0, 1.2, .7, .3], np.float32)
SPECTRAL_SIZE = np.array([4.0, 2.8, 1.8, 1.3, 1.05, .90, .78], np.float32)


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
    radius: float = 13000.0
    core_radius: float = 4000.0
    angular_offset: float = .0004
    core_eccentricity: float = .85
    edge_eccentricity: float = .95
    ellipse_disturbances: int = 2
    disturbance_damping: float = 40.0
    dark_matter: bool = True
    base_temperature: float = 4000.0
    time_step_years: float = 100000.0
    dust_render_size: float = 70.0
    disk_sigma: float = 300.0       # global population-height multiplier
    arms: int = 2
    pitch_angle_deg: float = 14.0
    arm_strength: float = .55
    young_fraction: float = .06
    intermediate_fraction: float = .28
    # ``stars`` is the exact total stellar point budget (disc + bulge + bar),
    # so the startup choice has predictable semantics.  The separate quality
    # multiplier only increases the continuous interstellar medium sampling.
    stars: int = 400000
    sample_multiplier: float = 1.0
    gas: int = 80000
    dust: int = 60000
    # HII regions are unresolved star-forming complexes at galaxy scale.  A
    # smaller number of softly sampled complexes looks much closer to an
    # optical survey image than hundreds of opaque pink point markers.
    hii_regions: int = 180
    hii_particles: int = 16
    show_stars: bool = True
    show_gas: bool = True
    show_dust: bool = True
    show_filaments: bool = True
    show_hii: bool = True
    seed: int = 731_947
    pattern_speed: float = .002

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
            # The website's 40k count is reference metadata, not a quality
            # reset.  RIOptiX keeps its production stellar budget independent
            # from the selected density-wave geometry preset.
            stars=cls().stars, dark_matter=item.dark_matter,
            ellipse_disturbances=item.ellipse_disturbances,
            disturbance_damping=item.disturbance_damping,
            dust_render_size=item.dust_render_size,
            base_temperature=item.base_temperature,
        )
        return replace(result, **extensions) if extensions else result

    def normalized(self) -> "GalaxyParameters":
        radius = max(5000.0, min(50000.0, float(self.radius)))
        young = max(.005, min(.25, float(self.young_fraction)))
        intermediate = max(.05, min(.60, float(self.intermediate_fraction)))
        if young + intermediate > .85:
            intermediate = .85 - young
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
            disk_sigma=max(20.0, min(1500.0, float(self.disk_sigma))),
            arms=max(1, min(6, int(self.arms))),
            pitch_angle_deg=max(5.0, min(35.0, float(self.pitch_angle_deg))),
            arm_strength=max(0.0, min(1.0, float(self.arm_strength))),
            young_fraction=young, intermediate_fraction=intermediate,
            stars=max(1000, min(2_000_000, int(self.stars))),
            sample_multiplier=max(.25, min(8.0, float(self.sample_multiplier))),
            gas=max(0, min(500000, int(self.gas))),
            dust=max(0, min(500000, int(self.dust))),
            hii_regions=max(0, min(20000, int(self.hii_regions))),
            hii_particles=max(2, min(64, int(self.hii_particles))),
            show_stars=bool(self.show_stars), show_gas=bool(self.show_gas),
            show_dust=bool(self.show_dust), show_filaments=bool(self.show_filaments),
            show_hii=bool(self.show_hii), seed=int(self.seed) & 0x7FFF_FFFF,
            pattern_speed=max(-2.0, min(2.0, float(self.pattern_speed))),
        )


@dataclass(frozen=True)
class GalaxyScene:
    positions: np.ndarray
    brightness: np.ndarray
    metadata: np.ndarray
    orbits: np.ndarray
    parameters: GalaxyParameters

    @property
    def particle_count(self) -> int:
        return int(len(self.positions))


def _radial_cdf(parameters: GalaxyParameters, bins: int = 8192) -> tuple[np.ndarray, np.ndarray]:
    """Beltoforion-compatible bulge/disc/far-field cumulative distribution."""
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


def _eccentricity(radius: np.ndarray, p: GalaxyParameters) -> np.ndarray:
    radius = np.asarray(radius, dtype=np.float32)
    inner = 1.0 + radius / max(p.core_radius, 1.0) * (p.core_eccentricity - 1.0)
    middle = p.core_eccentricity + ((radius - p.core_radius) /
             max(p.radius - p.core_radius, 1.0)) * (p.edge_eccentricity - p.core_eccentricity)
    outer = p.edge_eccentricity + (radius - p.radius) / max(p.radius, 1.0) * (1.0 - p.edge_eccentricity)
    return np.where(radius < p.core_radius, inner,
                    np.where(radius <= p.radius, middle, outer)).astype(np.float32)


def _orbit(radius: np.ndarray, theta: np.ndarray, p: GalaxyParameters
           ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Evaluate Beltoforion's tilted ellipse and retain its orbit elements.

    The reference renderer stores ``a``, ``b``, ``theta0`` and ``tiltAngle``
    per particle, then evaluates the same equation in the vertex shader while
    advancing theta.  Keeping that exact source of truth prevents a bright
    core, its bloom and its dust/HII companions from taking different paths.
    """
    a = np.asarray(radius, np.float32)
    theta = np.asarray(theta, np.float32)
    b = a * _eccentricity(a, p)
    beta = _orbit_tilt(a, p)
    co, si = np.cos(beta), np.sin(beta)
    x = a * np.cos(theta) * co - b * np.sin(theta) * si
    z = a * np.cos(theta) * si + b * np.sin(theta) * co
    if p.ellipse_disturbances and p.disturbance_damping > 0:
        harmonic = theta * np.float32(2 * p.ellipse_disturbances)
        x += (a / np.float32(p.disturbance_damping)) * np.sin(harmonic)
        z += (a / np.float32(p.disturbance_damping)) * np.cos(harmonic)
    elements = np.column_stack((a / 1000.0, b / 1000.0, theta, beta)).astype(np.float32)
    return x.astype(np.float32), z.astype(np.float32), elements


def _orbit_tilt(radius: np.ndarray, p: GalaxyParameters) -> np.ndarray:
    """Return the single Beltoforion ellipse-family orientation field."""
    return -np.asarray(radius, np.float32) * np.float32(p.angular_offset)


def _circular_orbits(positions: np.ndarray) -> np.ndarray:
    """Give non-disc bulge/bar particles stable circular orbit elements."""
    positions = np.asarray(positions, np.float32)
    radius = np.hypot(positions[:, 0], positions[:, 2])
    theta = np.arctan2(positions[:, 2], positions[:, 0])
    return np.column_stack((radius, radius, theta, np.zeros(len(radius), np.float32))).astype(np.float32)


def _angular_velocity(radius: np.ndarray, p: GalaxyParameters) -> np.ndarray:
    r = np.maximum(np.asarray(radius, np.float64), 1.0)
    mass_disc = .1 * np.exp(-r / 2000.0) * r * r * np.pi * 2000.0
    mass_halo = .15 / (1.0 + np.square(r / 2500.0)) * (4.0 * np.pi * r ** 3 / 3.0)
    mass = mass_disc + 100.0 + (mass_halo if p.dark_matter else 0.0)
    velocity = 20000.0 * np.sqrt(G * mass / r)
    radians_per_year = velocity * SECONDS_PER_YEAR / (r * PC_TO_KM)
    return np.clip(radians_per_year * p.time_step_years * .01, 0.0, 6.0).astype(np.float32)


def _outer_taper(radius: np.ndarray, p: GalaxyParameters) -> np.ndarray:
    # The input radius denotes the visible optical disc.  The old 1.65R tail
    # left a few highly coherent particles far beyond the disc and read as a
    # tidal streamer even for an isolated galaxy.
    start, end = p.radius * .82, p.radius * 1.28
    t = np.clip((radius - start) / max(end - start, 1.0), 0, 1)
    return 1.0 - t * t * (3.0 - 2.0 * t)


def _sample_exponential(rng: np.random.Generator, count: int, p: GalaxyParameters,
                        scale: float = 1.0, minimum: float = 150.0) -> np.ndarray:
    if count <= 0:
        return np.empty(0, np.float32)
    result = np.empty(count, np.float32); filled = 0
    scale_length = p.radius / 3.7 * scale
    maximum = p.radius * 1.32
    f_min, f_max = 1 - np.exp(-minimum / scale_length), 1 - np.exp(-maximum / scale_length)
    while filled < count:
        batch = max(1024, int((count - filled) * 1.4))
        candidate = -scale_length * np.log(1 - rng.uniform(f_min, f_max, batch))
        accepted = candidate[rng.random(batch) < _outer_taper(candidate, p)]
        take = min(len(accepted), count - filled)
        result[filled:filled + take] = accepted[:take]; filled += take
    return result


def _spiral_theta(rng: np.random.Generator, radius: np.ndarray, p: GalaxyParameters,
                  fraction: float, width_kpc: float, offset: float = 0.0) -> np.ndarray:
    """Sample a Beltoforion orbit phase with optional star-forming arm bias.

    The orbit itself remains the tilted ellipse used by the reference model.
    The logarithmic term only controls where short-lived stars and interstellar
    material are *born* on that orbit.  Subtracting the ellipse tilt prevents
    the old double-winding artefact while making arm count, pitch and contrast
    independently observable again.
    """
    count = len(radius)
    random_phase = rng.uniform(0.0, 2.0 * np.pi, count) + offset
    strength = max(0.0, min(1.0, float(p.arm_strength)))
    # Only the short-lived/material subset is arm biased.  Keeping most orbit
    # phases uniform preserves the smooth Beltoforion density wave and avoids
    # the artificial luminous rings produced by pinning an entire component.
    membership = max(0.0, min(.32, .32 * float(fraction) * strength))
    if count == 0 or membership <= 0:
        return random_phase.astype(np.float32)

    arms = max(1, int(p.arms))
    arm_index = rng.integers(0, arms, count)
    pitch = np.radians(max(5.0, min(35.0, float(p.pitch_angle_deg))))
    reference = max(float(p.core_radius) * .28, 250.0)
    target_angle = (-np.log(np.maximum(radius, reference) / reference) / np.tan(pitch) +
                    arm_index * (2.0 * np.pi / arms) + offset)
    # width_kpc is a visible transverse width.  Convert it to angular scatter
    # and widen weak arms smoothly instead of switching to a different model.
    angular_width = np.clip((width_kpc * 1000.0) / np.maximum(radius, 350.0), .025, .55)
    angular_width *= 1.35 - .65 * strength
    arm_phase = target_angle - _orbit_tilt(radius, p)
    arm_phase += rng.normal(0.0, angular_width, count)
    radial_gate = np.clip((radius - p.core_radius * .12) /
                          max(p.radius * .30, 1.0), 0.0, 1.0)
    use_arm = rng.random(count) < membership * (.30 + .70 * radial_gate)
    return np.where(use_arm, arm_phase, random_phase).astype(np.float32)


def _temperature_metadata(temperature: np.ndarray) -> np.ndarray:
    temperature = np.clip(np.asarray(temperature, np.float32), 2400, 52000)
    return (np.log(temperature / 2400.0) / np.log(52000.0 / 2400.0)).astype(np.float32)


def _temperature_scale(p: GalaxyParameters) -> float:
    """Map the website's base-temperature control to visible stellar colour."""
    return float(np.clip((p.base_temperature / 4000.0) ** .32, .62, 1.38))


def _medium_temperature_bias(p: GalaxyParameters) -> float:
    return float(np.clip((p.base_temperature - 4000.0) / 6000.0, -.5, 1.0))


def _stellar_population(rng: np.random.Generator, count: int, p: GalaxyParameters,
                        spectral_indices: tuple[int, ...], probabilities: tuple[float, ...],
                        scale_height_pc: float, arm_fraction: float,
                        radial_scale: float = 1.0
                        ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    radius = _sample_exponential(rng, count, p, radial_scale)
    # Older populations are dynamically hotter and therefore much less
    # confined to the mathematical arm ridge than short-lived blue stars.
    arm_width = .75 + .65 * (1.0 - arm_fraction)
    theta = _spiral_theta(rng, radius, p, arm_fraction, arm_width)
    x, z, orbits = _orbit(radius, theta, p)
    height_scale = p.disk_sigma / 300.0
    y = rng.normal(0, scale_height_pc * height_scale, count)
    positions = (np.column_stack((x, y, z)) / 1000.0).astype(np.float32)
    spec = rng.choice(np.asarray(spectral_indices), count, p=np.asarray(probabilities))
    temperatures = (SPECTRAL_TEMPERATURE[spec] * _temperature_scale(p) *
                    rng.lognormal(0, .035, count))
    # Most stars in an external galaxy are unresolved background light; only
    # the luminous tail should become individually visible.  The narrower
    # distribution also prevents ordinary old stars from turning into a field
    # of equal-sized white beads in the realtime renderer.
    brightness = SPECTRAL_BRIGHTNESS[spec] * rng.lognormal(-.20, .25, count)
    brightness *= np.sqrt(_outer_taper(radius, p))
    size = SPECTRAL_SIZE[spec] * rng.lognormal(-.08, .24, count)
    metadata = np.column_stack((np.full(count, STAR), _temperature_metadata(temperatures),
                                _angular_velocity(radius, p), np.clip(size, .45, 5.5))).astype(np.float32)
    return positions, np.maximum(brightness, .015).astype(np.float32), metadata, orbits


def _bulge(rng: np.random.Generator, count: int, p: GalaxyParameters
           ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    scale = p.radius * .054
    result = np.empty(count, np.float32); filled = 0
    maximum = min(p.core_radius * 1.8, p.radius * .42)
    while filled < count:
        batch = max(1024, (count - filled) * 2)
        u = rng.uniform(.001, .94, batch)
        candidate = scale * np.sqrt(u) / (1 - np.sqrt(u))
        accepted = candidate[candidate < maximum]
        take = min(len(accepted), count - filled)
        result[filled:filled + take] = accepted[:take]; filled += take
    cos_theta = rng.uniform(-1, 1, count); sin_theta = np.sqrt(1 - cos_theta ** 2)
    phi = rng.uniform(0, 2 * np.pi, count)
    positions = np.column_stack((result * sin_theta * np.cos(phi),
                                 result * cos_theta * .82,
                                 result * sin_theta * np.sin(phi))).astype(np.float32) / 1000.0
    spec = rng.choice(np.array([4, 5, 6]), count, p=(.10, .50, .40))
    brightness = SPECTRAL_BRIGHTNESS[spec] * (.72 + 1.20 * np.exp(-result / scale))
    temperatures = SPECTRAL_TEMPERATURE[spec] * _temperature_scale(p)
    metadata = np.column_stack((np.full(count, STAR), _temperature_metadata(temperatures),
                                _angular_velocity(result, p) * .32,
                                np.clip(SPECTRAL_SIZE[spec] * 1.15, .7, 2.0))).astype(np.float32)
    return positions, brightness.astype(np.float32), metadata, _circular_orbits(positions)


def _bar(rng: np.random.Generator, count: int, p: GalaxyParameters
         ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    a, b, c = p.radius * .27, p.radius * .062, p.radius * .027
    xyz = np.empty((count, 3), np.float32); filled = 0
    while filled < count:
        batch = max(1024, (count - filled) * 3)
        candidate = np.column_stack((rng.normal(0, a, batch), rng.normal(0, c, batch),
                                     rng.normal(0, b, batch)))
        m2 = (candidate[:, 0] / a) ** 2 + (candidate[:, 1] / c) ** 2 + (candidate[:, 2] / b) ** 2
        accepted = candidate[(m2 < 6.25) & (rng.random(batch) < np.exp(-m2 / 2))]
        take = min(len(accepted), count - filled); xyz[filled:filled + take] = accepted[:take]; filled += take
    angle = np.radians(45.0); co, si = np.cos(angle), np.sin(angle)
    x = xyz[:, 0] * co - xyz[:, 2] * si; z = xyz[:, 0] * si + xyz[:, 2] * co
    positions = (np.column_stack((x, xyz[:, 1], z)) / 1000.0).astype(np.float32)
    spec = rng.choice(np.array([4, 5, 6]), count, p=(.25, .55, .20))
    radius = np.hypot(x, z)
    temperatures = SPECTRAL_TEMPERATURE[spec] * _temperature_scale(p)
    metadata = np.column_stack((np.full(count, STAR), _temperature_metadata(temperatures),
                                _angular_velocity(radius, p) * .55,
                                np.clip(SPECTRAL_SIZE[spec], .65, 1.8))).astype(np.float32)
    brightness = (SPECTRAL_BRIGHTNESS[spec] * rng.lognormal(-.18, .18, count)).astype(np.float32)
    return positions, brightness, metadata, _circular_orbits(positions)


def _gas(rng: np.random.Generator, count: int, p: GalaxyParameters
         ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    radius = _sample_exponential(rng, count, p, 1.3)
    theta = _spiral_theta(rng, radius, p, .68, .78)
    x, z, orbits = _orbit(radius, theta, p)
    y = rng.normal(0, 40.0 * p.disk_sigma / 300.0, count)
    positions = (np.column_stack((x, y, z)) / 1000.0).astype(np.float32)
    ionization = np.clip(rng.normal(.48 + .20 * np.exp(-radius / p.radius) +
                                     .22 * _medium_temperature_bias(p), .15, count), 0, 1)
    brightness = rng.lognormal(-1.00, .28, count) * (.55 + .45 * p.arm_strength)
    size = np.clip(rng.lognormal(.85, .24, count), 1.5, 7.0)
    metadata = np.column_stack((np.full(count, GAS), ionization,
                                _angular_velocity(radius, p), size)).astype(np.float32)
    return positions, brightness.astype(np.float32), metadata, orbits, radius


def _dust(rng: np.random.Generator, count: int, p: GalaxyParameters,
          filaments: bool) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    radius = _sample_exponential(rng, count, p, .85, minimum=p.radius * .14)
    theta = _spiral_theta(rng, radius, p, .80 if filaments else .55,
                          .36 if filaments else .72,
                          offset=-.09 if filaments else -.04)
    x, z, orbits = _orbit(radius, theta, p)
    y = rng.laplace(0, 20.0 * p.disk_sigma / 300.0, count)
    positions = (np.column_stack((x, y, z)) / 1000.0).astype(np.float32)
    opacity = np.clip(rng.lognormal(-.05 if filaments else -.35, .30, count), .18, 1.8)
    illumination = np.clip(.25 + .55 * np.exp(-radius / max(p.radius * .55, 1)) +
                           .16 * _medium_temperature_bias(p), 0, 1)
    size = (p.dust_render_size / 70.0) * rng.lognormal(.95 if filaments else .72, .22, count)
    metadata = np.column_stack((np.full(count, DUST), illumination,
                                _angular_velocity(radius, p), np.clip(size, 1.8, 8.0))).astype(np.float32)
    return positions, opacity.astype(np.float32), metadata, orbits


def _hii(rng: np.random.Generator, regions: int, particles: int, p: GalaxyParameters
         ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    if regions <= 0:
        return (np.empty((0, 3), np.float32), np.empty(0, np.float32),
                np.empty((0, 4), np.float32), np.empty((0, 4), np.float32))
    # Star formation is clustered into giant molecular complexes.  Sampling
    # every region independently along the spiral equation creates a dotted
    # neon tube; clustered parents instead produce the patchy HII knots seen
    # in PHANGS/JWST discs.
    regions_per_complex = 4
    complex_count = max(1, int(np.ceil(regions / regions_per_complex)))
    parent_radius = _sample_exponential(rng, complex_count, p, 1.0, minimum=p.radius * .14)
    parent_theta = _spiral_theta(rng, parent_radius, p, 1.0, .18, offset=.035)
    region_radius = np.repeat(parent_radius, regions_per_complex)[:regions]
    region_theta = np.repeat(parent_theta, regions_per_complex)[:regions]
    # Cluster members receive nearby *orbital elements*, rather than a screen-
    # space offset from one parent orbit.  This keeps their initial clustering
    # while ensuring each HII complex follows the same equation as its stars.
    region_radius = np.maximum(100.0, region_radius + rng.normal(0, p.radius * .009, regions))
    region_theta += rng.normal(0, p.radius * .009 / np.maximum(region_radius, 300.0), regions)
    center_x, center_z, region_orbits = _orbit(region_radius, region_theta, p)
    center_y = rng.normal(0, 12.0 * .32 * p.disk_sigma / 300.0, regions) / 1000.0
    centers = np.column_stack((center_x / 1000.0, center_y, center_z / 1000.0))
    radius = region_radius
    repeated = np.repeat(centers, particles, axis=0)
    physical_size = rng.lognormal(np.log(.045), .30, regions)  # kpc
    scatter = np.repeat(physical_size, particles)
    # A compact ionized core embedded in a larger, lower-density Strömgren
    # volume.  The radial kernel is evaluated again in the fragment shader;
    # this 3-D sampling keeps the cloud from reading as a flat billboard.
    directions = rng.normal(0, 1, (len(repeated), 3)).astype(np.float32)
    directions /= np.maximum(np.linalg.norm(directions, axis=1, keepdims=True), 1e-6)
    radial = np.power(rng.random(len(repeated)), .48).astype(np.float32)
    offsets = directions * (scatter * radial)[:, None]
    offsets[:, 1] *= .45
    positions = (repeated + offsets).astype(np.float32)
    local = np.linalg.norm(offsets, axis=1) / np.maximum(scatter, 1e-6)
    brightness = (.20 + np.repeat(np.clip(physical_size * 12, .16, .82), particles))
    brightness *= np.exp(-.72 * local * local)
    ionization = np.clip(rng.normal(.66 - .24 * np.clip(local, 0, 1.5) +
                                     .24 * _medium_temperature_bias(p), .12), 0, 1)
    speed = np.repeat(_angular_velocity(radius, p), particles)
    size = np.clip(1.05 + np.repeat(physical_size * 14, particles) - .12 * local, .90, 2.25)
    metadata = np.column_stack((np.full(len(repeated), HII), ionization, speed, size)).astype(np.float32)
    orbits = np.repeat(region_orbits, particles, axis=0).astype(np.float32)
    return positions, np.maximum(brightness, .08).astype(np.float32), metadata, orbits


def generate_galaxy(parameters: GalaxyParameters = GalaxyParameters()) -> GalaxyScene:
    p = parameters.normalized(); rng = np.random.default_rng(p.seed)
    quality = p.sample_multiplier
    # Keep the UI-selected stellar count exact.  The population split follows
    # the production Blender model while still allowing tiny deterministic
    # test scenes.
    total_stars = p.stars
    # A compact luminosity profile is produced by blending, not by packing a
    # quarter of the point budget into the centre.  These fractions retain a
    # physical bulge/bar without creating an opaque white plate.
    bulge_count = int(round(total_stars * .10))
    bar_count = int(round(total_stars * .04))
    disk_count = total_stars - bulge_count - bar_count
    young_count = int(round(disk_count * p.young_fraction))
    mid_count = int(round(disk_count * p.intermediate_fraction))
    old_count = disk_count - young_count - mid_count

    components: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
    if p.show_stars:
        components.extend((
            _stellar_population(rng, young_count, p, (0, 1, 2), (.03, .30, .67), 80, .78),
            _stellar_population(rng, mid_count, p, (3, 4), (.45, .55), 210, .30),
            _stellar_population(rng, old_count, p, (5, 6), (.55, .45), 430, .05),
            _bulge(rng, bulge_count, p),
            _bar(rng, bar_count, p),
        ))

    gas_count = int(round(p.gas * quality))
    gas = _gas(rng, gas_count, p) if gas_count else (
        np.empty((0, 3), np.float32), np.empty(0, np.float32),
        np.empty((0, 4), np.float32), np.empty((0, 4), np.float32), np.empty(0, np.float32))
    if p.show_gas:
        components.append(gas[:4])
    dust_count = int(round(p.dust * quality))
    if p.show_dust:
        components.append(_dust(rng, dust_count // 2, p, False))
    if p.show_filaments:
        components.append(_dust(rng, dust_count - dust_count // 2, p, True))
    if p.show_hii:
        components.append(_hii(rng, p.hii_regions, p.hii_particles, p))

    if not components:
        components.append((np.empty((0, 3), np.float32), np.empty(0, np.float32),
                           np.empty((0, 4), np.float32), np.empty((0, 4), np.float32)))
    positions = np.ascontiguousarray(np.concatenate([item[0] for item in components]))
    brightness = np.ascontiguousarray(np.concatenate([item[1] for item in components]))
    metadata = np.ascontiguousarray(np.concatenate([item[2] for item in components]))
    orbits = np.ascontiguousarray(np.concatenate([item[3] for item in components]))
    return GalaxyScene(positions, brightness, metadata, orbits, p)
