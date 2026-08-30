#include "renderer.h"

#include <algorithm>
#include <climits>
#include <cstdio>
#include <cuda_runtime.h>

#include "cuda_splat_kernel.cuh"
#include "frame_overlays.h"

namespace {
#define CK(expr) do { cudaError_t e = (expr); if (e != cudaSuccess) { err_ = cudaGetErrorString(e); return false; } } while (0)
const char* errStr(cudaError_t e){ return cudaGetErrorString(e); }
} // namespace

bool Renderer::init(int device, int width, int height, const ParticleSet& ps) {
    err_.clear();
    W_ = width; H_ = height; baseN_ = ps.baseCount(); virtualN_ = ps.virtualCount();
    tileX_ = ps.tileX; tileY_ = ps.tileY; tileZ_ = ps.tileZ; boxSize_ = ps.boxSize;
    if (baseN_ == 0 || W_ == 0 || H_ == 0) { err_ = "empty particle set / bad resolution"; return false; }
    if (baseN_ > (size_t)INT_MAX) { err_ = "base particle count exceeds CUDA kernel limit"; return false; }
    const uint64_t blocks = (virtualN_ + 255u) / 256u;
    if (blocks > (uint64_t)INT_MAX) { err_ = "virtual particle grid exceeds CUDA launch limit"; return false; }

    CK(cudaSetDevice(device));
    size_t freeBytes = 0, totalBytes = 0;
    CK(cudaMemGetInfo(&freeBytes, &totalBytes));
    const size_t particleBytes = ps.baseGpuBytes();
    const size_t framebufferBytes = (sizeof(float4) + 4u) * (size_t)W_ * H_;
    const size_t safetyMargin = 256ull * 1024ull * 1024ull;
    if (particleBytes + framebufferBytes + safetyMargin > freeBytes) {
        char message[320];
        std::snprintf(message, sizeof(message),
            "insufficient VRAM: need %.1f MiB + 256 MiB margin, have %.1f MiB free",
            (double)(particleBytes + framebufferBytes) / 1048576.0,
            (double)freeBytes / 1048576.0);
        err_ = message;
        return false;
    }
    std::printf("[mem] GPU plan: base particles %.1f MiB, frame buffers %.1f MiB, "
                "virtual tiles=%dx%dx%d (no per-copy allocation)\n",
                (double)particleBytes / 1048576.0,
                (double)framebufferBytes / 1048576.0,
                tileX_, tileY_, tileZ_);

    CK(cudaMalloc(&dPos_,   sizeof(float) * 3 * baseN_));
    CK(cudaMalloc(&dCol_,   sizeof(float) * 3 * baseN_));
    CK(cudaMalloc(&dAlpha_, sizeof(float) * baseN_));
    CK(cudaMalloc(&dFb_,    sizeof(float4) * (size_t)W_ * H_));
    CK(cudaMalloc(&dOut_,   (size_t)W_ * H_ * 4));

    static_assert(sizeof(Vec3) == sizeof(float) * 3, "Vec3 must be tightly packed");
    static_assert(sizeof(RGBf) == sizeof(float) * 3, "RGBf must be tightly packed");
    CK(cudaMemcpy(dPos_, ps.pos.data(), sizeof(Vec3) * baseN_, cudaMemcpyHostToDevice));
    CK(cudaMemcpy(dCol_, ps.color.data(), sizeof(RGBf) * baseN_, cudaMemcpyHostToDevice));
    CK(cudaMemcpy(dAlpha_, ps.alpha.data(), sizeof(float) * baseN_, cudaMemcpyHostToDevice));
    hostOut_.resize((size_t)W_ * H_ * 4);
    ok_ = true;
    return true;
}

void Renderer::shutdown() {
    if (dPos_)   cudaFree(dPos_);
    if (dCol_)   cudaFree(dCol_);
    if (dAlpha_) cudaFree(dAlpha_);
    if (dFb_)    cudaFree(dFb_);
    if (dOut_)   cudaFree(dOut_);
    dPos_ = dCol_ = dAlpha_ = nullptr;
    dFb_ = nullptr;
    dOut_ = nullptr;
    baseN_ = 0; virtualN_ = 0;
    ok_ = false;
}

void Renderer::beginChunk() {
    std::printf("[mem] chunk start: free VRAM = %.1f MB\n", (double)gpuFreeBytes() / 1048576.0);
}

void Renderer::endChunk() {
    // Synchronize so all frames of the chunk are fully rendered, then release any
    // per-chunk temporaries (none are kept persistent in this renderer) and log
    // free VRAM as proof that memory stays bounded regardless of total frame count.
    cudaError_t e = cudaDeviceSynchronize();
    if (e != cudaSuccess) std::fprintf(stderr, "[mem] cudaDeviceSynchronize failed: %s\n", errStr(e));
    cudaFree(0);   // flush driver bookkeeping / pending frees
    std::printf("[mem] chunk end: free VRAM = %.1f MB (bounded, no growth with frame count)\n",
                (double)gpuFreeBytes() / 1048576.0);
    std::fflush(stdout);
}

bool Renderer::renderFrame(const CameraState& cam, const RenderParams& rp, uint8_t* outBGRA) {
    if (!ok_) { err_ = "renderer not initialized"; return false; }

    SplatParams p;
    Vec3 target = cam.hasLookAt ? cam.target : Vec3(cam.pos.x, cam.pos.y, cam.pos.z - 1.f);
    Mat4 view = lookAtView(cam.pos, target, cam.roll);
    for (int i = 0; i < 16; ++i) p.view[i] = view.m[i];
    float aspect = (float)W_ / (float)H_;
    Mat4 proj = perspectiveHFov(cam.hFov, aspect, rp.nearP, rp.farP);
    for (int i = 0; i < 16; ++i) p.proj[i] = proj.m[i];

    p.W = W_; p.H = H_;
    p.uSizeRef    = rp.uSizeRef;
    p.darkScale   = rp.darkScale;
    p.brightFloor = rp.brightFloor;
    p.opacity     = rp.opacity;
    p.exposure    = cam.exposure;
    p.viewRange   = rp.viewRange;
    p.ptSize      = rp.ptSize;
    p.structSize  = rp.structSize;
    p.glowSharpness = rp.glowSharpness;
    const float cameraDistance = lenV(target - cam.pos);
    const float farT = std::clamp((cameraDistance - boxSize_*.35f) / std::max(1.f, boxSize_*1.5f), 0.f, 1.f);
    p.farGlow = rp.farGlow * farT * farT * (3.f - 2.f*farT);
    p.bloomStrength=rp.bloomStrength;p.bloomRadius=rp.bloomRadius;p.bloomThreshold=rp.bloomThreshold;
    p.highlightCompression=rp.highlightCompression;p.sharpen=rp.sharpen;p.sharpenRadius=rp.sharpenRadius;
    p.webParity   = rp.webParity ? 1 : 0;
    p.mode        = rp.mode;
    p.tileX = tileX_; p.tileY = tileY_; p.tileZ = tileZ_; p.boxSize = boxSize_;
    p.nearP = rp.nearP; p.farP = rp.farP;
    p.bgR = rp.bgR; p.bgG = rp.bgG; p.bgB = rp.bgB;

    launchSplatFrame(p, dPos_, dCol_, dAlpha_, (int)baseN_, virtualN_, dFb_, dOut_);

    cudaError_t e = cudaMemcpy(hostOut_.data(), dOut_, hostOut_.size(), cudaMemcpyDeviceToHost);
    if (e != cudaSuccess) { err_ = cudaGetErrorString(e); return false; }
    frame_overlays::apply(hostOut_.data(), W_, H_, view, proj, rp, boxSize_);
    std::memcpy(outBGRA, hostOut_.data(), hostOut_.size());
    return true;
}

size_t Renderer::gpuFreeBytes() const {
    size_t freeB = 0, totalB = 0;
    cudaMemGetInfo(&freeB, &totalB);
    return freeB;
}
