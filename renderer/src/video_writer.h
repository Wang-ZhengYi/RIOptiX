#pragma once
#include <cstdint>
#include <string>

// Streams BGRA frames to an ffmpeg subprocess via its stdin pipe
// (rawvideo → H.264 MP4). Memory stays bounded: one frame in flight at a time.
class VideoWriter {
public:
    VideoWriter() = default;
    ~VideoWriter();
    VideoWriter(const VideoWriter&) = delete;
    VideoWriter& operator=(const VideoWriter&) = delete;

    // Streams to a Windows-compatible H.264/yuv420p file. crf=0 is lossless;
    // the default supplied by main is a visually lossless high-quality encode.
    bool open(const std::string& ffmpeg, int W, int H, int fps, const std::string& outPath,
              int crf, const std::string& preset);
    bool writeFrame(const uint8_t* bgra);   // W*H*4 bytes; false on write error
    bool close();                            // close pipe, wait for ffmpeg; false if ffmpeg failed

private:
    bool opened_ = false;
    int W_ = 0, H_ = 0;
#ifdef _WIN32
    void* pipeWrite_ = nullptr;   // HANDLE
    void* proc_      = nullptr;   // HANDLE (process)
#else
    void* pipe_      = nullptr;   // FILE* from popen
#endif
};
