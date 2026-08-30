#pragma once
#include <cmath>

// Minimal 3D vector + column-major 4x4 matrix helpers (OpenGL convention).
struct Vec3 {
    float x = 0, y = 0, z = 0;
    Vec3() = default;
    Vec3(float x_, float y_, float z_) : x(x_), y(y_), z(z_) {}
    Vec3 operator+(const Vec3& o) const { return {x+o.x, y+o.y, z+o.z}; }
    Vec3 operator-(const Vec3& o) const { return {x-o.x, y-o.y, z-o.z}; }
    Vec3 operator*(float s) const { return {x*s, y*s, z*s}; }
    Vec3 operator/(float s) const { return {x/s, y/s, z/s}; }
};

inline float dotV(const Vec3& a, const Vec3& b){ return a.x*b.x + a.y*b.y + a.z*b.z; }
inline float lenV(const Vec3& a){ return std::sqrt(dotV(a,a)); }
inline Vec3 normV(const Vec3& a){ float l = lenV(a); return l > 1e-12f ? a/l : Vec3{0,0,0}; }
inline Vec3 crossV(const Vec3& a, const Vec3& b){
    return {a.y*b.z - a.z*b.y, a.z*b.x - a.x*b.z, a.x*b.y - a.y*b.x};
}

// Camera state resolved from a keyframe file at a given frame.
struct CameraState {
    Vec3 pos{0,0,0};
    Vec3 target{0,0,0};      // look-at point (from theta/phi or tx/ty/tz)
    bool  hasLookAt = false; // target is meaningful
    float roll = 0.f;        // radians around the view axis (alpha_roll)
    float hFov = 60.f;       // horizontal field of view (deg)
    float exposure = 1.f;    // ISO/100
};

// Per-frame render parameters (CSV "cheap" columns).
struct RenderParams {
    bool  webParity  = false; // reproduce the ZIP WebGL shader/settings semantics
    int   mode       = 1;     // 0 = discrete particles, 1 = continuous structure
    float ptSize     = 1.2f;  // discrete base px at uSizeRef depth
    float structSize = 2.0f;  // structure base px at uSizeRef depth
    float uSizeRef   = 400.f; // reference depth (world units)
    float darkScale  = 500.f; // brightness attenuation length (Mpc/h)
    float brightFloor= 0.4f;  // minimum brightness
    float opacity    = 1.0f;  // global opacity multiplier
    float viewRange  = 5000.f;// cull particles farther than this (Mpc/h)
    float glowSharpness = 5.f;
    float farGlow = 0.35f;
    float bloomStrength = 0.2f;
    float bloomRadius = 0.4f;
    float bloomThreshold = 0.49f;
    float highlightCompression = 1.25f;
    float sharpen = 0.4f;
    float sharpenRadius = 2.f;
    bool  boxWireframe = false;
    bool  haloMarker = false;
    Vec3  halo{193.f, 152.f, 149.f};
    float nearP = 0.01f, farP = 5000.f;
    float bgR = 0.0274f, bgG = 0.0353f, bgB = 0.0510f;  // background 0x07090d
};

// Column-major 4x4 matrix: m[col*4 + row].
struct Mat4 { float m[16] = {0}; };

inline Mat4 mulMat(const Mat4& a, const Mat4& b){
    Mat4 r;
    for (int c = 0; c < 4; ++c)
        for (int row = 0; row < 4; ++row) {
            float s = 0;
            for (int k = 0; k < 4; ++k) s += a.m[k*4+row] * b.m[c*4+k];
            r.m[c*4+row] = s;
        }
    return r;
}

// Right-handed lookAt (camera looks along -z), then roll around the view axis.
inline Mat4 lookAtView(const Vec3& eye, const Vec3& target, float rollRad){
    Vec3 f = normV(target - eye);
    if (lenV(f) < 1e-12f) f = {0,0,-1};
    // Avoid the look-at singularity when the view direction is nearly parallel
    // to the usual +Y up vector. This keeps the camera basis stable near zenith.
    Vec3 up = std::fabs(f.y) > 0.999f ? Vec3{0,0,1} : Vec3{0,1,0};
    Vec3 s = normV(crossV(f, up));
    Vec3 u = crossV(s, f);
    Mat4 look;
    // Column-major storage, with basis vectors forming the matrix rows.
    // The previous layout transposed this rotation and made look-at targets
    // drift away from the screen centre.
    look.m[0]=s.x;  look.m[4]=s.y;  look.m[8]=s.z;   look.m[3]=0;
    look.m[1]=u.x;  look.m[5]=u.y;  look.m[9]=u.z;   look.m[7]=0;
    look.m[2]=-f.x; look.m[6]=-f.y; look.m[10]=-f.z; look.m[11]=0;
    look.m[12]=-dotV(s,eye); look.m[13]=-dotV(u,eye); look.m[14]=dotV(f,eye); look.m[15]=1;

    float c = std::cos(rollRad), s_ = std::sin(rollRad);
    Mat4 rz;
    rz.m[0]=c; rz.m[1]=s_; rz.m[5]=c; rz.m[4]=-s_; rz.m[10]=1; rz.m[15]=1;
    return mulMat(rz, look);
}

// Perspective from HORIZONTAL fov (deg) + aspect.
inline Mat4 perspectiveHFov(float hFovDeg, float aspect, float nearP, float farP){
    float fovY = 2.f * std::atan(std::tan(hFovDeg*3.14159265358979f/360.f) / aspect);
    float f = 1.f / std::tan(fovY*0.5f);
    Mat4 p;
    p.m[0] = f / aspect;
    p.m[5] = f;
    p.m[10] = (farP + nearP) / (nearP - farP);
    p.m[11] = -1.f;
    p.m[14] = 2.f * farP * nearP / (nearP - farP);
    return p;
}
