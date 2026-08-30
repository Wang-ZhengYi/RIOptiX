#pragma once
#include <cstdint>
#include <string>
#include <vector>
#include "camera.h"
#include "particles.h"

// CUDA soft-splat renderer with a bounded-memory, chunked frame pipeline.
//
// GPU resources are allocated once in init() and reused every frame, so memory
// does NOT grow with the number of frames rendered. endChunk() explicitly
// synchronizes, frees any per-chunk temporaries and logs free VRAM so the
// bounded-memory property is visible in the log.
class Renderer {
public:
    bool init(int device, int width, int height, const ParticleSet& ps);
    void shutdown();

    void beginChunk();                       // mark the start of a chunk of frames
    void endChunk();                         // sync + free temporaries + log free VRAM

    // Render one frame into outBGRA (W*H*4 bytes, BGRA order). Returns false on CUDA error.
    bool renderFrame(const CameraState& cam, const RenderParams& rp, uint8_t* outBGRA);

    size_t gpuFreeBytes() const;
    const std::string& lastError() const { return err_; }

private:
    int W_ = 0, H_ = 0;
    size_t baseN_ = 0;
    uint64_t virtualN_ = 0;
    int tileX_ = 1, tileY_ = 1, tileZ_ = 1;
    float boxSize_ = 250.f;
    float* dPos_   = nullptr;   // device: baseN*3 float (one box only)
    float* dCol_   = nullptr;   // device: baseN*3 float
    float* dAlpha_ = nullptr;   // device: baseN float
    float* dFb_    = nullptr;   // device: W*H float4
    unsigned char* dOut_ = nullptr;  // device: W*H*4 BGRA
    std::vector<uint8_t> hostOut_;
    std::string err_;
    bool ok_ = false;
};
