#pragma once
#include <cstdint>

// Per-frame render parameters passed to the kernel. Plain C++ types only.
struct SplatParams {
    float view[16];            // column-major view (includes roll)
    float proj[16];            // column-major perspective (horizontal fov)
    int   W, H;
    float uSizeRef;
    float darkScale;
    float brightFloor;
    float opacity;
    float exposure;
    float viewRange;
    float ptSize;
    float structSize;
    float glowSharpness;
    float farGlow;
    float bloomStrength;
    float bloomRadius;
    float bloomThreshold;
    float highlightCompression;
    float sharpen;
    float sharpenRadius;
    int   webParity; // match ZIP ShaderMaterial; suppress desktop-only grading
    int   mode;     // 0 = discrete, 1 = continuous structure
    int   tileX, tileY, tileZ;
    float boxSize;
    float nearP, farP;
    float bgR, bgG, bgB;
};

// Splat particles into dFb (float4, W*H), then finalize to BGRA8 in dOutBGRA (W*H*4 bytes).
// dPos/dCol/dAlpha contain only one base box. Periodic tile copies are virtual:
// the kernel applies their offsets without allocating per-copy particle arrays.
void launchSplatFrame(const SplatParams& p,
                      const float* dPos, const float* dCol, const float* dAlpha,
                      int baseN, uint64_t virtualN,
                      float* dFb, unsigned char* dOutBGRA);
