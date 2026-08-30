// dm3dscatter_win — offline particle-video renderer (Windows + CUDA)
//
// Reads a particle density bin + a camera keyframe CSV, renders every frame on
// the GPU (CUDA soft splatting) and streams the result to ffmpeg → H.264 MP4.
// Memory stays bounded: GPU buffers are allocated once and reused; frames are
// streamed to ffmpeg one at a time; chunk boundaries explicitly sync + free + log.

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "camera.h"
#include "color.h"
#include "csv_keyframes.h"
#include "particles.h"
#include "renderer.h"
#include "video_writer.h"
#ifdef DM_HAS_OPTIX
#include "optix_renderer.h"
#endif

namespace {

struct Args {
    std::string data, keyframes, output, ffmpeg = "ffmpeg";
    std::string preview;
    std::string preset = "slow";
    std::string backend = "cuda";
    int W = 1920, H = 1080, fps = 60, chunkFrames = 200, device = 0;
    int previewEvery = 30;
    long maxFrames = 0;
    long startFrame = -1;
    int crf = 10;
    bool dryRun = false;
};

void usage(const char* prog) {
    std::printf(
        "dm3dscatter_win — CUDA offline particle-video renderer\n"
        "Usage: %s --data <density.bin> --script <cam.csv> --output <out.mp4>\n"
        "  --script path          camera/render CSV (alias: --keyframes)\n"
        "  [--res WxH]            render resolution        (default 1920x1080)\n"
        "  [--fps N]              video frame rate         (default 60; overridden by 'fps,' line in the csv)\n"
        "  [--ffmpeg path]        ffmpeg executable        (default 'ffmpeg')\n"
        "  [--crf N]              H.264 quality 0..51       (default 10; 0=lossless)\n"
        "  [--preset NAME]        x264 preset               (default slow)\n"
        "  [--chunk-frames N]     frames per memory-clear chunk (default 200)\n"
        "  [--cuda-device N]      CUDA device index        (default 0)\n"
        "  [--backend NAME]       cuda or optix             (default cuda)\n"
        "  [--preview PATH]       periodically write a scaled PPM preview\n"
        "  [--preview-every N]    preview interval in frames (default 30)\n"
        "  [--max-frames N]       stop after N frames; 0 renders the full script\n"
        "  [--start-frame N]      begin at an absolute CSV frame (default: first frame)\n"
        "  [--dry-run]            validate inputs and print memory plan; do not render\n"
        "\n"
        "Keyframe CSV columns (English, header line): frame(required, ascending), x/y/z,\n"
        "tx/ty/tz, theta/phi/roll, fov/focal, iso, iso_max, sample, delta_cutoff, ptsize, structsize, dark, floor,\n"
        "opacity, viewrange, mode, tilex/tiley/tilez, box/halo, color, halox/haloy/haloz,\n"
        "glowsharp/farglow, colorlow/colorhigh, alphax1/alphay0/alphay1/alphax2/alphay2/alphay3,\n"
        "bloomstrength/bloomradius/bloomthreshold, highlightcompression, sharpen/sharpenradius,\n"
        "boxwire/halomarker, dur/r0/rmid/rgod/turns/th0. Optional first line 'fps,30'.\n",
        prog);
}

bool parseArgs(int argc, char** argv, Args& a) {
    auto need = [&](int& i, const char* flag) -> std::string {
        if (i + 1 >= argc) { std::fprintf(stderr, "missing value for %s\n", flag); exit(2); }
        return argv[++i];
    };
    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        if (arg == "--data") a.data = need(i, "--data");
        else if (arg == "--keyframes" || arg == "--script") a.keyframes = need(i, arg.c_str());
        else if (arg == "--output") a.output = need(i, "--output");
        else if (arg == "--ffmpeg") a.ffmpeg = need(i, "--ffmpeg");
        else if (arg == "--crf") a.crf = std::atoi(need(i, "--crf").c_str());
        else if (arg == "--preset") a.preset = need(i, "--preset");
        else if (arg == "--cuda-device") a.device = std::atoi(need(i, "--cuda-device").c_str());
        else if (arg == "--backend") a.backend = need(i, "--backend");
        else if (arg == "--preview") a.preview = need(i, "--preview");
        else if (arg == "--preview-every") a.previewEvery = std::atoi(need(i, "--preview-every").c_str());
        else if (arg == "--max-frames") a.maxFrames = std::atol(need(i, "--max-frames").c_str());
        else if (arg == "--start-frame") a.startFrame = std::atol(need(i, "--start-frame").c_str());
        else if (arg == "--chunk-frames") a.chunkFrames = std::atoi(need(i, "--chunk-frames").c_str());
        else if (arg == "--dry-run") a.dryRun = true;
        else if (arg == "--res") {
            std::string v = need(i, "--res");
            std::sscanf(v.c_str(), "%dx%d", &a.W, &a.H);
        } else if (arg == "--fps") a.fps = std::atoi(need(i, "--fps").c_str());
        else if (arg == "-h" || arg == "--help") { usage(argv[0]); exit(0); }
        else { std::fprintf(stderr, "unknown argument: %s\n", arg.c_str()); return false; }
    }
    if (a.data.empty() || a.keyframes.empty() || (!a.dryRun && a.output.empty())) return false;
    const std::vector<std::string> validPresets = {
        "ultrafast", "superfast", "veryfast", "faster", "fast",
        "medium", "slow", "slower", "veryslow"
    };
    bool presetOk = false;
    for (const auto& preset : validPresets) presetOk = presetOk || a.preset == preset;
    if (a.W <= 0 || a.H <= 0 || a.fps <= 0 || a.chunkFrames <= 0 || a.previewEvery <= 0 || a.maxFrames < 0 || a.startFrame < -1 ||
        a.crf < 0 || a.crf > 51 || !presetOk ||
        (a.backend != "cuda" && a.backend != "optix")) return false;
#ifndef DM_HAS_OPTIX
    if (a.backend == "optix") {
        std::fprintf(stderr, "OptiX backend was not built; configure with -DOPTIX_ROOT=<OptiX SDK>.\n");
        return false;
    }
#endif
    return true;
}

std::string readFile(const std::string& path) {
    FILE* f = std::fopen(path.c_str(), "rb");
    if (!f) return "";
    std::fseek(f, 0, SEEK_END);
    long sz = std::ftell(f);
    std::fseek(f, 0, SEEK_SET);
    std::string s((size_t)sz > 0 ? (size_t)sz : 0, '\0');
    if (sz > 0) std::fread(&s[0], 1, (size_t)sz, f);
    std::fclose(f);
    return s;
}

bool writePreviewPpm(const std::string& path, const uint8_t* bgra, int width, int height) {
    if (path.empty() || !bgra || width <= 0 || height <= 0) return false;
    const int outW = std::min(width, 960);
    const int outH = std::max(1, (int)std::llround((double)height * outW / width));
    const std::string temporary = path + ".tmp";
    FILE* file = std::fopen(temporary.c_str(), "wb");
    if (!file) return false;
    std::fprintf(file, "P6\n%d %d\n255\n", outW, outH);
    std::vector<uint8_t> row((size_t)outW * 3u);
    for (int y = 0; y < outH; ++y) {
        const int sourceY = std::min(height - 1, (int)((int64_t)y * height / outH));
        for (int x = 0; x < outW; ++x) {
            const int sourceX = std::min(width - 1, (int)((int64_t)x * width / outW));
            const uint8_t* pixel = bgra + ((size_t)sourceY * width + sourceX) * 4u;
            row[(size_t)x * 3u + 0u] = pixel[2];
            row[(size_t)x * 3u + 1u] = pixel[1];
            row[(size_t)x * 3u + 2u] = pixel[0];
        }
        std::fwrite(row.data(), 1, row.size(), file);
    }
    const bool writeOk = std::fclose(file) == 0;
    if (!writeOk) return false;
    std::remove(path.c_str());
    return std::rename(temporary.c_str(), path.c_str()) == 0;
}

} // namespace

int main(int argc, char** argv) {
    Args a;
    if (!parseArgs(argc, argv, a)) { usage(argv[0]); return 2; }

    // 1. keyframes
    std::string csvText = readFile(a.keyframes);
    if (csvText.empty()) { std::fprintf(stderr, "cannot read keyframes file: %s\n", a.keyframes.c_str()); return 1; }
    Keyframes kf;
    try { kf = parseKeyframeCsv(csvText); }
    catch (const std::exception& e) { std::fprintf(stderr, "keyframe parse error: %s\n", e.what()); return 1; }
    InitialPanel ip = initialPanelFromKeyframes(kf);
    int fps = kf.fpsFromFile ? kf.fps : a.fps;
    std::printf("keyframes: %zu frames [%.0f..%.0f], fps=%d, columns=%zu\n",
                kf.frames.size(), kf.frames.front(), kf.frames.back(), fps, kf.colSet.size());
    if (!kf.colSet.count("x") && !kf.colSet.count("y") && !kf.colSet.count("z") &&
        !kf.colSet.count("theta") && !kf.colSet.count("phi"))
        std::printf("warning: csv has no camera-position/orientation columns; using defaults\n");

    // 2. particles
    std::vector<Vec3> ppos; std::vector<float> rho;
    float densityMeanOverride = 0.f;
    if (!loadDensityBin(a.data, ppos, rho, &densityMeanOverride)) { std::fprintf(stderr, "cannot read density bin: %s\n", a.data.c_str()); return 1; }
    std::printf("density bin: %zu particles\n", ppos.size());
    std::vector<ColorAnchor> cmap = ip.hasColor ? ip.colormap : defaultColormap();
    float effectiveSample = ip.hasSample ? ip.sample : 1.f;
    if (ip.webParity) {
        // Match applyInitialPanelFromKf() in the ZIP webpage.  The page offers
        // four nested sample levels and accepts custom palettes only when they
        // contain 2..8 colors; color positions are evenly spaced there.
        constexpr float webSamples[] = {1.f, .5f, .25f, .125f};
        float nearest = webSamples[0];
        for (float candidate : webSamples)
            if (std::fabs(candidate - effectiveSample) < std::fabs(nearest - effectiveSample))
                nearest = candidate;
        effectiveSample = nearest;
        if (ip.hasColor && cmap.size() >= 2 && cmap.size() <= 8) {
            for (size_t i = 0; i < cmap.size(); ++i)
                cmap[i].t = (float)i / (float)(cmap.size() - 1);
        } else {
            cmap = defaultColormap();
        }
    }
    ParticleSet ps = buildParticles(
        ppos, rho, cmap, effectiveSample, ip.tx, ip.ty, ip.tz,
        ip.deltaCutoff, densityMeanOverride, ip.colorLow, ip.colorHigh,
        ip.alphaX1, ip.alphaY0, ip.alphaY1, ip.alphaX2, ip.alphaY2, ip.alphaY3,
        ip.webParity);
    std::vector<Vec3>().swap(ppos);
    std::vector<float>().swap(rho);
    const size_t framebufferBytes = (sizeof(float) * 4u + 4u) * (size_t)a.W * a.H;
    const uint64_t legacyParticleBytes = ps.virtualCount() *
        (uint64_t)(sizeof(Vec3) + sizeof(RGBf) + sizeof(float));
    const uint64_t optimizedParticleBytes = (uint64_t)ps.baseGpuBytes();
    std::printf("render set: base=%zu, virtual=%llu (sample=%.3f tile=%dx%dx%d)\n",
                ps.baseCount(), (unsigned long long)ps.virtualCount(),
                effectiveSample, ps.tileX, ps.tileY, ps.tileZ);
    std::printf("memory plan: particle VRAM %.1f MiB instead of %.1f MiB "
                "(virtual tiling saves %.1f%%); frame buffers %.1f MiB\n",
                (double)optimizedParticleBytes / 1048576.0,
                (double)legacyParticleBytes / 1048576.0,
                legacyParticleBytes > 0 ? 100.0 * (1.0 -
                    (double)optimizedParticleBytes / (double)legacyParticleBytes) : 0.0,
                (double)framebufferBytes / 1048576.0);
    if (a.dryRun) {
        std::printf("dry-run OK: script and particle data are valid; no CUDA allocation or video was created.\n");
        return 0;
    }

    // 3. renderer (allocates GPU buffers once; reused for every frame)
    Renderer cudaRenderer;
#ifdef DM_HAS_OPTIX
    OptixRenderer optixRenderer;
#endif
    auto initRenderer = [&]() {
#ifdef DM_HAS_OPTIX
        if (a.backend == "optix") return optixRenderer.init(a.device, a.W, a.H, ps);
#endif
        return cudaRenderer.init(a.device, a.W, a.H, ps);
    };
    auto rendererError = [&]() -> const std::string& {
#ifdef DM_HAS_OPTIX
        if (a.backend == "optix") return optixRenderer.lastError();
#endif
        return cudaRenderer.lastError();
    };
    auto beginChunk = [&]() {
#ifdef DM_HAS_OPTIX
        if (a.backend == "optix") { optixRenderer.beginChunk(); return; }
#endif
        cudaRenderer.beginChunk();
    };
    auto endChunk = [&]() {
#ifdef DM_HAS_OPTIX
        if (a.backend == "optix") { optixRenderer.endChunk(); return; }
#endif
        cudaRenderer.endChunk();
    };
    auto renderFrame = [&](const CameraState& cam, const RenderParams& rp, uint8_t* pixels) {
#ifdef DM_HAS_OPTIX
        if (a.backend == "optix") return optixRenderer.renderFrame(cam, rp, pixels);
#endif
        return cudaRenderer.renderFrame(cam, rp, pixels);
    };
    auto shutdownRenderer = [&]() {
#ifdef DM_HAS_OPTIX
        if (a.backend == "optix") { optixRenderer.shutdown(); return; }
#endif
        cudaRenderer.shutdown();
    };
    std::printf("render backend: %s\n", a.backend.c_str());
    if (!initRenderer()) {
        std::fprintf(stderr, "renderer init failed: %s\n", rendererError().c_str());
        return 1;
    }

    // 4. video
    VideoWriter vw;
    if (!vw.open(a.ffmpeg, a.W, a.H, fps, a.output, a.crf, a.preset)) {
        std::fprintf(stderr, "failed to launch ffmpeg ('%s'); check the path.\n", a.ffmpeg.c_str());
        shutdownRenderer();
        return 1;
    }

    // 5. frame loop (streamed, chunked memory management)
    double f0 = kf.frames.front(), f1 = kf.frames.back();
    long startFrame = (long)std::llround(f0);
    long endFrame = (long)std::llround(f1); // endpoint keyframe; not an extra output frame
    if (a.startFrame >= 0) startFrame = std::max(startFrame, std::min(endFrame - 1, a.startFrame));
    if (a.maxFrames > 0) endFrame = std::min(endFrame, startFrame + a.maxFrames);
    if (endFrame <= startFrame) {
        std::fprintf(stderr, "invalid frame interval [%.0f..%.0f]\n", f0, f1);
        shutdownRenderer();
        return 1;
    }
    long total = endFrame - startFrame;
    std::vector<uint8_t> frameBuf((size_t)a.W * a.H * 4);
    CameraState cam; RenderParams rp;
    auto t0 = std::chrono::steady_clock::now();
    beginChunk();
    long chunkCounter = 0;
    bool renderOk = true;
    for (long f = startFrame; f < endFrame; ++f) {
        applyKeyframe(kf, (double)f, cam, rp);
        if (!renderFrame(cam, rp, frameBuf.data())) {
            std::fprintf(stderr, "render failed at frame %ld: %s\n", f, rendererError().c_str());
            renderOk = false;
            break;
        }
        if (!vw.writeFrame(frameBuf.data())) {
            std::fprintf(stderr, "ffmpeg pipe write failed at frame %ld (disk full? ffmpeg error?)\n", f);
            renderOk = false;
            break;
        }
        const long completed = f - startFrame + 1;
        const bool previewDue = !a.preview.empty() &&
            (completed == 1 || completed == total || completed % a.previewEvery == 0);
        if (previewDue && !writePreviewPpm(a.preview, frameBuf.data(), a.W, a.H))
            std::fprintf(stderr, "warning: cannot update preview file: %s\n", a.preview.c_str());
        const double elapsed = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        const double currentFps = completed / std::max(1e-6, elapsed);
        const double eta = (total - completed) / std::max(1e-6, currentFps);
        std::printf("PROGRESS frame=%ld total=%ld percent=%.4f elapsed=%.3f fps=%.4f eta=%.3f\n",
                    completed, total, 100.0 * completed / std::max(1L, total), elapsed, currentFps, eta);
        std::fflush(stdout);
        if (++chunkCounter >= a.chunkFrames) {
            chunkCounter = 0;
            endChunk();
            beginChunk();
        }
    }
    endChunk();

    // 6. finish
    bool vok = vw.close();
    shutdownRenderer();
    auto t1 = std::chrono::steady_clock::now();
    double sec = std::chrono::duration<double>(t1 - t0).count();
    std::printf("\ndone: %ld frames in %.2f s (%.2f fps) -> %s\n", total, sec,
                total / std::max(1e-6, sec), a.output.c_str());
    if (!renderOk || !vok) {
        if (!vok) std::fprintf(stderr, "ffmpeg exited with an error; video may be incomplete.\n");
        return 1;
    }
    return 0;
}
