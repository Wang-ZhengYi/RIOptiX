#pragma once
#include <string>
#include <vector>

struct ColorAnchor {  // t in [0,1], rgb in [0,1]
    float t, r, g, b;
    ColorAnchor() : t(0), r(0), g(0), b(0) {}
    ColorAnchor(float t_, float r_, float g_, float b_) : t(t_), r(r_), g(g_), b(b_) {}
};
struct RGBf {
    float r, g, b;
    RGBf() : r(0), g(0), b(0) {}
    RGBf(float r_, float g_, float b_) : r(r_), g(g_), b(b_) {}
};

// Parse "#rrggbb" / "rrggbb" / "#rgb" → RGBf(0..1). Returns false on failure.
inline bool hexToRgb(const std::string& in, RGBf& out){
    std::string h = in;
    if (!h.empty() && h[0] == '#') h.erase(0, 1);
    auto nib = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        return -1;
    };
    if (h.size() == 3) {   // #rgb
        int r = nib(h[0]), g = nib(h[1]), b = nib(h[2]);
        if (r < 0 || g < 0 || b < 0) return false;
        out.r = r / 15.f; out.g = g / 15.f; out.b = b / 15.f;
        return true;
    }
    if (h.size() == 6) {   // #rrggbb
        int r = nib(h[0])*16 + nib(h[1]);
        int g = nib(h[2])*16 + nib(h[3]);
        int b = nib(h[4])*16 + nib(h[5]);
        if (r < 0 || g < 0 || b < 0) return false;
        out.r = r / 255.f; out.g = g / 255.f; out.b = b / 255.f;
        return true;
    }
    return false;
}

inline std::vector<ColorAnchor> defaultColormap(){
    return {
        {0.0f, 0.506f, 0.384f, 0.839f},   // purple #8162d6
        {0.5f, 1.000f, 0.271f, 0.525f},   // rose   #ff4586
        {1.0f, 0.980f, 0.573f, 0.004f},   // amber  #fa9201
    };
}

// Piecewise-linear interpolation across anchors (sorted by t), like the web page.
inline RGBf computeColor(float t, const std::vector<ColorAnchor>& cmap){
    if (cmap.empty()) return {1,1,1};
    if (t <= cmap.front().t) return {cmap.front().r, cmap.front().g, cmap.front().b};
    if (t >= cmap.back().t)  return {cmap.back().r, cmap.back().g, cmap.back().b};
    for (size_t i = 0; i + 1 < cmap.size(); ++i) {
        const ColorAnchor& a = cmap[i];
        const ColorAnchor& b = cmap[i+1];
        if (t <= b.t) {
            float f = (t - a.t) / ((b.t - a.t) > 1e-6f ? (b.t - a.t) : 1.f);
            return { a.r + (b.r-a.r)*f, a.g + (b.g-a.g)*f, a.b + (b.b-a.b)*f };
        }
    }
    return {cmap.back().r, cmap.back().g, cmap.back().b};
}
