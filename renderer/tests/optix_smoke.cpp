#include <cstdint>
#include <cstdio>
#include <vector>
#include "optix_renderer.h"

int main() {
    ParticleSet particles;
    particles.pos.push_back(Vec3(0.f, 0.f, 0.f));
    particles.color.push_back(RGBf{1.f, 0.5f, 0.25f});
    particles.alpha.push_back(1.f);

    OptixRenderer renderer;
    if (!renderer.init(0, 64, 64, particles)) {
        std::fprintf(stderr, "OptiX init failed: %s\n", renderer.lastError().c_str());
        return 1;
    }
    CameraState camera;
    camera.pos = Vec3(0.f, 0.f, 10.f);
    camera.target = Vec3(0.f, 0.f, 0.f);
    camera.hasLookAt = true;
    camera.hFov = 60.f;
    RenderParams params;
    params.nearP = 0.01f;
    params.farP = 100.f;
    params.viewRange = 100.f;
    params.ptSize = 8.f;
    params.mode = 0;
    std::vector<uint8_t> pixels(64u * 64u * 4u);
    if (!renderer.renderFrame(camera, params, pixels.data())) {
        std::fprintf(stderr, "OptiX render failed: %s\n", renderer.lastError().c_str());
        renderer.shutdown();
        return 2;
    }
    uint64_t checksum = 0;
    for (uint8_t value : pixels) checksum += value;
    renderer.shutdown();
    std::printf("OptiX smoke OK: 64x64 checksum=%llu\n", (unsigned long long)checksum);
    return checksum ? 0 : 3;
}
