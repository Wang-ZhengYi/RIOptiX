# Rights and third-party notices

## RIOptiX source

Unless separately agreed in writing, this private repository does not grant a general open-source license. All rights are reserved. Contributors must confirm that they have the right to submit code, configuration, documentation, and visual assets.

## NVIDIA technology

NVIDIA, CUDA and OptiX are trademarks and technologies of NVIDIA Corporation. RIOptiX does not redistribute the OptiX SDK or NVIDIA display drivers. Developers install the SDK under its own license; end users supply a compatible NVIDIA driver.

## Simulation data

Particle datasets, including KUN Simulation-derived data, are not included in this repository or its installer. Their ownership, attribution, research and commercial-use terms are managed separately by the data provider and authorized user.

## FFmpeg and bundled runtimes

Release builds may bundle FFmpeg and Microsoft Visual C++ runtime components under their respective licenses. Build and release maintainers are responsible for retaining the applicable third-party notices when redistributing binaries.

## Galaxy density-wave reference

The procedural galaxy mode is an original three-dimensional RIOptiX implementation informed by the density-wave and radius-dependent elliptical-orbit construction demonstrated in **Galaxy-Renderer-Typescript**, copyright Ingo Berg (beltoforion), published with MIT package metadata:

- https://github.com/beltoforion/Galaxy-Renderer-Typescript
- https://beltoforion.de/en/spiral_galaxy_renderer/

RIOptiX adds its own vectorized radial sampler, explicit multi-arm density weighting, Gaussian component scale heights, GPU material metadata, HII volumes and GPU orbital animation. No third-party data or compiled code is bundled.

## Authorized galaxy production reference

The stellar-population, spectra, vertical-component and layered-compositing design in RIOptiX 1.8.0 was adapted from the project owner's private production source under `cosmic_blender_treck/galaxy`, with the owner's explicit authorization for this project:

- https://github.com/Wang-ZhengYi/cosmic_blender_treck/tree/main/galaxy

That source remains governed by its own repository terms. RIOptiX does not redistribute Blender binaries, astronomical datasets or rendered assets from that project.
