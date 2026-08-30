#include "video_writer.h"

#include <cstdio>
#include <string>
#include <vector>

#ifdef _WIN32
#  define WIN32_LEAN_AND_MEAN
#  include <windows.h>
#else
#  include <cstdlib>
#endif

VideoWriter::~VideoWriter() {
    if (opened_) close();
}

static std::string buildCmd(const std::string& ffmpeg, int W, int H, int fps,
                            const std::string& outPath, int crf, const std::string& preset) {
    // Quote the output path (may contain spaces).
    std::string cmd = "\"" + ffmpeg + "\" -y -f rawvideo -pix_fmt bgra -s " +
                      std::to_string(W) + "x" + std::to_string(H) +
                      " -r " + std::to_string(fps) +
                      " -i pipe:0 -an -c:v libx264 -preset " + preset +
                      " -crf " + std::to_string(crf) +
                      " -pix_fmt yuv420p -movflags +faststart \"" + outPath + "\"";
    return cmd;
}

bool VideoWriter::open(const std::string& ffmpeg, int W, int H, int fps,
                       const std::string& outPath, int crf, const std::string& preset) {
    if (opened_) close();
    W_ = W; H_ = H;
    std::string cmd = buildCmd(ffmpeg, W, H, fps, outPath, crf, preset);

#ifdef _WIN32
    SECURITY_ATTRIBUTES sa{ sizeof(SECURITY_ATTRIBUTES), nullptr, TRUE };
    HANDLE hRead = NULL, hWrite = NULL;
    if (!CreatePipe(&hRead, &hWrite, &sa, 0)) return false;
    SetHandleInformation(hWrite, HANDLE_FLAG_INHERIT, 0);

    std::string cmdline = cmd;   // CreateProcess may write in-place; provide writable buffer
    std::vector<char> buf(cmdline.begin(), cmdline.end());
    buf.push_back('\0');

    STARTUPINFOA si{ sizeof(STARTUPINFOA) };
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput  = hRead;
    si.hStdOutput = GetStdHandle(STD_OUTPUT_HANDLE);
    si.hStdError  = GetStdHandle(STD_ERROR_HANDLE);

    PROCESS_INFORMATION pi{};
    if (!CreateProcessA(NULL, buf.data(), NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, NULL, &si, &pi)) {
        CloseHandle(hRead); CloseHandle(hWrite);
        return false;
    }
    CloseHandle(hRead);            // parent does not read
    CloseHandle(pi.hThread);
    pipeWrite_ = hWrite;
    proc_      = pi.hProcess;
#else
    FILE* p = popen(cmd.c_str(), "w");
    if (!p) return false;
    pipe_ = p;
#endif
    opened_ = true;
    return true;
}

bool VideoWriter::writeFrame(const uint8_t* bgra) {
    if (!opened_) return false;
    size_t bytes = (size_t)W_ * (size_t)H_ * 4;
#ifdef _WIN32
    DWORD written = 0;
    if (!WriteFile((HANDLE)pipeWrite_, bgra, (DWORD)bytes, &written, NULL)) return false;
    return written == (DWORD)bytes;
#else
    size_t n = fwrite(bgra, 1, bytes, (FILE*)pipe_);
    return n == bytes;
#endif
}

bool VideoWriter::close() {
    if (!opened_) return true;
    bool ok = true;
#ifdef _WIN32
    CloseHandle((HANDLE)pipeWrite_);   // EOF for ffmpeg
    pipeWrite_ = nullptr;
    WaitForSingleObject((HANDLE)proc_, INFINITE);
    DWORD code = 0;
    GetExitCodeProcess((HANDLE)proc_, &code);
    CloseHandle((HANDLE)proc_);
    proc_ = nullptr;
    ok = (code == 0);
#else
    int code = pclose((FILE*)pipe_);
    pipe_ = nullptr;
    ok = (code == 0);
#endif
    opened_ = false;
    return ok;
}
