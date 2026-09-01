#include "csv_keyframes.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <sstream>

namespace {

std::string normColName(std::string s) {
    // strip BOM, lowercase, remove whitespace / '_' / '-'
    std::string out;
    for (size_t i = 0; i < s.size(); ++i) {
        unsigned char c = (unsigned char)s[i];
        if (i == 0 && c == 0xEF) { i += 2; continue; }  // UTF-8 BOM EF BB BF
        if (std::isspace(c) || c == '_' || c == '-') continue;
        out.push_back((char)std::tolower(c));
    }
    return out;
}

std::vector<std::string> splitLine(const std::string& line) {
    std::vector<std::string> cells;
    std::string cur;
    for (char c : line) {
        if (c == ',') { cells.push_back(cur); cur.clear(); }
        else cur.push_back(c);
    }
    cells.push_back(cur);
    return cells;
}

std::string trim(const std::string& s) {
    size_t a = 0, b = s.size();
    while (a < b && std::isspace((unsigned char)s[a])) ++a;
    while (b > a && std::isspace((unsigned char)s[b-1])) --b;
    return s.substr(a, b - a);
}

} // namespace

Keyframes parseKeyframeCsv(const std::string& text) {
    Keyframes kf;
    std::vector<std::string> lines;
    {
        std::istringstream ss(text);
        std::string l;
        while (std::getline(ss, l)) { std::string t = trim(l); if (!t.empty()) lines.push_back(t); }
    }
    if (lines.empty()) throw std::runtime_error("empty file");
    // optional "fps,30" / "fps=30" / "fps:30" directive
    if (lines.front().compare(0, 3, "fps") == 0) {
        std::string first = lines.front();
        size_t p = first.find_first_of(",=:");
        if (p != std::string::npos) {
            std::string v = trim(first.substr(p + 1));
            int fps = std::atoi(v.c_str());
            if (fps > 0) { kf.fps = fps; kf.fpsFromFile = true; }
        }
        lines.erase(lines.begin());
    }
    if (lines.empty()) throw std::runtime_error("missing header line");
    std::vector<std::string> header = splitLine(lines[0]);
    std::map<std::string, int> colIdx;
    for (size_t i = 0; i < header.size(); ++i) colIdx[normColName(header[i])] = (int)i;
    if (colIdx.find("frame") == colIdx.end()) throw std::runtime_error("missing required 'frame' column");

    // Returns trimmed cell value; empty string = missing. (By value: no dangling refs.)
    auto getRaw = [&](const std::vector<std::string>& cells, const std::string& name) -> std::string {
        auto it = colIdx.find(name);
        if (it == colIdx.end() || (size_t)it->second >= cells.size()) return {};
        return trim(cells[it->second]);
    };

    for (size_t r = 1; r < lines.size(); ++r) {
        std::vector<std::string> cells = splitLine(lines[r]);
        std::string fRaw = getRaw(cells, "frame");
        if (fRaw.empty()) continue;
        double f = std::atof(fRaw.c_str());
        if (!std::isfinite(f)) continue;
        if (!kf.frames.empty() && f <= kf.frames.back())
            throw std::runtime_error("frame numbers must be strictly increasing (got " + std::to_string((long long)f) + ")");
        kf.frames.push_back(f);
        for (const auto& kv : colIdx) {
            const std::string& name = kv.first;
            if (name == "frame") continue;
            std::string raw = getRaw(cells, name);
            if (raw.empty()) continue;
            if (name == "color") { kf.colorRows.emplace_back(f, raw); kf.colSet.insert(name); continue; }
            if (name == "colorpos") { kf.colorPosRows.emplace_back(f, raw); kf.colSet.insert(name); continue; }
            double v = std::atof(raw.c_str());
            if (std::isfinite(v)) { kf.cols[name].push_back({f, v}); kf.colSet.insert(name); }
        }
    }
    if (kf.frames.size() < 2) throw std::runtime_error("need at least 2 frames");

    // unwrap periodic angles (theta, roll) for shortest-path interpolation
    for (const char* k : {"theta", "roll"}) {
        auto it = kf.cols.find(k);
        if (it == kf.cols.end()) continue;
        auto& arr = it->second;
        for (size_t i = 1; i < arr.size(); ++i) {
            double d = arr[i].value - arr[i-1].value;
            while (d > 180.0)  { arr[i].value -= 360.0; d -= 360.0; }
            while (d < -180.0) { arr[i].value += 360.0; d += 360.0; }
        }
    }
    return kf;
}

double catmullRom(const std::vector<KfSample>& col, double f) {
    size_t n = col.size();
    if (n == 0) return 0.0;
    if (n == 1) return col[0].value;
    if (f <= col[0].frame) return col[0].value;
    if (f >= col[n-1].frame) return col[n-1].value;
    size_t hi = 0;
    while (hi + 1 < n && col[hi+1].frame < f) ++hi;
    const auto& s1 = col[hi];
    const auto& s2 = col[hi+1];
    const double h1 = std::max(1e-9, s2.frame - s1.frame);
    const double d1 = (s2.value - s1.value) / h1;
    auto monotoneSlope = [](double d0, double d1, double h0, double h1) {
        if (d0 * d1 <= 0.0) return 0.0;
        const double w0 = 2.0*h1 + h0;
        const double w1 = h1 + 2.0*h0;
        return (w0 + w1) / (w0/d0 + w1/d1);
    };
    double m1 = d1, m2 = d1;
    if (hi > 0) {
        const auto& s0 = col[hi-1];
        const double h0 = std::max(1e-9, s1.frame - s0.frame);
        const double d0 = (s1.value - s0.value) / h0;
        m1 = monotoneSlope(d0, d1, h0, h1);
    }
    if (hi + 2 < n) {
        const auto& s3 = col[hi+2];
        const double h2 = std::max(1e-9, s3.frame - s2.frame);
        const double d2 = (s3.value - s2.value) / h2;
        m2 = monotoneSlope(d1, d2, h1, h2);
    }
    const double t = (f - s1.frame) / h1;
    const double t2 = t*t, t3 = t2*t;
    const double h00 = 2.0*t3 - 3.0*t2 + 1.0;
    const double h10 = t3 - 2.0*t2 + t;
    const double h01 = -2.0*t3 + 3.0*t2;
    const double h11 = t3 - t2;
    return h00*s1.value + h10*h1*m1 + h01*s2.value + h11*h1*m2;
}

// focal length (mm, 36mm full-frame) <-> horizontal fov (deg)
static double focalToHFov(double f){ return 2.0 * std::atan(18.0 / f) * 180.0 / 3.14159265358979; }

void applyKeyframe(const Keyframes& kf, double f, CameraState& cam, RenderParams& rp) {
    if (kf.frames.empty()) return;
    auto get = [&](const char* k) -> const std::vector<KfSample>* {
        auto it = kf.cols.find(k);
        return it == kf.cols.end() ? nullptr : &it->second;
    };
    const double PI = 3.14159265358979;
    // position
    if (const auto* c = get("x")) cam.pos.x = (float)catmullRom(*c, f);
    if (const auto* c = get("y")) cam.pos.y = (float)catmullRom(*c, f);
    if (const auto* c = get("z")) cam.pos.z = (float)catmullRom(*c, f);
    // Orientation: an explicit look-at target is authoritative.  theta/phi is
    // only a fallback for CSV files that do not provide tx/ty/tz.
    const auto* cx = get("tx");
    const auto* cy = get("ty");
    const auto* cz = get("tz");
    if (cx || cy || cz) {
        if (cx) cam.target.x = (float)catmullRom(*cx, f);
        if (cy) cam.target.y = (float)catmullRom(*cy, f);
        if (cz) cam.target.z = (float)catmullRom(*cz, f);
        cam.hasLookAt = true;
    } else {
        // theta: azimuth from +Z counter-clockwise; phi: polar from +Y.
        const auto* ct = get("theta");
        const auto* cp = get("phi");
        if (ct || cp) {
            double th = ct ? catmullRom(*ct, f) * PI / 180.0 : std::atan2((double)cam.target.x - cam.pos.x, (double)cam.target.z - cam.pos.z);
            double ph = cp ? catmullRom(*cp, f) * PI / 180.0 : 0.0;
            Vec3 dir((float)(std::sin(ph)*std::sin(th)), (float)std::cos(ph), (float)(std::sin(ph)*std::cos(th)));
            cam.target = cam.pos + dir;
            cam.hasLookAt = true;
        }
    }
    // roll
    if (const auto* c = get("roll")) cam.roll = (float)(catmullRom(*c, f) * PI / 180.0);
    // fov / focal (fov wins)
    if (const auto* c = get("fov")) cam.hFov = (float)catmullRom(*c, f);
    else if (const auto* c = get("focal")) cam.hFov = (float)focalToHFov(catmullRom(*c, f));
    // ISO is the current exposure value.  iso_max remains a legacy direct-CSV
    // compatibility column; GUI-generated scripts omit it and allow ISO 400.
    if (const auto* c = get("iso")) {
        const auto* maxColumn = get("isomax");
        const float maxIso = maxColumn ? (float)catmullRom(*maxColumn, f) : 400.f;
        cam.exposure = std::clamp((float)catmullRom(*c, f), 0.f, std::max(0.f, maxIso)) / 100.f;
    }
    // cheap panel uniforms
    if (const auto* c = get("webparity"))  rp.webParity  = std::lround(catmullRom(*c, f)) != 0;
    if (const auto* c = get("ptsize"))     rp.ptSize      = (float)catmullRom(*c, f);
    if (const auto* c = get("structsize")) rp.structSize  = (float)catmullRom(*c, f);
    if (const auto* c = get("dark"))       rp.darkScale   = (float)catmullRom(*c, f);
    if (const auto* c = get("floor"))      rp.brightFloor = (float)catmullRom(*c, f);
    if (const auto* c = get("opacity"))    rp.opacity     = (float)catmullRom(*c, f);
    if (const auto* c = get("viewrange"))  rp.viewRange   = (float)catmullRom(*c, f);
    if (const auto* c = get("glowsharp"))  rp.glowSharpness = (float)catmullRom(*c, f);
    if (const auto* c = get("farglow"))    rp.farGlow = (float)catmullRom(*c, f);
    if (const auto* c = get("bloomstrength")) rp.bloomStrength = (float)catmullRom(*c, f);
    if (const auto* c = get("bloomradius")) rp.bloomRadius = (float)catmullRom(*c, f);
    if (const auto* c = get("bloomthreshold")) rp.bloomThreshold = (float)catmullRom(*c, f);
    if (const auto* c = get("highlightcompression")) rp.highlightCompression = (float)catmullRom(*c, f);
    if (const auto* c = get("sharpen")) rp.sharpen = (float)catmullRom(*c, f);
    if (const auto* c = get("sharpenradius")) rp.sharpenRadius = (float)catmullRom(*c, f);
    if (const auto* c = get("boxwire")) rp.boxWireframe = std::lround(catmullRom(*c, f)) != 0;
    if (const auto* c = get("halomarker")) rp.haloMarker = std::lround(catmullRom(*c, f)) != 0;
    if (const auto* c = get("halox")) rp.halo.x = (float)catmullRom(*c, f);
    if (const auto* c = get("haloy")) rp.halo.y = (float)catmullRom(*c, f);
    if (const auto* c = get("haloz")) rp.halo.z = (float)catmullRom(*c, f);
    if (const auto* c = get("mode"))       rp.mode        = (int)std::lround(catmullRom(*c, f));
}

InitialPanel initialPanelFromKeyframes(const Keyframes& kf) {
    InitialPanel ip;
    auto first = [&](const char* k, double def) -> double {
        auto it = kf.cols.find(k);
        return (it != kf.cols.end() && !it->second.empty()) ? it->second[0].value : def;
    };
    ip.webParity = first("webparity", 0.0) >= .5;
    if (kf.colSet.count("sample")) { ip.hasSample = true; ip.sample = (float)first("sample", 1.0); }
    ip.deltaCutoff = (float)first("deltacutoff", -0.2);
    ip.colorLow = (float)first("colorlow", ip.colorLow);
    ip.colorHigh = (float)first("colorhigh", ip.colorHigh);
    ip.alphaX1 = (float)first("alphax1", ip.alphaX1);
    ip.alphaY0 = (float)first("alphay0", ip.alphaY0);
    ip.alphaY1 = (float)first("alphay1", ip.alphaY1);
    ip.alphaX2 = (float)first("alphax2", ip.alphaX2);
    ip.alphaY2 = (float)first("alphay2", ip.alphaY2);
    ip.alphaY3 = (float)first("alphay3", ip.alphaY3);
    if (kf.colSet.count("tilex")) ip.tx = (int)std::lround(first("tilex", 1.0));
    if (kf.colSet.count("tiley")) ip.ty = (int)std::lround(first("tiley", 1.0));
    if (kf.colSet.count("tilez")) ip.tz = (int)std::lround(first("tilez", 1.0));
    ip.tx = std::max(1, std::min(6, ip.tx));
    ip.ty = std::max(1, std::min(6, ip.ty));
    ip.tz = std::max(1, std::min(6, ip.tz));
    if (!kf.colorRows.empty()) {
        std::vector<std::string> hexes;
        std::vector<float> positions;
        {
            std::istringstream ss(kf.colorRows[0].second);
            std::string tok;
            while (std::getline(ss, tok, '|')) { std::string t = trim(tok); if (!t.empty()) hexes.push_back(t); }
        }
        if (!kf.colorPosRows.empty()) {
            std::istringstream ss(kf.colorPosRows[0].second);
            std::string tok;
            while (std::getline(ss, tok, '|')) {
                std::string t = trim(tok);
                if (!t.empty()) positions.push_back((float)std::atof(t.c_str()));
            }
        }
        bool positionsOk = positions.size() == hexes.size() && positions.size() >= 2;
        if (positionsOk) {
            for (size_t i = 0; i < positions.size(); ++i) {
                if (!std::isfinite(positions[i]) || (i > 0 && positions[i] <= positions[i-1])) {
                    positionsOk = false;
                    break;
                }
            }
        }
        if (positionsOk) {
            const float p0 = positions.front(), span = positions.back() - p0;
            if (span <= 1e-12f) positionsOk = false;
            else for (float& p : positions) p = (p - p0) / span;
        }
        if (hexes.size() >= 2) {
            ip.hasColor = true;
            for (size_t i = 0; i < hexes.size(); ++i) {
                RGBf rgb;
                if (hexToRgb(hexes[i], rgb))
                    ip.colormap.push_back({ positionsOk ? positions[i] : (float)i / (float)(hexes.size()-1), rgb.r, rgb.g, rgb.b });
            }
            if (ip.colormap.size() < 2) ip.hasColor = false;
        }
    }
    bool tx = kf.colSet.count("tx"), ty = kf.colSet.count("ty"), tz = kf.colSet.count("tz");
    if (tx || ty || tz) {
        ip.hasTarget = true;
        ip.target.x = tx ? (float)first("tx", 0.f) : 0.f;
        ip.target.y = ty ? (float)first("ty", 0.f) : 0.f;
        ip.target.z = tz ? (float)first("tz", 0.f) : 0.f;
    }
    bool hx = kf.colSet.count("halox"), hy = kf.colSet.count("haloy"), hz = kf.colSet.count("haloz");
    if (hx || hy || hz) {
        ip.hasHalo = true;
        ip.halo.x = hx ? (float)first("halox", 0.f) : 0.f;
        ip.halo.y = hy ? (float)first("haloy", 0.f) : 0.f;
        ip.halo.z = hz ? (float)first("haloz", 0.f) : 0.f;
    }
    return ip;
}
