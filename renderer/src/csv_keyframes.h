#pragma once
#include <string>
#include <vector>
#include <map>
#include <set>
#include <stdexcept>
#include "camera.h"
#include "color.h"

// One per-row sample for a numeric column.
struct KfSample { double frame; double value; };

// Parsed keyframe file. Semantics identical to the web page's parseKeyframeCsv.
struct Keyframes {
    int fps = 30;                                   // from "fps,30" directive or caller default
    bool fpsFromFile = false;                       // fps came from the file directive
    std::vector<double> frames;                     // sorted, unique
    std::map<std::string, std::vector<KfSample>> cols;
    std::set<std::string> colSet;                   // which columns are present
    std::vector<std::pair<double, std::string>> colorRows;  // frame, "hex|hex|..." for 'color'
    std::vector<std::pair<double, std::string>> colorPosRows;// frame, "0|0.5|..." for 'colorpos'
};

// Frame-0 initial panel params (sample / tiling / colormap / target / halo).
struct InitialPanel {
    bool webParity = false;
    bool hasSample = false; float sample = 1.f;
    float deltaCutoff = -0.2f;
    float colorLow = 2.f, colorHigh = 98.f;
    float alphaX1 = .3f, alphaY0 = .07f, alphaY1 = .38f;
    float alphaX2 = .7f, alphaY2 = .52f, alphaY3 = .56f;
    int tx = 1, ty = 1, tz = 1;
    bool hasColor = false; std::vector<ColorAnchor> colormap;
    bool hasTarget = false; Vec3 target{};
    bool hasHalo = false; Vec3 halo{};
};

// Throws std::runtime_error on malformed input.
Keyframes parseKeyframeCsv(const std::string& text);

// Catmull-Rom interpolation over samples at frame f (clamped at both ends).
double catmullRom(const std::vector<KfSample>& col, double f);

// Resolve camera + render params at frame f (per-frame interpolated columns).
void applyKeyframe(const Keyframes& kf, double f, CameraState& cam, RenderParams& rp);

// Collect initial-state values from the first row.
InitialPanel initialPanelFromKeyframes(const Keyframes& kf);
