#include "particles.h"

#include <algorithm>
#include <cstdint>
#include <cmath>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <limits>
#include <random>
#include <string>
#include <vector>

bool loadDensityBin(const std::string& path, std::vector<Vec3>& pos, std::vector<float>& rho,
                    float* densityMeanOverride) {
    if (densityMeanOverride) *densityMeanOverride = 0.f;
    std::ifstream f(path, std::ios::binary);
    if (!f) return false;
    int32_t N = 0;
    f.read((char*)&N, sizeof(N));
    if (N <= 0) return false;

    f.seekg(0, std::ios::end);
    const std::streamoff fileBytes = f.tellg();
    const std::streamoff expectedBytes = (std::streamoff)sizeof(int32_t) +
        (std::streamoff)N * 4 * (std::streamoff)sizeof(float);
    if (fileBytes != expectedBytes) return false;
    f.seekg(sizeof(int32_t), std::ios::beg);

    pos.resize((size_t)N);
    rho.resize((size_t)N);
    // Stream in bounded chunks instead of allocating a second N*4 float copy.
    constexpr size_t RECORDS_PER_CHUNK = 262144;
    std::vector<float> buffer(RECORDS_PER_CHUNK * 4);
    size_t offset = 0;
    while (offset < (size_t)N) {
        const size_t records = std::min(RECORDS_PER_CHUNK, (size_t)N - offset);
        f.read((char*)buffer.data(), (std::streamsize)(records * 4 * sizeof(float)));
        if (!f) return false;
        for (size_t i = 0; i < records; ++i) {
            pos[offset + i] = Vec3(buffer[i*4], buffer[i*4+1], buffer[i*4+2]);
            rho[offset + i] = buffer[i*4+3];
        }
        offset += records;
    }

    // Path-aware caches carry either raw density or reconstructed contrast.
    // Their non-uniform LOD sample would bias a newly computed mean, so read the
    // correct reference mean from the adjacent metadata file when available.
    if (densityMeanOverride) {
        std::filesystem::path metadata(path);
        metadata.replace_extension(".json");
        std::ifstream sidecar(metadata, std::ios::binary);
        if (sidecar) {
            const std::string text((std::istreambuf_iterator<char>(sidecar)),
                                   std::istreambuf_iterator<char>());
            const size_t key = text.find("\"mean_density\"");
            const size_t colon = key == std::string::npos ? key : text.find(':', key);
            if (colon != std::string::npos) {
                char* end = nullptr;
                const float value = std::strtof(text.c_str() + colon + 1, &end);
                if (end != text.c_str() + colon + 1 && std::isfinite(value) && value > 0.f)
                    *densityMeanOverride = value;
            }
        }
    }
    return true;
}

ParticleSet buildParticles(const std::vector<Vec3>& pos, const std::vector<float>& rho,
                           const std::vector<ColorAnchor>& cmap,
                           float sample, int tx, int ty, int tz, float deltaCutoff,
                           float densityMeanOverride,
                           float colorLow, float colorHigh,
                           float alphaX1, float alphaY0, float alphaY1,
                           float alphaX2, float alphaY2, float alphaY3,
                           bool webParity) {
    const size_t N = pos.size();

    // Cosmological density contrast: delta = rho / mean(rho) - 1.
    // Underdense particles below delta=-0.2 stay in the dataset but are fully
    // transparent, so the same sampled particle indices remain reproducible.
    float meanRho = densityMeanOverride;
    if (!(std::isfinite(meanRho) && meanRho > 0.f)) {
        double rhoSum = 0.0;
        size_t rhoCount = 0;
        for (float value : rho) {
            if (std::isfinite(value) && value > 0.f) {
                rhoSum += value;
                ++rhoCount;
            }
        }
        meanRho = rhoCount ? (float)(rhoSum / (double)rhoCount) : 1.f;
    }
    // The ZIP webpage has no density-cutoff control: every sampled particle
    // contributes.  Keep the desktop cutoff for enhanced rendering, but do
    // not silently remove low-density filaments in web-parity mode.
    const float transparentBelow = webParity
        ? -std::numeric_limits<float>::infinity()
        : (1.f + deltaCutoff) * meanRho;

    // Log-density percentile normalization (matches the web page).  Keep only
    // the bounded percentile sample: a full N-entry logRho array would add
    // four bytes per source particle to the peak preparation memory without
    // changing any rendered value.
    float lmin = 0, lmax = 0;
    {
        size_t step = std::max<size_t>(1, N / 200000);
        std::vector<float> sub;
        sub.reserve(N / step + 1);
        for (size_t i = 0; i < N; i += step)
            sub.push_back(std::log(std::max(rho[i], 1e-12f)));
        std::sort(sub.begin(), sub.end());
        if (webParity) { colorLow = 2.f; colorHigh = 98.f; }
        colorLow = std::max(0.f, std::min(99.98f, colorLow));
        colorHigh = std::max(colorLow + .01f, std::min(100.f, colorHigh));
        const size_t last = sub.size() - 1;
        lmin = sub[(size_t)std::floor(last * colorLow / 100.f)];
        lmax = sub[(size_t)std::ceil(last * colorHigh / 100.f)];
        if (lmax - lmin < 1e-9f) { lmax = lmin + 1.f; }
    }
    const float inv = 1.f / (lmax - lmin);
    alphaX1 = std::max(.01f, std::min(.94f, alphaX1));
    alphaX2 = std::max(alphaX1 + .01f, std::min(.99f, alphaX2));
    alphaY0 = std::max(0.f, std::min(1.f, alphaY0));
    alphaY1 = std::max(0.f, std::min(1.f, alphaY1));
    alphaY2 = std::max(0.f, std::min(1.f, alphaY2));
    alphaY3 = std::max(0.f, std::min(1.f, alphaY3));
    auto alphaCurve = [&](float t) {
        float x0, x1, y0, y1;
        if (t <= alphaX1) { x0 = 0.f; x1 = alphaX1; y0 = alphaY0; y1 = alphaY1; }
        else if (t <= alphaX2) { x0 = alphaX1; x1 = alphaX2; y0 = alphaY1; y1 = alphaY2; }
        else { x0 = alphaX2; x1 = 1.f; y0 = alphaY2; y1 = alphaY3; }
        float u = std::max(0.f, std::min(1.f, (t - x0) / std::max(1e-6f, x1 - x0)));
        u = u * u * (3.f - 2.f * u);
        return y0 + (y1 - y0) * u;
    };

    // Build only one base copy. Sampling is deterministic and one-pass, so it
    // does not need the previous N-entry shuffled-index allocation.
    const float sampleRate = std::max(0.05f, std::min(1.f, sample));
    tx = std::max(1, std::min(6, tx));
    ty = std::max(1, std::min(6, ty));
    tz = std::max(1, std::min(6, tz));
    ParticleSet out;
    out.tileX = tx; out.tileY = ty; out.tileZ = tz;
    const size_t expected = std::max<size_t>(2, (size_t)std::ceil(N * sampleRate));
    out.pos.reserve(expected);
    out.color.reserve(expected);
    out.alpha.reserve(expected);
    std::mt19937 rng(20260826u);
    std::uniform_real_distribution<float> unit(0.f, 1.f);
    for (size_t i = 0; i < N; ++i) {
        if (sampleRate < 1.f && unit(rng) >= sampleRate) continue;
        const float logDensity = std::log(std::max(rho[i], 1e-12f));
        const float t = std::max(0.f, std::min(1.f, (logDensity - lmin) * inv));
        // The reference webpage feeds normalized log density directly to its
        // colormap.  Enhanced desktop rendering keeps the sqrt lift that makes
        // low-density filaments easier to grade.
        const float filamentT = webParity ? t : std::sqrt(t);
        out.pos.push_back(pos[i]);
        out.color.push_back(computeColor(filamentT, cmap));
        const float webAlpha = .04f + t * (.90f - .04f);
        const float particleAlpha = webParity ? std::max(webAlpha, alphaCurve(t)) : alphaCurve(t);
        out.alpha.push_back(rho[i] < transparentBelow ? 0.f : particleAlpha);
    }
    if (out.baseCount() < 2 && N >= 2) {
        out.pos.clear(); out.color.clear(); out.alpha.clear();
        for (size_t i = 0; i < 2; ++i) {
            const float logDensity = std::log(std::max(rho[i], 1e-12f));
            const float t = std::max(0.f, std::min(1.f, (logDensity - lmin) * inv));
            const float filamentT = webParity ? t : std::sqrt(t);
            out.pos.push_back(pos[i]);
            out.color.push_back(computeColor(filamentT, cmap));
            const float webAlpha = .04f + t * (.90f - .04f);
            const float particleAlpha = webParity ? std::max(webAlpha, alphaCurve(t)) : alphaCurve(t);
            out.alpha.push_back(rho[i] < transparentBelow ? 0.f : particleAlpha);
        }
    }
    return out;
}
