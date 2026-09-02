#include "cuda_splat_kernel.cuh"

#include <cuda_runtime.h>

// ------------------------------------------------------------------
// device helpers
// ------------------------------------------------------------------
__device__ inline float3 viewMul(const float* m, const float3& p){
    return make_float3(m[0]*p.x + m[4]*p.y + m[8]*p.z  + m[12],
                       m[1]*p.x + m[5]*p.y + m[9]*p.z  + m[13],
                       m[2]*p.x + m[6]*p.y + m[10]*p.z + m[14]);
}
__device__ inline float4 projMul(const float* m, const float3& v){
    float4 r;
    r.x = m[0]*v.x + m[4]*v.y + m[8]*v.z  + m[12];
    r.y = m[1]*v.x + m[5]*v.y + m[9]*v.z  + m[13];
    r.z = m[2]*v.x + m[6]*v.y + m[10]*v.z + m[14];
    r.w = m[3]*v.x + m[7]*v.y + m[11]*v.z + m[15];
    return r;
}
__device__ inline float clamp01(float x){ return fminf(1.f, fmaxf(0.f, x)); }
__device__ inline float smoothstep01(float t){ return t*t*(3.f - 2.f*t); }
__device__ inline float len3(const float3& v){ return sqrtf(v.x*v.x + v.y*v.y + v.z*v.z); }
__device__ inline float3 linearPixel(const float4* fb, int x, int y, const SplatParams& p){
    x = max(0, min(p.W - 1, x)); y = max(0, min(p.H - 1, y));
    const float4 a = fb[(size_t)y * p.W + x];
    // Weighted blended transparency approximates Three.js NormalBlending
    // without sorting millions of particles.  Low-density filaments remain
    // close to additive brightness, while log growth compresses dense nodes
    // so they retain hue instead of becoming a white wall.  This is stable
    // for any draw order and reuses the existing float4 framebuffer.
    const float coverage = 1.f - __expf(-fmaxf(0.f, a.w));
    const float invWeight = a.w > 1e-7f ? 1.f / a.w : 0.f;
    // Web parity uses the coverage-weighted mean that corresponds to the ZIP
    // ShaderMaterial's NormalBlending.  Enhanced desktop mode retains the
    // logarithmic dense-node compression requested for HDR/video output.
    const float compressedWeight = p.webParity ? coverage : log1pf(fmaxf(0.f, a.w));
    return make_float3(a.x*invWeight*compressedWeight + p.bgR*(1.f-coverage),
                       a.y*invWeight*compressedWeight + p.bgG*(1.f-coverage),
                       a.z*invWeight*compressedWeight + p.bgB*(1.f-coverage));
}
__device__ inline float pixelCoverage(const float4* fb, int x, int y, const SplatParams& p){
    x = max(0, min(p.W - 1, x)); y = max(0, min(p.H - 1, y));
    return 1.f - __expf(-fmaxf(0.f, fb[(size_t)y * p.W + x].w));
}
__device__ inline float3 toneMap(float3 c, float compression){
    const float k = fmaxf(.1f, compression);
    const float shoulder = 1.1f*k;
    c.x=fmaxf(0.f,c.x);c.y=fmaxf(0.f,c.y);c.z=fmaxf(0.f,c.z);
    return make_float3(c.x/(c.x+shoulder),c.y/(c.y+shoulder),c.z/(c.z+shoulder));
}
__device__ inline float3 webToneMap(float3 c, float compression){
    const float k=fmaxf(.1f,compression), gain=1.45f;
    return make_float3(gain*(1.f-__expf(-fmaxf(0.f,c.x)/k)),
                       gain*(1.f-__expf(-fmaxf(0.f,c.y)/k)),
                       gain*(1.f-__expf(-fmaxf(0.f,c.z)/k)));
}
__device__ inline float luma(float3 c){ return .2126f*c.x + .7152f*c.y + .0722f*c.z; }

// ------------------------------------------------------------------
// splat kernel: one thread per particle; soft Gaussian (structure) or
// soft ball (discrete) accumulated additively into the framebuffer.
// ------------------------------------------------------------------
__global__ void splatKernel(const float* __restrict__ pos,
                            const float* __restrict__ col,
                            const float* __restrict__ alpha,
                            int baseN, unsigned long long virtualN,
                            SplatParams p, float4* __restrict__ fb){
    const unsigned long long virtualIndex =
        (unsigned long long)blockIdx.x * blockDim.x + threadIdx.x;
    if (virtualIndex >= virtualN) return;

    const int i = (int)(virtualIndex % (unsigned long long)baseN);
    const float baseAlpha = alpha[i];
    if (baseAlpha <= 0.f) return;
    int tile = (int)(virtualIndex / (unsigned long long)baseN);
    const int ix = tile % p.tileX; tile /= p.tileX;
    const int iy = tile % p.tileY; tile /= p.tileY;
    const int iz = tile;
    const float dx = ((float)ix - 0.5f * (float)(p.tileX - 1)) * p.boxSize;
    const float dy = ((float)iy - 0.5f * (float)(p.tileY - 1)) * p.boxSize;
    const float dz = ((float)iz - 0.5f * (float)(p.tileZ - 1)) * p.boxSize;

    const float3 P = make_float3(pos[i*3] + dx, pos[i*3+1] + dy, pos[i*3+2] + dz);
    float3 v = viewMul(p.view, P);                       // view space (camera looks -z)
    float dist = len3(v);
    if (dist > p.viewRange) return;

    float depth = -v.z;                                  // view-space depth
    if (depth < p.nearP || depth > p.farP) return;

    float4 c = projMul(p.proj, v);
    if (c.w <= 1e-6f) return;
    float nx = c.x / c.w, ny = c.y / c.w;
    if (nx < -1.2f || nx > 1.2f || ny < -1.2f || ny > 1.2f) return;   // off-screen margin

    float px = ( nx*0.5f + 0.5f) * p.W;
    float py = (1.f - (ny*0.5f + 0.5f)) * p.H;

    // point size (pixels), matches the web page
    float base  = p.mode ? p.structSize : p.ptSize;
    float maxPx = p.mode ? (p.webParity ? 60.f : 12.f) : 14.f;
    float size  = fminf(fmaxf(base * (p.uSizeRef / depth), 0.5f), maxPx);
    if (p.mode && !p.webParity) size = fminf(maxPx, size * (1.f + .08f*p.farGlow));
    float radius = size * 0.5f;

    // distance dimming: nearer → brighter, farther → dimmer, floored
    float att = clamp01(1.f - dist / p.darkScale);
    att = smoothstep01(att);
    float b = p.brightFloor + (1.f - p.brightFloor) * att;

    float3 rgb = make_float3(col[i*3]*b*p.exposure, col[i*3+1]*b*p.exposure, col[i*3+2]*b*p.exposure);
    // The interactive renderer resolves the nearest periodic image, whereas
    // final video keeps every requested tile.  At long range those tiles lie
    // on the same sight lines and must describe one periodic density field,
    // not multiply its radiance by 5*5*3.  Fade in energy normalisation only
    // as the view opens beyond the near-halo volume so close-up opacity is
    // unchanged and the distant palette stays as dark blue/cyan/white as the
    // realtime viewport.
    const float tileCount = fmaxf(1.f, (float)(p.tileX * p.tileY * p.tileZ));
    const float periodicView = smoothstep01(clamp01((p.viewRange - 300.f) / 570.f));
    const float periodicEnergy = 1.f / (1.f + (tileCount - 1.f) * periodicView);
    float a = baseAlpha * p.opacity * periodicEnergy;

    int x0 = max(0, (int)floorf(px - radius));
    int x1 = min(p.W - 1, (int)ceilf(px + radius));
    int y0 = max(0, (int)floorf(py - radius));
    int y1 = min(p.H - 1, (int)ceilf(py + radius));

    for (int yy = y0; yy <= y1; ++yy) {
        float dyy = ((float)yy + 0.5f - py) / radius;
        for (int xx = x0; xx <= x1; ++xx) {
            float dxx = ((float)xx + 0.5f - px) / radius;
            float d2 = dxx*dxx + dyy*dyy;
            if (d2 > 1.f) continue;
            float w;
            if (p.mode) {                       // structure: wide gaussian tail
                const float sharpness = p.webParity ? 3.5f : fminf(12.f, fmaxf(1.f, p.glowSharpness));
                w = __expf(-sharpness * d2);
            } else {                            // discrete: smoothstep(1.0, 0.25, d)
                float d = sqrtf(d2);
                float t = clamp01((1.f - d) / 0.75f);
                w = smoothstep01(t);
            }
            float aw = a * w;
            size_t idx = (size_t)yy * (size_t)p.W + (size_t)xx;
            atomicAdd(&fb[idx].x, rgb.x * aw);
            atomicAdd(&fb[idx].y, rgb.y * aw);
            atomicAdd(&fb[idx].z, rgb.z * aw);
            atomicAdd(&fb[idx].w, aw);
        }
    }
}

// ------------------------------------------------------------------
// finalize: accumulated float4 → BGRA8 with background blend
// ------------------------------------------------------------------
__global__ void finalizeKernel(const float4* __restrict__ fb,
                               unsigned char* __restrict__ out,
                               int n, SplatParams p){
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= n) return;
    const int x = i % p.W, y = i / p.W;
    float3 center = linearPixel(fb, x, y, p);
    const float distanceGate=smoothstep01(clamp01((p.viewRange-300.f)/90.f));
    const float farSmooth = (p.mode && !p.webParity)
        ? smoothstep01(clamp01((p.farGlow-.45f)/1.05f))*distanceGate : 0.f;
    if (p.mode) {
        // Coverage-aware reconstruction fills only sub-pixel holes surrounded
        // by structure. It removes the foliage-like temporal sparkle caused by
        // sparse LOD particles without blurring real voids or adding a history buffer.
        const int fr = 1;
        const int fx[8] = {-fr,fr,0,0,-fr,fr,-fr,fr};
        const int fy[8] = {0,0,-fr,fr,-fr,-fr,fr,fr};
        float3 fillColor = make_float3(0,0,0); float coverageSum = 0.f;
        #pragma unroll
        for (int q=0; q<8; ++q) {
            const float coverage = pixelCoverage(fb, x+fx[q], y+fy[q], p);
            const float3 neighbor = linearPixel(fb, x+fx[q], y+fy[q], p);
            fillColor.x += neighbor.x*coverage; fillColor.y += neighbor.y*coverage;
            fillColor.z += neighbor.z*coverage; coverageSum += coverage;
        }
        if (coverageSum > 1e-5f) {
            fillColor.x/=coverageSum; fillColor.y/=coverageSum; fillColor.z/=coverageSum;
            const float meanCoverage = coverageSum*.125f;
            const float centerCoverage = pixelCoverage(fb, x, y, p);
            const float surrounded = smoothstep01(clamp01((meanCoverage-.015f)/.16f));
            const float hole = 1.f-smoothstep01(clamp01(centerCoverage/.16f));
            const float baseFill = p.webParity ? .24f : .34f;
            const float fill = fminf(.78f, (baseFill+.16f*clamp01(p.farGlow))*surrounded*hole);
            center.x += fillColor.x*fill; center.y += fillColor.y*fill; center.z += fillColor.z*fill;
            if (!p.webParity && farSmooth > 1e-4f) {
                // Distance-aware spatial denoise. Blend supported neighbours
                // while retaining filament edges, then gently suppress bright
                // single-pixel samples that have no local coverage support.
                const float edgeDelta = fabsf(luma(center)-luma(fillColor));
                const float edgeGuard = 1.f/(1.f+3.5f*edgeDelta);
                const float smoothMix = farSmooth*(.05f+.12f*surrounded)*(.45f+.55f*edgeGuard);
                center.x += (fillColor.x-center.x)*smoothMix;
                center.y += (fillColor.y-center.y)*smoothMix;
                center.z += (fillColor.z-center.z)*smoothMix;
                const float isolation = smoothstep01(clamp01((centerCoverage-meanCoverage-.025f)/.20f));
                const float keep = 1.f-.65f*farSmooth*isolation*(1.f-.45f*surrounded);
                center.x*=keep; center.y*=keep; center.z*=keep;
            }
        }
    }
    // Turn the residual far-view point field into a continuous emissive
    // volume.  This circular Gaussian kernel spreads sub-pixel particles into
    // a compact fog body with a monotonic radial fade; the coverage gates protect halo/filament cores
    // and keep empty voids black.  The later multi-scale bloom supplies the
    // wider halo, so this pass needs no temporal history or extra framebuffer.
    float3 volumeFog = make_float3(0,0,0); float fogCoverage = 0.f; float fogWeight = 0.f;
    if (farSmooth > 1e-4f) {
        const int fogRadius=farSmooth>.65f?3:2;
        const float fogSigma=.85f+.25f*farSmooth;
        const float invTwoSigma2=.5f/(fogSigma*fogSigma);
        #pragma unroll
        for (int oy=-5; oy<=5; ++oy) {
            #pragma unroll
            for (int ox=-5; ox<=5; ++ox) {
                const int d2=ox*ox+oy*oy;
                if(d2>fogRadius*fogRadius) continue;
                const float weight=__expf(-(float)d2*invTwoSigma2);
                const float3 sample = linearPixel(fb,x+ox,y+oy,p);
                volumeFog.x += sample.x*weight; volumeFog.y += sample.y*weight;
                volumeFog.z += sample.z*weight;
                fogCoverage += pixelCoverage(fb,x+ox,y+oy,p)*weight;
                fogWeight += weight;
            }
        }
        const float invFogWeight=1.f/fmaxf(1e-5f,fogWeight);
        volumeFog.x*=invFogWeight; volumeFog.y*=invFogWeight; volumeFog.z*=invFogWeight;
        fogCoverage*=invFogWeight;
        const float centerCoverage = pixelCoverage(fb,x,y,p);
        const float fogSupport = smoothstep01(clamp01((fogCoverage-.003f)/.10f));
        const float coreProtect = smoothstep01(clamp01((centerCoverage-.18f)/.48f));
        const float cloudMix = farSmooth*(.14f+.16f*(1.f-coreProtect))*(.55f+.45f*fogSupport);
        center.x += (volumeFog.x-center.x)*cloudMix;
        center.y += (volumeFog.y-center.y)*cloudMix;
        center.z += (volumeFog.z-center.z)*cloudMix;
    }
    const float bloomRadiusScale=1.f-.35f*farSmooth;
    const int br = max(1, min(8, (int)lrintf(1.f + p.bloomRadius*7.f*bloomRadiusScale)));
    const int dx[8] = {-1,1,0,0,-1,1,-1,1};
    const int dy[8] = {0,0,-1,1,-1,-1,1,1};
    const int radii[3] = {1, max(1,(br+1)/2), br};
    const float radialWeight[3] = {1.f,.62f,.30f};
    float3 bloom = make_float3(0,0,0); float kernelWeight = 0.f;
    const float threshold = clamp01(p.bloomThreshold+(p.webParity?0.f:.10f));
    const float centerGate = smoothstep01(clamp01((luma(center)-threshold)/fmaxf(.02f,1.f-threshold)));
    bloom.x=center.x*centerGate*1.35f; bloom.y=center.y*centerGate*1.35f; bloom.z=center.z*centerGate*1.35f;
    kernelWeight=1.35f;
    #pragma unroll
    for (int ring=0; ring<3; ++ring) {
        #pragma unroll
        for (int q=0; q<8; ++q) {
            const float diagonalScale=1.f-.29289322f*farSmooth;
            const int radialStep=q<4?radii[ring]:max(1,(int)lrintf(diagonalScale*radii[ring]));
            const float3 nbor = linearPixel(fb, x+dx[q]*radialStep, y+dy[q]*radialStep, p);
            const float gate = smoothstep01(clamp01((luma(nbor)-threshold)/fmaxf(.02f,1.f-threshold)));
            const float weight = radialWeight[ring];
            bloom.x += nbor.x*gate*weight; bloom.y += nbor.y*gate*weight;
            bloom.z += nbor.z*gate*weight; kernelWeight += weight;
        }
    }
    bloom.x/=kernelWeight; bloom.y/=kernelWeight; bloom.z/=kernelWeight;
    // At long range, raw thresholded bloom would reveal the individual
    // particles again.  Cross-fade it to the continuous density fog instead.
    const float fogBloomMix=.22f*farSmooth;
    const float fogBloomGain=.72f+.38f*smoothstep01(clamp01(fogCoverage/.07f));
    bloom.x+=(volumeFog.x*fogBloomGain-bloom.x)*fogBloomMix;
    bloom.y+=(volumeFog.y*fogBloomGain-bloom.y)*fogBloomMix;
    bloom.z+=(volumeFog.z*fogBloomGain-bloom.z)*fogBloomMix;
    const float bloomGain = fmaxf(0.f,p.bloomStrength) * (.65f + .55f*p.farGlow);
    const float fogEmission = .07f*farSmooth*smoothstep01(clamp01(fogCoverage/.08f));
    float3 merged = make_float3(center.x+bloom.x*bloomGain+volumeFog.x*fogEmission,
                                center.y+bloom.y*bloomGain+volumeFog.y*fogEmission,
                                center.z+bloom.z*bloomGain+volumeFog.z*fogEmission);
    float3 mapped = p.webParity ? webToneMap(merged,p.highlightCompression) : toneMap(merged,p.highlightCompression);
    if (p.sharpen > 0.f) {
        const int sr=max(1,min(4,(int)lrintf(p.sharpenRadius)));
        float3 blur=make_float3(0,0,0);
        const int sx[4]={-sr,sr,0,0}, sy[4]={0,0,-sr,sr};
        #pragma unroll
        for(int q=0;q<4;++q){ const float3 raw=linearPixel(fb,x+sx[q],y+sy[q],p); const float3 v=p.webParity?webToneMap(raw,p.highlightCompression):toneMap(raw,p.highlightCompression); blur.x+=v.x;blur.y+=v.y;blur.z+=v.z; }
        blur.x*=.25f;blur.y*=.25f;blur.z*=.25f;
        const float detailSharpen=p.webParity?p.sharpen:fmaxf(.55f,p.sharpen);
        const float s=fminf(1.5f,detailSharpen)*(1.f-.35f*farSmooth); mapped.x+=s*(mapped.x-blur.x);mapped.y+=s*(mapped.y-blur.y);mapped.z+=s*(mapped.z-blur.z);
    }
    const float r=clamp01(mapped.x), g=clamp01(mapped.y), b=clamp01(mapped.z);
    unsigned char* px = out + (size_t)i * 4;
    px[0] = (unsigned char)fminf(255.f, b * 255.f);   // BGRA: B
    px[1] = (unsigned char)fminf(255.f, g * 255.f);   // G
    px[2] = (unsigned char)fminf(255.f, r * 255.f);   // R
    px[3] = 255;
}

// ------------------------------------------------------------------
// host launcher
// ------------------------------------------------------------------
void launchSplatFrame(const SplatParams& p,
                      const float* dPos, const float* dCol, const float* dAlpha,
                      int baseN, uint64_t virtualN,
                      float* dFb, unsigned char* dOutBGRA){
    const int W = p.W, H = p.H;
    cudaMemsetAsync(dFb, 0, (size_t)W * (size_t)H * sizeof(float4));
    const int threads = 256;
    int blocks = (int)((virtualN + threads - 1) / threads);
    if (blocks > 0)
        splatKernel<<<blocks, threads, 0>>>(dPos, dCol, dAlpha, baseN,
                                            (unsigned long long)virtualN, p, (float4*)dFb);
    int n = W * H;
    int fblocks = (n + threads - 1) / threads;
    if (fblocks > 0)
        finalizeKernel<<<fblocks, threads, 0>>>((const float4*)dFb, dOutBGRA, n, p);
}
