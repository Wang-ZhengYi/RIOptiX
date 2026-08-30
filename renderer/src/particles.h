#pragma once
#include <cstdint>
#include <string>
#include <vector>
#include "camera.h"
#include "color.h"

struct ParticleSet {
    std::vector<Vec3>  pos;
    std::vector<RGBf>  color;
    std::vector<float> alpha;
    int tileX = 1, tileY = 1, tileZ = 1;
    float boxSize = 250.f;
    size_t baseCount() const { return pos.size(); }
    uint64_t virtualCount() const {
        return (uint64_t)pos.size() * (uint64_t)tileX * (uint64_t)tileY * (uint64_t)tileZ;
    }
    size_t baseGpuBytes() const {
        return pos.size() * (sizeof(Vec3) + sizeof(RGBf) + sizeof(float));
    }
};

// Load density bin: int32(N) header + N×4 float32 [x,y,z,rho]. A path-cache
// sidecar may provide the original source mean so GUI delta thresholds remain
// physically meaningful after non-uniform LOD sampling.
bool loadDensityBin(const std::string& path, std::vector<Vec3>& pos, std::vector<float>& rho,
                    float* densityMeanOverride = nullptr);

// Build the base particle set: per-particle color/alpha from log-density and a
// deterministic sample. Periodic copies are NOT materialized in memory; the
// CUDA kernel instantiates tile offsets virtually for each frame.
ParticleSet buildParticles(const std::vector<Vec3>& pos, const std::vector<float>& rho,
                           const std::vector<ColorAnchor>& cmap,
                           float sample, int tx, int ty, int tz, float deltaCutoff = -0.2f,
                           float densityMeanOverride = 0.f,
                           float colorLow = 2.f, float colorHigh = 98.f,
                           float alphaX1 = .3f, float alphaY0 = .07f, float alphaY1 = .38f,
                           float alphaX2 = .7f, float alphaY2 = .52f, float alphaY3 = .56f,
                           bool webParity = false);
