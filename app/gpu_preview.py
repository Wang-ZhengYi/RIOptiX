"""Native WGL realtime particle preview for RIOptiX.

The Tk application owns the preview surface and all input.  This module binds
an OpenGL context to that surface, uploads the representative particle buffer
once, and changes only uniforms while the camera moves.  It intentionally uses
only Win32/OpenGL system DLLs so the packaged application gains no runtime
dependency or browser process.
"""
from __future__ import annotations

import ctypes
import math
import sys
import time
from ctypes import wintypes

import numpy as np
from PIL import Image


class GpuPreviewError(RuntimeError):
    pass


if sys.platform == "win32":
    _WINFUNCTYPE = ctypes.WINFUNCTYPE
else:  # pragma: no cover - the product is Windows-only
    _WINFUNCTYPE = ctypes.CFUNCTYPE


class PIXELFORMATDESCRIPTOR(ctypes.Structure):
    _fields_ = [
        ("nSize", wintypes.WORD), ("nVersion", wintypes.WORD),
        ("dwFlags", wintypes.DWORD), ("iPixelType", ctypes.c_ubyte),
        ("cColorBits", ctypes.c_ubyte), ("cRedBits", ctypes.c_ubyte),
        ("cRedShift", ctypes.c_ubyte), ("cGreenBits", ctypes.c_ubyte),
        ("cGreenShift", ctypes.c_ubyte), ("cBlueBits", ctypes.c_ubyte),
        ("cBlueShift", ctypes.c_ubyte), ("cAlphaBits", ctypes.c_ubyte),
        ("cAlphaShift", ctypes.c_ubyte), ("cAccumBits", ctypes.c_ubyte),
        ("cAccumRedBits", ctypes.c_ubyte), ("cAccumGreenBits", ctypes.c_ubyte),
        ("cAccumBlueBits", ctypes.c_ubyte), ("cAccumAlphaBits", ctypes.c_ubyte),
        ("cDepthBits", ctypes.c_ubyte), ("cStencilBits", ctypes.c_ubyte),
        ("cAuxBuffers", ctypes.c_ubyte), ("iLayerType", ctypes.c_ubyte),
        ("bReserved", ctypes.c_ubyte), ("dwLayerMask", wintypes.DWORD),
        ("dwVisibleMask", wintypes.DWORD), ("dwDamageMask", wintypes.DWORD),
    ]


PFD_DRAW_TO_WINDOW = 0x00000004
PFD_SUPPORT_OPENGL = 0x00000020
PFD_DOUBLEBUFFER = 0x00000001
PFD_TYPE_RGBA = 0
PFD_MAIN_PLANE = 0
GL_COLOR_BUFFER_BIT = 0x00004000
GL_BLEND = 0x0BE2
GL_DEPTH_TEST = 0x0B71
GL_PROGRAM_POINT_SIZE = 0x8642
GL_POINT_SPRITE = 0x8861
GL_ARRAY_BUFFER = 0x8892
GL_STATIC_DRAW = 0x88E4
GL_FLOAT = 0x1406
GL_FALSE = 0
GL_POINTS = 0x0000
GL_VERTEX_SHADER = 0x8B31
GL_FRAGMENT_SHADER = 0x8B30
GL_COMPILE_STATUS = 0x8B81
GL_LINK_STATUS = 0x8B82
GL_SRC_ALPHA = 0x0302
GL_ZERO = 0
GL_ONE = 1
GL_ONE_MINUS_SRC_ALPHA = 0x0303
GL_RGB = 0x1907
GL_UNSIGNED_BYTE = 0x1401
GL_FRONT = 0x0404
GL_PACK_ALIGNMENT = 0x0D05


VERTEX_SHADER = r"""
#version 330 compatibility
layout(location=0) in vec4 particle;
layout(location=1) in vec4 galactic;
layout(location=2) in vec4 orbit;
uniform vec3 uCamera;
uniform vec3 uForward;
uniform vec3 uRight;
uniform vec3 uUp;
uniform vec2 uViewport;
uniform float uTanHalfFov;
uniform float uViewRange;
uniform float uDensityMean;
uniform float uLogMin;
uniform float uLogMax;
uniform float uDeltaCutoff;
uniform float uSample;
uniform float uWebParity;
uniform float uPointSize;
uniform float uStructSize;
uniform float uContinuous;
uniform float uPass;
uniform float uBloomRadius;
uniform float uGalaxy;
uniform float uGalaxyPatternPhase;
uniform vec3 uGalaxyOrbitClock;
uniform float uGalaxyOrbitSpeed;
uniform float uGalaxyPerturbN;
uniform float uGalaxyPerturbDamping;
uniform int uFocusCount;
uniform vec3 uFocus[16];
varying float vDensityT;
varying float vDistance;
varying float vValid;
varying float vComponent;
varying float vTemperature;
varying float vGalacticRadius;

uint hash32(uint x) {
    x ^= x >> 16u; x *= 0x7feb352du; x ^= x >> 15u;
    x *= 0x846ca68bu; x ^= x >> 16u; return x;
}

vec2 ellipsePosition(vec4 elements, float phaseOffset) {
    float theta = elements.z + phaseOffset;
    float cosineTheta = cos(theta), sineTheta = sin(theta);
    float cosineBeta = cos(elements.w), sineBeta = sin(elements.w);
    vec2 position = vec2(elements.x*cosineTheta*cosineBeta - elements.y*sineTheta*sineBeta,
                         elements.x*cosineTheta*sineBeta + elements.y*sineTheta*cosineBeta);
    if (uGalaxyPerturbN > .5 && uGalaxyPerturbDamping > .001) {
        float harmonic = theta*2.0*uGalaxyPerturbN;
        position += (elements.x/uGalaxyPerturbDamping)*vec2(sin(harmonic), cos(harmonic));
    }
    return position;
}

float orbitalPhase(float sourceVelocity) {
    // Preserve the physical velocity ratio instead of flattening it into a
    // saturated UI range.  Because sourceVelocity contains the configured
    // physical time step, that control now changes motion continuously too.
    float physicalScale = sqrt(max(sourceVelocity, .0001)/.20);
    float rate = (6.28318530718/120.0) * physicalScale * uGalaxyOrbitSpeed;
    // Split time into 1024-second chunks.  All terms stay small enough for
    // stable float precision over long sessions without a visible wrap jump.
    float phase = rate*uGalaxyOrbitClock.x;
    phase += mod(rate*1024.0, 6.28318530718)*uGalaxyOrbitClock.y;
    phase += mod(rate*4194304.0, 6.28318530718)*uGalaxyOrbitClock.z;
    return mod(phase, 6.28318530718);
}

void main() {
    vec3 worldPosition = particle.xyz;
    if (uGalaxy > 0.5) {
        // Every visual pass evaluates the same Beltoforion orbit.  The point's
        // baked local offset (disc thickness, HII cloud extent, etc.) is kept
        // while the shared orbit centre moves, so core and bloom cannot split.
        float localOrbit = orbitalPhase(galactic.z);
        vec2 initialOrbit = ellipsePosition(orbit, 0.0);
        vec2 currentOrbit = ellipsePosition(orbit, localOrbit);
        worldPosition.xz += currentOrbit - initialOrbit;
        float angle = uGalaxyPatternPhase;
        float cosine = cos(angle), sine = sin(angle);
        worldPosition.xz = mat2(cosine, -sine, sine, cosine) * worldPosition.xz;
    }
    vec3 rel = worldPosition - uCamera;
    if (uGalaxy < 0.5)
        rel -= round(rel / 250.0) * 250.0;
    float z = dot(rel, uForward);
    float distance = length(rel);
    bool focused = false;
    for (int i=0; i<uFocusCount; ++i) {
        vec3 fd = abs(mod(particle.xyz, 250.0) - mod(uFocus[i], 250.0));
        fd = min(fd, vec3(250.0) - fd);
        focused = focused || dot(fd, fd) <= 100.0;
    }
    float random01 = float(hash32(uint(gl_VertexID))) / 4294967295.0;
    float contrast = particle.w / max(uDensityMean, 1e-12);
    bool densityVisible = uGalaxy > 0.5 || uWebParity > 0.5 || contrast - 1.0 >= uDeltaCutoff;
    bool visible = z > 0.02 && distance <= uViewRange && densityVisible &&
                   (focused || random01 <= uSample);
    if (!visible) {
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
        gl_PointSize = 1.0;
        vValid = 0.0;
        vGalacticRadius = 0.0;
        return;
    }
    float aspect = uViewport.x / max(1.0, uViewport.y);
    float px = dot(rel, uRight) / max(z * uTanHalfFov, 1e-5);
    float py = dot(rel, uUp) / max(z * uTanHalfFov / aspect, 1e-5);
    gl_Position = vec4(px, py, 0.0, 1.0);
    float base = mix(uPointSize, uStructSize, uContinuous);
    float brightnessT = clamp((log(max(particle.w, 1e-12)) - uLogMin) /
                              max(uLogMax - uLogMin, 1e-6), 0.0, 1.0);
    if (uGalaxy > 0.5)
        base = uPointSize * max(.35, galactic.w);
    float projected = base * (uViewport.y/(2.0*uTanHalfFov)) / max(z, 0.2);
    // Continuous mode preserves a one-to-two-pixel density spine, matching
    // the CPU/OptiX structure layer. Projection-sized discs are reserved for
    // discrete particles; using them for the web turns haloes into soft blobs.
    float continuousPixels = clamp(0.70 + 0.28*uStructSize, 0.70, 2.40);
    float corePixels = mix(clamp(projected, 0.65, 14.0), continuousPixels, uContinuous);
    if (uGalaxy > 0.5) {
        // An external galaxy is unresolved surface light, not a cloud of
        // macroscopic marbles.  Keep ordinary stars sub-pixel and reserve a
        // visible core for the luminous tail and compact HII complexes.
        if (galactic.x < .5)
            corePixels = clamp(.74 + .58*pow(brightnessT,2.4) + 1.6/max(z,2.0), .74, 1.70);
        else if (galactic.x < 1.5)
            corePixels = clamp(.70 + .16*galactic.w + 1.0/max(z,3.0), .70, 1.80);
        else if (galactic.x < 2.5)
            corePixels = clamp(1.4 + .48*galactic.w, 1.5, 5.0);
        else
            corePixels = clamp(.90 + .38*galactic.w + 1.4/max(z,2.0), .95, 2.35);
    }
    float bloomPixels = 2.0 * (1.0 + 7.0*uBloomRadius);
    if (uGalaxy > 0.5 && uPass > 2.5)
        gl_PointSize = min(34.0, max(corePixels*1.35,
                           corePixels + bloomPixels * (.78 + .45*brightnessT)));
    else if (uGalaxy > 0.5 && uPass > 1.5)
        gl_PointSize = min(20.0, max(corePixels * 1.55, galactic.w * 1.65));
    else if (uGalaxy > 0.5 && uPass > .5) {
        // Every unresolved stellar population contributes a very faint broad
        // surface-brightness layer; only the luminous tail receives strong
        // bloom.  This fills the optical disc without enlarging star cores.
        float populationHaze = mix(.62,.12,smoothstep(0.0,1.0,(galactic.y-.16)/.48));
        float bloomScale = galactic.x < .5 ? populationHaze + .28*pow(brightnessT,3.0) :
                           (galactic.x < 1.5 ? .62 : .0);
        gl_PointSize = min(16.0, max(corePixels, corePixels + bloomPixels*bloomScale));
    }
    else
        gl_PointSize = uPass > 0.5 ? min(40.0, corePixels + bloomPixels) : corePixels;
    vDensityT = brightnessT;
    vDistance = distance;
    vValid = 1.0;
    vComponent = galactic.x;
    vTemperature = galactic.y;
    vGalacticRadius = length(worldPosition.xz);
}
"""


FRAGMENT_SHADER = r"""
#version 330 compatibility
uniform float uPass;
uniform float uContinuous;
uniform float uOpacity;
uniform float uIso;
uniform float uDarkScale;
uniform float uBrightFloor;
uniform float uGlowSharpness;
uniform float uFarGlow;
uniform float uBloomStrength;
uniform float uBloomThreshold;
uniform float uCompression;
uniform float uWebParity;
uniform float uEnergyGain;
uniform float uSharpen;
uniform float uSharpenRadius;
uniform float uGalaxy;
uniform vec2 uAlphaX;
uniform vec4 uAlphaY;
uniform int uColorCount;
uniform float uColorPos[8];
uniform vec3 uColor[8];
varying float vDensityT;
varying float vDistance;
varying float vValid;
varying float vComponent;
varying float vTemperature;
varying float vGalacticRadius;

float smooth01(float x) { x=clamp(x,0.0,1.0); return x*x*(3.0-2.0*x); }

float alphaCurve(float t) {
    if (t <= uAlphaX.x)
        return mix(uAlphaY.x, uAlphaY.y, smooth01(t/max(uAlphaX.x,1e-5)));
    if (t <= uAlphaX.y)
        return mix(uAlphaY.y, uAlphaY.z,
                   smooth01((t-uAlphaX.x)/max(uAlphaX.y-uAlphaX.x,1e-5)));
    return mix(uAlphaY.z, uAlphaY.w,
               smooth01((t-uAlphaX.y)/max(1.0-uAlphaX.y,1e-5)));
}

vec3 colorMap(float t) {
    vec3 result = uColor[0];
    for (int i=1; i<8; ++i) {
        if (i >= uColorCount) break;
        float w = smooth01((t-uColorPos[i-1])/max(uColorPos[i]-uColorPos[i-1],1e-5));
        result = mix(result, uColor[i], w);
        if (t <= uColorPos[i]) break;
    }
    return result;
}

// Fast RGB approximation of a Planckian radiator. The metadata stores a
// logarithmic 2,400-52,000 K value so O/B stars do not collapse to one colour.
vec3 blackbodyColor(float normalizedTemperature) {
    float temperature = 2400.0 * pow(52000.0/2400.0,
                                    clamp(normalizedTemperature,0.0,1.0)) / 100.0;
    float red, green, blue;
    if (temperature <= 66.0) {
        red = 1.0;
        green = clamp(.39008158*log(max(temperature,1.0))-.63184144,0.0,1.0);
        blue = temperature <= 19.0 ? 0.0 :
               clamp(.54320679*log(max(temperature-10.0,1.0))-1.19625409,0.0,1.0);
    } else {
        red = clamp(1.29293619*pow(max(temperature-60.0,1.0),-.13320476),0.0,1.0);
        green = clamp(1.12989086*pow(max(temperature-60.0,1.0),-.07551485),0.0,1.0);
        blue = 1.0;
    }
    return vec3(red,green,blue);
}

vec3 nebularEmission(float ionization, float hiiWeight) {
    // Visible recombination/forbidden lines: H-alpha 656.3 nm, H-beta
    // 486.1 nm and [O III] 500.7 nm.  The generated gas temperature controls
    // their relative strength; bloom only spreads the resulting spectrum.
    vec3 hAlpha = vec3(1.00,.025,.008);
    vec3 hBeta = vec3(.12,.34,1.00);
    vec3 oxygenIII = vec3(.02,1.00,.46);
    float ion = smooth01(ionization);
    vec3 spectrum = hAlpha*mix(.62,.28,ion) + hBeta*(.12+.16*ion) +
                    oxygenIII*mix(.08,.52,ion);
    return mix(spectrum*.62,spectrum,hiiWeight);
}

void main() {
    if (vValid < 0.5) discard;
    if (uGalaxy > 0.5) {
        bool dustPass = uPass > 1.5 && uPass < 2.5;
        bool hiiPass = uPass > 2.5;
        if (dustPass && (vComponent < 1.5 || vComponent > 2.5)) discard;
        if (hiiPass && vComponent < 2.5) discard;
        if (!dustPass && !hiiPass && vComponent > 1.5) discard;
    }
    vec2 q = gl_PointCoord * 2.0 - 1.0;
    float d2 = dot(q,q);
    if (d2 > 1.0) discard;
    float distanceU = clamp(vDistance/max(uDarkScale,1e-3),0.0,1.0);
    float attenuation = mix(1.0, uBrightFloor, smooth01(distanceU));
    float colorT = mix(sqrt(vDensityT), vDensityT, uWebParity);
    vec3 color = colorMap(colorT) * attenuation * max(0.01,uIso/100.0);
    if (uGalaxy > 0.5) {
        if (vComponent < .5) {
            color = blackbodyColor(vTemperature);
            float starLuma = dot(color,vec3(.2126,.7152,.0722));
            color = clamp(mix(vec3(starLuma),color,1.30),vec3(0.0),vec3(1.25));
            // Population-aware colour separation: the compact K/M-dominated
            // bulge is red-gold, while hot young disc/arm stars are blue-white.
            // Temperature still supplies the base spectrum; these weights
            // model population mixing and dust reddening rather than a fixed
            // arbitrary galaxy palette.
            float centralPopulation = 1.0-smooth01((vGalacticRadius-.45)/3.4);
            float hotPopulation = smooth01((vTemperature-.34)/.46);
            float discPopulation = smooth01((vGalacticRadius-1.4)/6.2);
            color = mix(color,vec3(1.00,.34,.14),.54*centralPopulation*(1.0-.35*hotPopulation));
            color = mix(color,vec3(.30,.62,1.00),discPopulation*(.28+.48*hotPopulation));
        } else if (vComponent < 1.5) {
            color = mix(vec3(.055,.085,.115), nebularEmission(vTemperature,.10), .11);
        } else if (vComponent < 2.5) {
            color = vec3(0.0);
        } else {
            // HII colour is dominated by recombination/[O III] emission, with
            // a warm contribution from the embedded young stellar cluster.
            color = mix(vec3(1.0,.18,.32), nebularEmission(vTemperature,.92), .43);
        }
        float stellarResponse = vComponent < .5 ? mix(.52,1.32,pow(vDensityT,1.55)) :
                                mix(.38,1.05,vDensityT);
        color *= attenuation * max(.04, uIso/100.0) * stellarResponse;
    } else {
        color *= mix(1.0, 1.45, uWebParity);
    }
    color = color / (1.0 + color * max(0.0,uCompression-1.0) * 0.35);
    float alpha = alphaCurve(vDensityT) * uOpacity * uEnergyGain;
    if (uGalaxy > 0.5) {
        // Hundreds of thousands of overlapping stars must not saturate the
        // whole disc.  Gas/dust stay faint and volumetric; compact HII knots
        // retain enough energy to read through the stellar background.
        float coreRelief = mix(.30,1.0,smooth01((vGalacticRadius-.8)/4.8));
        float componentAlpha = vComponent < .5 ? .30*coreRelief :
                               (vComponent < 1.5 ? .024 :
                               (vComponent < 2.5 ? .055 : .050));
        float densityResponse = vComponent < .5 ? mix(.38,1.0,pow(vDensityT,1.55)) :
                                mix(.14,1.0,vDensityT);
        alpha = componentAlpha * uOpacity * densityResponse;
    }
    alpha = mix(alpha, max(alpha, (.04 + vDensityT*(.90-.04))*uOpacity), uWebParity);
    if (uGalaxy > 0.5 && uPass > 1.5 && uPass < 2.5) {
        // A thin multiplicative absorption layer produces the filamentary
        // lanes seen in optical/NIR images without painting additive brown
        // blobs over the stellar disc.
        float lane = exp(-mix(2.4,5.2,vTemperature)*d2);
        alpha = clamp((.010 + .060*vDensityT) * uOpacity * lane, 0.0, .085);
        gl_FragColor = vec4(0.0,0.0,0.0,alpha);
        return;
    }
    if (uGalaxy > 0.5 && uPass > 2.5) {
        // Transparent Strömgren volume: a broad low-density gas halo, a weak
        // limb-brightened shell and a small high-excitation core.  Premultiplied
        // output keeps overlapping regions luminous without opaque pink discs.
        float radius = sqrt(d2);
        float gasHalo = exp(-mix(1.15,2.05,clamp(uGlowSharpness/10.0,0.0,1.0))*d2);
        float shell = exp(-pow((radius-.62)/.19,2.0));
        float excitationCore = exp(-7.5*d2);
        float volume = .58*gasHalo + .16*shell + .26*excitationCore;
        alpha = clamp((.018 + .090*vDensityT) * uOpacity * volume *
                      (.72 + .82*uBloomStrength), 0.0, .12);
        vec3 gasColor = mix(color*.78, min(vec3(1.35),color*1.22+vec3(.18,.12,.20)),
                            excitationCore);
        gl_FragColor = vec4(gasColor * alpha, alpha);
        return;
    }
    if (uPass > 0.5) {
        float luminance = dot(color, vec3(0.2126,0.7152,0.0722));
        float brightSignal = uGalaxy > 0.5 ? vDensityT : max(luminance, vDensityT);
        float bright = smooth01((brightSignal-uBloomThreshold)/max(1.0-uBloomThreshold,0.05));
        if (uGalaxy > 0.5 && vComponent < .5)
            bright = (mix(.22,.018,smooth01((vTemperature-.16)/.48)) +
                      .92*smooth01((vDensityT-.72)/.28)) *
                     mix(.40,1.0,smooth01((vGalacticRadius-.7)/4.2));
        if (uGalaxy > 0.5 && vComponent > .5 && vComponent < 1.5)
            bright = .055 + .16*bright;
        float farBoost = 1.0 + uFarGlow * smooth01(vDistance/500.0);
        if (uGalaxy > 0.5)
            farBoost *= vComponent > 2.5 ? 1.25 : (vComponent < .5 ? 1.10 : .72);
        alpha *= exp(-mix(3.0,7.0,clamp(uGlowSharpness/10.0,0.0,1.0))*d2) *
                 uBloomStrength * farBoost * bright;
        gl_FragColor = vec4(color * alpha, alpha);
    } else {
        float sharp = mix(5.5,3.0,uContinuous) * (1.0 + 1.8*uSharpen);
        if (uGalaxy > 0.5 && vComponent > .5 && vComponent < 2.5)
            sharp *= .55;
        sharp /= max(0.55, uSharpenRadius * 0.5);
        alpha *= exp(-sharp*d2);
        gl_FragColor = vec4(color * alpha, alpha);
    }
}
"""


class GpuRealtimePreview:
    """Persistent GPU renderer bound to a Tk surface HWND."""

    def __init__(self, surface) -> None:
        if sys.platform != "win32":
            raise GpuPreviewError("WGL preview requires Windows")
        self.surface = surface
        self.hwnd = int(surface.winfo_id())
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        self.gl = ctypes.WinDLL("opengl32", use_last_error=True)
        self.winmm = ctypes.WinDLL("winmm", use_last_error=True)
        self.winmm.timeBeginPeriod.argtypes = [ctypes.c_uint]
        self.winmm.timeBeginPeriod.restype = ctypes.c_uint
        self.winmm.timeEndPeriod.argtypes = [ctypes.c_uint]
        self.winmm.timeEndPeriod.restype = ctypes.c_uint
        # Improve short Tk timer granularity where the Windows build honours
        # multimedia timer requests. Keep it scoped to the live preview and
        # release it in close().
        self.timer_period_active = False
        self.user32.GetDC.argtypes = [wintypes.HWND]
        self.user32.GetDC.restype = wintypes.HDC
        self.user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        self.user32.ReleaseDC.restype = ctypes.c_int
        self.gdi32.ChoosePixelFormat.argtypes = [wintypes.HDC, ctypes.POINTER(PIXELFORMATDESCRIPTOR)]
        self.gdi32.ChoosePixelFormat.restype = ctypes.c_int
        self.gdi32.SetPixelFormat.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.POINTER(PIXELFORMATDESCRIPTOR)]
        self.gdi32.SetPixelFormat.restype = wintypes.BOOL
        self.gdi32.GetPixelFormat.argtypes = [wintypes.HDC]
        self.gdi32.GetPixelFormat.restype = ctypes.c_int
        self.gdi32.SwapBuffers.argtypes = [wintypes.HDC]
        self.gdi32.SwapBuffers.restype = wintypes.BOOL
        self.gl.wglCreateContext.argtypes = [wintypes.HDC]
        self.gl.wglCreateContext.restype = wintypes.HANDLE
        self.gl.wglMakeCurrent.argtypes = [wintypes.HDC, wintypes.HANDLE]
        self.gl.wglMakeCurrent.restype = wintypes.BOOL
        self.gl.wglGetCurrentContext.argtypes = []
        self.gl.wglGetCurrentContext.restype = wintypes.HANDLE
        self.gl.wglDeleteContext.argtypes = [wintypes.HANDLE]
        self.gl.wglGetProcAddress.argtypes = [ctypes.c_char_p]
        self.gl.wglGetProcAddress.restype = ctypes.c_void_p
        self.hdc = self.user32.GetDC(self.hwnd)
        if not self.hdc:
            raise GpuPreviewError("GetDC failed")
        pfd = PIXELFORMATDESCRIPTOR()
        pfd.nSize = ctypes.sizeof(PIXELFORMATDESCRIPTOR)
        pfd.nVersion = 1
        pfd.dwFlags = PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER
        pfd.iPixelType = PFD_TYPE_RGBA
        pfd.cColorBits = 32
        pfd.cAlphaBits = 8
        pfd.cDepthBits = 0
        pfd.iLayerType = PFD_MAIN_PLANE
        if not self.gdi32.GetPixelFormat(self.hdc):
            pixel_format = self.gdi32.ChoosePixelFormat(self.hdc, ctypes.byref(pfd))
            if not pixel_format or not self.gdi32.SetPixelFormat(self.hdc, pixel_format, ctypes.byref(pfd)):
                raise GpuPreviewError("OpenGL pixel format setup failed")
        self.context = self.gl.wglCreateContext(self.hdc)
        if not self.context or not self.gl.wglMakeCurrent(self.hdc, self.context):
            raise GpuPreviewError("WGL context creation failed")
        self._load_functions()
        self.program = self._create_program(VERTEX_SHADER, FRAGMENT_SHADER)
        self.uniform_locations: dict[str, int] = {}
        self.vao = ctypes.c_uint(0)
        self.glGenVertexArrays(1, ctypes.byref(self.vao))
        self.glBindVertexArray(self.vao.value)
        self.vbo = ctypes.c_uint(0)
        self.glGenBuffers(1, ctypes.byref(self.vbo))
        self.metadata_vbo = ctypes.c_uint(0)
        self.glGenBuffers(1, ctypes.byref(self.metadata_vbo))
        self.orbit_vbo = ctypes.c_uint(0)
        self.glGenBuffers(1, ctypes.byref(self.orbit_vbo))
        self.count = 0
        self.data_key = None
        self.has_metadata = False
        self.position_buffer_bytes = 0
        self.metadata_buffer_bytes = 0
        self.orbit_buffer_bytes = 0
        self.last_size = (0, 0)
        self.uniform_value_cache: dict[str, object] = {}
        self.focus_data_key = object()
        self.glClearColor(0.0, 0.008, 0.022, 1.0)
        self.glDisable(GL_DEPTH_TEST)
        self.glEnable(GL_BLEND)
        self.glEnable(GL_PROGRAM_POINT_SIZE)
        self.glEnable(GL_POINT_SPRITE)
        self.glUseProgram(self.program)
        self.glBindVertexArray(self.vao.value)
        self.timer_period_active = self.winmm.timeBeginPeriod(1) == 0
        try:
            swap_interval = self._proc("wglSwapIntervalEXT", ctypes.c_int, ctypes.c_int)
            swap_interval(0)
        except GpuPreviewError:
            pass

    def _proc(self, name: str, restype, *argtypes):
        pointer = self.gl.wglGetProcAddress(name.encode("ascii"))
        if not pointer or pointer in (1, 2, 3, -1):
            try:
                function = getattr(self.gl, name)
                function.restype = restype
                function.argtypes = list(argtypes)
                return function
            except AttributeError as exc:
                raise GpuPreviewError(f"OpenGL function unavailable: {name}") from exc
        return _WINFUNCTYPE(restype, *argtypes)(pointer)

    def _load_functions(self) -> None:
        self.glCreateShader = self._proc("glCreateShader", ctypes.c_uint, ctypes.c_uint)
        self.glShaderSource = self._proc("glShaderSource", None, ctypes.c_uint, ctypes.c_int,
                                         ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_int))
        self.glCompileShader = self._proc("glCompileShader", None, ctypes.c_uint)
        self.glGetShaderiv = self._proc("glGetShaderiv", None, ctypes.c_uint, ctypes.c_uint,
                                        ctypes.POINTER(ctypes.c_int))
        self.glGetShaderInfoLog = self._proc("glGetShaderInfoLog", None, ctypes.c_uint, ctypes.c_int,
                                             ctypes.POINTER(ctypes.c_int), ctypes.c_char_p)
        self.glCreateProgram = self._proc("glCreateProgram", ctypes.c_uint)
        self.glAttachShader = self._proc("glAttachShader", None, ctypes.c_uint, ctypes.c_uint)
        self.glLinkProgram = self._proc("glLinkProgram", None, ctypes.c_uint)
        self.glGetProgramiv = self._proc("glGetProgramiv", None, ctypes.c_uint, ctypes.c_uint,
                                         ctypes.POINTER(ctypes.c_int))
        self.glGetProgramInfoLog = self._proc("glGetProgramInfoLog", None, ctypes.c_uint, ctypes.c_int,
                                              ctypes.POINTER(ctypes.c_int), ctypes.c_char_p)
        self.glDeleteShader = self._proc("glDeleteShader", None, ctypes.c_uint)
        self.glDeleteProgram = self._proc("glDeleteProgram", None, ctypes.c_uint)
        self.glUseProgram = self._proc("glUseProgram", None, ctypes.c_uint)
        self.glGenBuffers = self._proc("glGenBuffers", None, ctypes.c_int, ctypes.POINTER(ctypes.c_uint))
        self.glDeleteBuffers = self._proc("glDeleteBuffers", None, ctypes.c_int, ctypes.POINTER(ctypes.c_uint))
        self.glBindBuffer = self._proc("glBindBuffer", None, ctypes.c_uint, ctypes.c_uint)
        self.glBufferData = self._proc("glBufferData", None, ctypes.c_uint, ctypes.c_size_t,
                                       ctypes.c_void_p, ctypes.c_uint)
        self.glEnableVertexAttribArray = self._proc("glEnableVertexAttribArray", None, ctypes.c_uint)
        self.glDisableVertexAttribArray = self._proc("glDisableVertexAttribArray", None, ctypes.c_uint)
        self.glVertexAttrib4f = self._proc("glVertexAttrib4f", None, ctypes.c_uint, ctypes.c_float,
                                          ctypes.c_float, ctypes.c_float, ctypes.c_float)
        self.glVertexAttribPointer = self._proc("glVertexAttribPointer", None, ctypes.c_uint, ctypes.c_int,
                                                ctypes.c_uint, ctypes.c_ubyte, ctypes.c_int, ctypes.c_void_p)
        self.glGenVertexArrays = self._proc("glGenVertexArrays", None, ctypes.c_int,
                                            ctypes.POINTER(ctypes.c_uint))
        self.glBindVertexArray = self._proc("glBindVertexArray", None, ctypes.c_uint)
        self.glDeleteVertexArrays = self._proc("glDeleteVertexArrays", None, ctypes.c_int,
                                               ctypes.POINTER(ctypes.c_uint))
        self.glGetUniformLocation = self._proc("glGetUniformLocation", ctypes.c_int, ctypes.c_uint,
                                               ctypes.c_char_p)
        self.glUniform1f = self._proc("glUniform1f", None, ctypes.c_int, ctypes.c_float)
        self.glUniform1i = self._proc("glUniform1i", None, ctypes.c_int, ctypes.c_int)
        self.glUniform2f = self._proc("glUniform2f", None, ctypes.c_int, ctypes.c_float, ctypes.c_float)
        self.glUniform3f = self._proc("glUniform3f", None, ctypes.c_int, ctypes.c_float,
                                      ctypes.c_float, ctypes.c_float)
        self.glUniform3fv = self._proc("glUniform3fv", None, ctypes.c_int, ctypes.c_int,
                                       ctypes.POINTER(ctypes.c_float))
        self.glUniform4f = self._proc("glUniform4f", None, ctypes.c_int, ctypes.c_float,
                                      ctypes.c_float, ctypes.c_float, ctypes.c_float)
        self.glViewport = self.gl.glViewport
        self.glViewport.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        self.glClearColor = self.gl.glClearColor
        self.glClearColor.argtypes = [ctypes.c_float] * 4
        self.glClear = self.gl.glClear
        self.glClear.argtypes = [ctypes.c_uint]
        self.glEnable = self.gl.glEnable
        self.glEnable.argtypes = [ctypes.c_uint]
        self.glDisable = self.gl.glDisable
        self.glDisable.argtypes = [ctypes.c_uint]
        self.glBlendFunc = self.gl.glBlendFunc
        self.glBlendFunc.argtypes = [ctypes.c_uint, ctypes.c_uint]
        self.glDrawArrays = self.gl.glDrawArrays
        self.glDrawArrays.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_int]
        self.glReadPixels = self.gl.glReadPixels
        self.glReadPixels.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
        self.glReadBuffer = self.gl.glReadBuffer
        self.glReadBuffer.argtypes = [ctypes.c_uint]
        self.glPixelStorei = self.gl.glPixelStorei
        self.glPixelStorei.argtypes = [ctypes.c_uint, ctypes.c_int]

    def _compile(self, kind: int, source: str) -> int:
        shader = int(self.glCreateShader(kind))
        encoded = source.encode("utf-8")
        value = ctypes.c_char_p(encoded)
        self.glShaderSource(shader, 1, ctypes.byref(value), None)
        self.glCompileShader(shader)
        ok = ctypes.c_int()
        self.glGetShaderiv(shader, GL_COMPILE_STATUS, ctypes.byref(ok))
        if not ok.value:
            buffer = ctypes.create_string_buffer(8192)
            self.glGetShaderInfoLog(shader, len(buffer), None, buffer)
            raise GpuPreviewError(buffer.value.decode("utf-8", "replace"))
        return shader

    def _create_program(self, vertex_source: str, fragment_source: str) -> int:
        vertex = self._compile(GL_VERTEX_SHADER, vertex_source)
        fragment = self._compile(GL_FRAGMENT_SHADER, fragment_source)
        program = int(self.glCreateProgram())
        self.glAttachShader(program, vertex)
        self.glAttachShader(program, fragment)
        self.glLinkProgram(program)
        ok = ctypes.c_int()
        self.glGetProgramiv(program, GL_LINK_STATUS, ctypes.byref(ok))
        self.glDeleteShader(vertex)
        self.glDeleteShader(fragment)
        if not ok.value:
            buffer = ctypes.create_string_buffer(8192)
            self.glGetProgramInfoLog(program, len(buffer), None, buffer)
            raise GpuPreviewError(buffer.value.decode("utf-8", "replace"))
        return program

    def _make_current(self) -> None:
        if self.gl.wglGetCurrentContext() == self.context:
            return
        if not self.gl.wglMakeCurrent(self.hdc, self.context):
            raise GpuPreviewError("wglMakeCurrent failed")

    def upload(self, points: np.ndarray, density: np.ndarray, key=None,
               metadata: np.ndarray | None = None,
               orbits: np.ndarray | None = None) -> None:
        self._make_current()
        # Keep the always-read position/density stream compact. Cosmic-web
        # particles do not carry galaxy metadata, so the former 8-float
        # interleaved buffer wasted half its upload and vertex-cache bandwidth.
        # This changes storage only; the shader and both visual passes remain
        # identical.
        packed = np.empty((len(points), 4), dtype=np.float32)
        packed[:, :3] = np.asarray(points, dtype=np.float32)
        packed[:, 3] = np.asarray(density, dtype=np.float32)
        packed = np.ascontiguousarray(packed)
        self.glBindVertexArray(self.vao.value)
        self.glBindBuffer(GL_ARRAY_BUFFER, self.vbo.value)
        self.glBufferData(GL_ARRAY_BUFFER, packed.nbytes,
                          packed.ctypes.data_as(ctypes.c_void_p), GL_STATIC_DRAW)
        self.position_buffer_bytes = packed.nbytes
        self.glEnableVertexAttribArray(0)
        self.glVertexAttribPointer(0, 4, GL_FLOAT, GL_FALSE, 16, None)
        if metadata is not None:
            values = np.ascontiguousarray(metadata, dtype=np.float32)
            if values.shape != (len(points), 4):
                raise ValueError("galaxy metadata must have shape (particle_count, 4)")
            self.glBindBuffer(GL_ARRAY_BUFFER, self.metadata_vbo.value)
            self.glBufferData(GL_ARRAY_BUFFER, values.nbytes,
                              values.ctypes.data_as(ctypes.c_void_p), GL_STATIC_DRAW)
            self.metadata_buffer_bytes = values.nbytes
            self.glEnableVertexAttribArray(1)
            self.glVertexAttribPointer(1, 4, GL_FLOAT, GL_FALSE, 16, None)
            self.has_metadata = True
        else:
            self.glDisableVertexAttribArray(1)
            self.glVertexAttrib4f(1, 0.0, 0.0, 0.0, 0.0)
            self.has_metadata = False
            self.metadata_buffer_bytes = 0
        if orbits is not None:
            orbit_values = np.ascontiguousarray(orbits, dtype=np.float32)
            if orbit_values.shape != (len(points), 4):
                raise ValueError("galaxy orbits must have shape (particle_count, 4)")
            self.glBindBuffer(GL_ARRAY_BUFFER, self.orbit_vbo.value)
            self.glBufferData(GL_ARRAY_BUFFER, orbit_values.nbytes,
                              orbit_values.ctypes.data_as(ctypes.c_void_p), GL_STATIC_DRAW)
            self.orbit_buffer_bytes = orbit_values.nbytes
            self.glEnableVertexAttribArray(2)
            self.glVertexAttribPointer(2, 4, GL_FLOAT, GL_FALSE, 16, None)
        else:
            self.glDisableVertexAttribArray(2)
            self.glVertexAttrib4f(2, 0.0, 0.0, 0.0, 0.0)
            self.orbit_buffer_bytes = 0
        self.count = len(packed)
        self.data_key = key
        self.focus_data_key = object()

    def _uniform(self, name: str) -> int:
        location = self.uniform_locations.get(name)
        if location is None:
            location = int(self.glGetUniformLocation(self.program, name.encode("ascii")))
            self.uniform_locations[name] = location
        return location

    def _uniform1f(self, name: str, value: float, *, cache: bool = True) -> None:
        value = float(value)
        key = ("1f", value)
        if not cache or self.uniform_value_cache.get(name) != key:
            self.glUniform1f(self._uniform(name), value)
            self.uniform_value_cache[name] = key

    def _uniform1i(self, name: str, value: int, *, cache: bool = True) -> None:
        value = int(value)
        key = ("1i", value)
        if not cache or self.uniform_value_cache.get(name) != key:
            self.glUniform1i(self._uniform(name), value)
            self.uniform_value_cache[name] = key

    def _uniform2f(self, name: str, first: float, second: float, *, cache: bool = True) -> None:
        values = (float(first), float(second))
        key = ("2f", values)
        if not cache or self.uniform_value_cache.get(name) != key:
            self.glUniform2f(self._uniform(name), *values)
            self.uniform_value_cache[name] = key

    def _uniform3f(self, name: str, values, *, cache: bool = True) -> None:
        values = tuple(map(float, values))
        key = ("3f", values)
        if not cache or self.uniform_value_cache.get(name) != key:
            self.glUniform3f(self._uniform(name), *values)
            self.uniform_value_cache[name] = key

    def _uniform4f(self, name: str, values, *, cache: bool = True) -> None:
        values = tuple(map(float, values))
        key = ("4f", values)
        if not cache or self.uniform_value_cache.get(name) != key:
            self.glUniform4f(self._uniform(name), *values)
            self.uniform_value_cache[name] = key

    @staticmethod
    def _basis(camera, target, roll_degrees: float):
        fx = float(target[0]) - float(camera[0])
        fy = float(target[1]) - float(camera[1])
        fz = float(target[2]) - float(camera[2])
        inverse_forward = 1.0 / max(1e-8, math.sqrt(fx * fx + fy * fy + fz * fz))
        forward = (fx * inverse_forward, fy * inverse_forward, fz * inverse_forward)
        # cross(forward, world-up)
        rx, ry, rz = -forward[2], 0.0, forward[0]
        right_length = math.sqrt(rx * rx + rz * rz)
        if right_length < 1e-7:
            right = (1.0, 0.0, 0.0)
        else:
            inverse_right = 1.0 / right_length
            right = (rx * inverse_right, ry, rz * inverse_right)
        # cross(right, forward)
        up = (right[1] * forward[2] - right[2] * forward[1],
              right[2] * forward[0] - right[0] * forward[2],
              right[0] * forward[1] - right[1] * forward[0])
        roll = math.radians(float(roll_degrees))
        cosine, sine = math.cos(roll), math.sin(roll)
        rolled_right = tuple(right[index] * cosine + up[index] * sine for index in range(3))
        rolled_up = tuple(up[index] * cosine - right[index] * sine for index in range(3))
        return forward, rolled_right, rolled_up

    def render(self, width: int, height: int, camera, target, settings: dict,
               focus_points: np.ndarray | None = None) -> float:
        if self.count <= 0:
            return 0.0
        started = time.perf_counter()
        self._make_current()
        width, height = max(1, int(width)), max(1, int(height))
        if self.last_size != (width, height):
            self.glViewport(0, 0, width, height)
        self.glClear(GL_COLOR_BUFFER_BIT)
        forward, right, up = self._basis(camera, target, float(settings["roll"]))
        self._uniform3f("uCamera", camera, cache=False)
        self._uniform3f("uForward", forward, cache=False)
        self._uniform3f("uRight", right, cache=False)
        self._uniform3f("uUp", up, cache=False)
        self._uniform2f("uViewport", width, height)
        self._uniform1f("uTanHalfFov", math.tan(math.radians(float(settings["fov"])) * .5))
        scalar_names = {
            "uViewRange": "viewrange", "uDensityMean": "density_mean",
            "uLogMin": "density_lmin", "uLogMax": "density_lmax",
            "uDeltaCutoff": "delta", "uPointSize": "pointsize",
            "uStructSize": "structsize", "uOpacity": "opacity", "uIso": "iso",
            "uDarkScale": "dark", "uBrightFloor": "floor",
            "uGlowSharpness": "glow_sharpness", "uFarGlow": "far_glow",
            "uBloomStrength": "bloom_strength", "uBloomRadius": "bloom_radius",
            "uBloomThreshold": "bloom_threshold", "uCompression": "compression",
            "uSharpen": "sharpen", "uSharpenRadius": "sharpen_radius",
        }
        for uniform, key in scalar_names.items():
            self._uniform1f(uniform, float(settings.get(key, 0.0)))
        # As in the settled CPU high-detail path, the full resident
        # representative set remains visible. The display sample controls the
        # formal renderer; realtime geometry never becomes sparse while moving.
        self._uniform1f("uSample", 1.0)
        self._uniform1f("uWebParity", 1.0 if bool(settings.get("web_parity", False)) else 0.0)
        self._uniform1f("uGalaxy", 1.0 if bool(settings.get("galaxy_mode", False)) else 0.0)
        galaxy_time = max(0.0, float(settings.get("galaxy_time", 0.0)))
        pattern_speed = float(settings.get("galaxy_pattern_speed", 0.0))
        self._uniform1f("uGalaxyPatternPhase",
                        math.remainder(galaxy_time * pattern_speed, 2.0 * math.pi), cache=False)
        orbit_speed = max(0.0, min(4.0, float(settings.get("galaxy_orbit_speed", 1.0))))
        chunk = int(galaxy_time // 1024.0)
        self._uniform3f("uGalaxyOrbitClock",
                        (math.fmod(galaxy_time, 1024.0), float(chunk % 4096),
                         float(chunk // 4096)), cache=False)
        self._uniform1f("uGalaxyOrbitSpeed", orbit_speed, cache=False)
        self._uniform1f("uGalaxyPerturbN", float(settings.get("galaxy_perturb_n", 0.0)))
        self._uniform1f("uGalaxyPerturbDamping",
                        float(settings.get("galaxy_perturb_damping", 0.0)))
        effective_source = (max(1.0, float(settings.get("source_particle_count", self.count))) *
                            max(.05, min(1.0, float(settings.get("sample", 1.0)))))
        representation_ratio = effective_source / max(1, self.count)
        # The CPU high-detail path adds a compact coverage reconstruction and
        # a screen-composited structure layer. Fold their energy into the GPU
        # splat alpha while keeping the density spine native-resolution sharp.
        energy_gain = max(1.0, min(16.0, 1.8 * representation_ratio ** .55))
        self._uniform1f("uEnergyGain", energy_gain)
        self._uniform1f("uContinuous", 1.0 if settings["continuous"] else 0.0)
        self._uniform2f("uAlphaX", settings["alpha_x1"], settings["alpha_x2"])
        self._uniform4f("uAlphaY", (settings["alpha_y0"], settings["alpha_y1"],
                                    settings["alpha_y2"], settings["alpha_y3"]))
        colors = list(settings["colors"])[:8]
        self._uniform1i("uColorCount", len(colors))
        for index, (position, color) in enumerate(colors):
            self._uniform1f(f"uColorPos[{index}]", position)
            self._uniform3f(f"uColor[{index}]", color)
        focus_key = None if focus_points is None else (id(focus_points), len(focus_points))
        if focus_key != self.focus_data_key:
            focuses = (np.asarray(focus_points, dtype=np.float32).reshape(-1, 3)
                       if focus_points is not None else np.empty((0, 3), dtype=np.float32))
            focuses = np.ascontiguousarray(focuses[np.all(np.isfinite(focuses), axis=1)][:16])
            self._uniform1i("uFocusCount", len(focuses))
            if len(focuses):
                self.glUniform3fv(self._uniform("uFocus[0]"), len(focuses),
                                  focuses.ctypes.data_as(ctypes.POINTER(ctypes.c_float)))
            self.focus_data_key = focus_key
        # Wide luminous volume first, sharp density structure second.  In
        # galaxy mode a multiplicative dust lane is inserted before compact
        # HII knots are composited on top, matching the layered source model.
        self.glBlendFunc(GL_ONE, GL_ONE)
        self._uniform1f("uPass", 1.0, cache=False)
        self.glDrawArrays(GL_POINTS, 0, self.count)
        self.glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA)
        self._uniform1f("uPass", 0.0, cache=False)
        self.glDrawArrays(GL_POINTS, 0, self.count)
        if bool(settings.get("galaxy_mode", False)):
            self.glBlendFunc(GL_ZERO, GL_ONE_MINUS_SRC_ALPHA)
            self._uniform1f("uPass", 2.0, cache=False)
            self.glDrawArrays(GL_POINTS, 0, self.count)
            self.glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA)
            self._uniform1f("uPass", 3.0, cache=False)
            self.glDrawArrays(GL_POINTS, 0, self.count)
        self.gdi32.SwapBuffers(self.hdc)
        self.last_size = (width, height)
        return (time.perf_counter() - started) * 1000.0

    def capture(self) -> Image.Image | None:
        width, height = self.last_size
        if width <= 0 or height <= 0:
            return None
        self._make_current()
        pixels = np.empty((height, width, 3), dtype=np.uint8)
        self.glReadBuffer(GL_FRONT)
        # RGB rows are not necessarily four-byte aligned at arbitrary Tk panel
        # widths.  Default GL_PACK_ALIGNMENT=4 can overrun the NumPy buffer.
        self.glPixelStorei(GL_PACK_ALIGNMENT, 1)
        self.glReadPixels(0, 0, width, height, GL_RGB, GL_UNSIGNED_BYTE,
                          pixels.ctypes.data_as(ctypes.c_void_p))
        return Image.fromarray(np.flipud(pixels).copy(), "RGB")

    def close(self) -> None:
        try:
            self._make_current()
            if getattr(self, "vbo", None) and self.vbo.value:
                self.glDeleteBuffers(1, ctypes.byref(self.vbo))
            if getattr(self, "metadata_vbo", None) and self.metadata_vbo.value:
                self.glDeleteBuffers(1, ctypes.byref(self.metadata_vbo))
            if getattr(self, "orbit_vbo", None) and self.orbit_vbo.value:
                self.glDeleteBuffers(1, ctypes.byref(self.orbit_vbo))
            if getattr(self, "vao", None) and self.vao.value:
                self.glDeleteVertexArrays(1, ctypes.byref(self.vao))
            if getattr(self, "program", 0):
                self.glDeleteProgram(self.program)
            self.gl.wglMakeCurrent(0, 0)
            if getattr(self, "context", None):
                self.gl.wglDeleteContext(self.context)
        except (OSError, GpuPreviewError):
            pass
        finally:
            if getattr(self, "timer_period_active", False):
                try:
                    self.winmm.timeEndPeriod(1)
                except OSError:
                    pass
                self.timer_period_active = False
            try:
                if getattr(self, "hdc", None) and getattr(self, "hwnd", None):
                    self.user32.ReleaseDC(self.hwnd, self.hdc)
                    self.hdc = None
            except OSError:
                pass
