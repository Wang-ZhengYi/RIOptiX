#pragma once
#include <cstdint>
#include <string>
#include <vector>
#include "camera.h"
#include "particles.h"

class OptixRenderer {
public:
    bool init(int device, int width, int height, const ParticleSet& ps);
    void shutdown();
    void beginChunk();
    void endChunk();
    bool renderFrame(const CameraState& cam, const RenderParams& rp, uint8_t* outBGRA);
    size_t gpuFreeBytes() const;
    const std::string& lastError() const { return err_; }
private:
    struct Impl;
    Impl* impl_ = nullptr;
    int W_ = 0, H_ = 0;
    size_t baseN_ = 0;
    uint64_t virtualN_ = 0;
    int tileX_ = 1, tileY_ = 1, tileZ_ = 1;
    float boxSize_ = 250.f;
    float* dPos_ = nullptr;
    float* dCol_ = nullptr;
    float* dAlpha_ = nullptr;
    float* dFb_ = nullptr;
    unsigned char* dOut_ = nullptr;
    std::vector<uint8_t> hostOut_;
    std::string err_;
    bool ok_ = false;
};
