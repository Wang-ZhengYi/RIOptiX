#include <optix.h>
#include <cuda_runtime.h>
#include "optix_launch_params.h"

extern "C" {
__constant__ OptixSplatLaunchParams params;
}

static __forceinline__ __device__ float3 viewMul(const float* m, const float3& p) {
    return make_float3(m[0]*p.x + m[4]*p.y + m[8]*p.z + m[12],
                       m[1]*p.x + m[5]*p.y + m[9]*p.z + m[13],
                       m[2]*p.x + m[6]*p.y + m[10]*p.z + m[14]);
}
static __forceinline__ __device__ float4 projMul(const float* m, const float3& v) {
    return make_float4(m[0]*v.x + m[4]*v.y + m[8]*v.z + m[12],
                       m[1]*v.x + m[5]*v.y + m[9]*v.z + m[13],
                       m[2]*v.x + m[6]*v.y + m[10]*v.z + m[14],
                       m[3]*v.x + m[7]*v.y + m[11]*v.z + m[15]);
}
static __forceinline__ __device__ float clamp01(float x) { return fminf(1.f, fmaxf(0.f, x)); }
static __forceinline__ __device__ float smooth01(float t) { return t*t*(3.f-2.f*t); }
static __forceinline__ __device__ float3 linearPixel(const float4* fb, int x, int y, const SplatParams& p) {
    x=max(0,min(p.W-1,x)); y=max(0,min(p.H-1,y)); const float4 a=fb[(size_t)y*p.W+x];
    // Order-independent approximation of the web renderer's NormalBlending.
    // Log weight keeps faint filaments bright, compresses dense overlaps, and
    // needs no extra framebuffer.
    const float coverage=1.f-__expf(-fmaxf(0.f,a.w));
    const float invWeight=a.w>1e-7f?1.f/a.w:0.f;
    const float compressedWeight=p.webParity?coverage:log1pf(fmaxf(0.f,a.w));
    return make_float3(a.x*invWeight*compressedWeight+p.bgR*(1.f-coverage),
                       a.y*invWeight*compressedWeight+p.bgG*(1.f-coverage),
                       a.z*invWeight*compressedWeight+p.bgB*(1.f-coverage));
}
static __forceinline__ __device__ float pixelCoverage(const float4* fb,int x,int y,const SplatParams& p){x=max(0,min(p.W-1,x));y=max(0,min(p.H-1,y));return 1.f-__expf(-fmaxf(0.f,fb[(size_t)y*p.W+x].w));}
static __forceinline__ __device__ float3 toneMap(float3 c,float compression) {
    const float k=1.1f*fmaxf(.1f,compression);c.x=fmaxf(0.f,c.x);c.y=fmaxf(0.f,c.y);c.z=fmaxf(0.f,c.z);return make_float3(c.x/(c.x+k),c.y/(c.y+k),c.z/(c.z+k));
}
static __forceinline__ __device__ float3 webToneMap(float3 c,float compression){const float k=fmaxf(.1f,compression),gain=1.45f;return make_float3(gain*(1.f-__expf(-fmaxf(0.f,c.x)/k)),gain*(1.f-__expf(-fmaxf(0.f,c.y)/k)),gain*(1.f-__expf(-fmaxf(0.f,c.z)/k)));}
static __forceinline__ __device__ float luma(float3 c){return .2126f*c.x+.7152f*c.y+.0722f*c.z;}

extern "C" __global__ void __raygen__splat() {
    const unsigned long long index = params.launchOffset + optixGetLaunchIndex().x;
    const SplatParams& p = params.splat;
    if (params.pass == 1) {
        const unsigned long long pixels = (unsigned long long)p.W * p.H;
        if (index >= pixels) return;
        const int x=(int)(index%(unsigned long long)p.W), y=(int)(index/(unsigned long long)p.W);
        const float4* fb=reinterpret_cast<const float4*>(params.framebuffer);
        float3 center=linearPixel(fb,x,y,p);
        const float distanceGate=smooth01(clamp01((p.viewRange-300.f)/90.f));
        const float farSmooth=(p.mode&&!p.webParity)?smooth01(clamp01((p.farGlow-.45f)/1.05f))*distanceGate:0.f;
        if(p.mode){const int fr=1;const int fx[8]={-fr,fr,0,0,-fr,fr,-fr,fr},fy[8]={0,0,-fr,fr,-fr,-fr,fr,fr};float3 fill=make_float3(0,0,0);float cs=0.f;
          #pragma unroll
          for(int q=0;q<8;++q){const float cv=pixelCoverage(fb,x+fx[q],y+fy[q],p);const float3 n=linearPixel(fb,x+fx[q],y+fy[q],p);fill.x+=n.x*cv;fill.y+=n.y*cv;fill.z+=n.z*cv;cs+=cv;}
          if(cs>1e-5f){fill.x/=cs;fill.y/=cs;fill.z/=cs;const float meanCoverage=cs*.125f;const float centerCoverage=pixelCoverage(fb,x,y,p);const float surrounded=smooth01(clamp01((meanCoverage-.015f)/.16f));const float hole=1.f-smooth01(clamp01(centerCoverage/.16f));const float amount=fminf(.78f,((p.webParity?.24f:.34f)+.16f*clamp01(p.farGlow))*surrounded*hole);center.x+=fill.x*amount;center.y+=fill.y*amount;center.z+=fill.z*amount;
            if(!p.webParity&&farSmooth>1e-4f){const float edgeDelta=fabsf(luma(center)-luma(fill));const float edgeGuard=1.f/(1.f+3.5f*edgeDelta);const float smoothMix=farSmooth*(.05f+.12f*surrounded)*(.45f+.55f*edgeGuard);center.x+=(fill.x-center.x)*smoothMix;center.y+=(fill.y-center.y)*smoothMix;center.z+=(fill.z-center.z)*smoothMix;const float isolation=smooth01(clamp01((centerCoverage-meanCoverage-.025f)/.20f));const float keep=1.f-.65f*farSmooth*isolation*(1.f-.45f*surrounded);center.x*=keep;center.y*=keep;center.z*=keep;}}}
        float3 volumeFog=make_float3(0,0,0);float fogCoverage=0.f;float fogWeight=0.f;
        if(farSmooth>1e-4f){
          const int fogRadius=farSmooth>.65f?3:2;const float fogSigma=.85f+.25f*farSmooth;const float invTwoSigma2=.5f/(fogSigma*fogSigma);
          #pragma unroll
          for(int oy=-5;oy<=5;++oy){
            #pragma unroll
            for(int ox=-5;ox<=5;++ox){const int d2=ox*ox+oy*oy;if(d2>fogRadius*fogRadius)continue;const float weight=__expf(-(float)d2*invTwoSigma2);const float3 sample=linearPixel(fb,x+ox,y+oy,p);volumeFog.x+=sample.x*weight;volumeFog.y+=sample.y*weight;volumeFog.z+=sample.z*weight;fogCoverage+=pixelCoverage(fb,x+ox,y+oy,p)*weight;fogWeight+=weight;}}
          const float invFogWeight=1.f/fmaxf(1e-5f,fogWeight);volumeFog.x*=invFogWeight;volumeFog.y*=invFogWeight;volumeFog.z*=invFogWeight;fogCoverage*=invFogWeight;const float centerCoverage=pixelCoverage(fb,x,y,p);const float fogSupport=smooth01(clamp01((fogCoverage-.003f)/.10f));const float coreProtect=smooth01(clamp01((centerCoverage-.18f)/.48f));const float cloudMix=farSmooth*(.14f+.16f*(1.f-coreProtect))*(.55f+.45f*fogSupport);center.x+=(volumeFog.x-center.x)*cloudMix;center.y+=(volumeFog.y-center.y)*cloudMix;center.z+=(volumeFog.z-center.z)*cloudMix;}
        const float bloomRadiusScale=1.f-.35f*farSmooth;const int br=max(1,min(8,(int)lrintf(1.f+p.bloomRadius*7.f*bloomRadiusScale)));
        const int dx[8]={-1,1,0,0,-1,1,-1,1},dy[8]={0,0,-1,1,-1,-1,1,1};const int radii[3]={1,max(1,(br+1)/2),br};const float rw[3]={1.f,.62f,.30f};
        float3 bloom=make_float3(0,0,0);const float threshold=clamp01(p.bloomThreshold+(p.webParity?0.f:.10f));const float cg=smooth01(clamp01((luma(center)-threshold)/fmaxf(.02f,1.f-threshold)));bloom.x=center.x*cg*1.35f;bloom.y=center.y*cg*1.35f;bloom.z=center.z*cg*1.35f;float kw=1.35f;
        #pragma unroll
        for(int ring=0;ring<3;++ring){
          #pragma unroll
          for(int q=0;q<8;++q){const float diagonalScale=1.f-.29289322f*farSmooth;const int radialStep=q<4?radii[ring]:max(1,(int)lrintf(diagonalScale*radii[ring]));const float3 n=linearPixel(fb,x+dx[q]*radialStep,y+dy[q]*radialStep,p);const float gate=smooth01(clamp01((luma(n)-threshold)/fmaxf(.02f,1.f-threshold)));const float weight=rw[ring];bloom.x+=n.x*gate*weight;bloom.y+=n.y*gate*weight;bloom.z+=n.z*gate*weight;kw+=weight;}}
        bloom.x/=kw;bloom.y/=kw;bloom.z/=kw;const float fogBloomMix=.22f*farSmooth;const float fogBloomGain=.72f+.38f*smooth01(clamp01(fogCoverage/.07f));bloom.x+=(volumeFog.x*fogBloomGain-bloom.x)*fogBloomMix;bloom.y+=(volumeFog.y*fogBloomGain-bloom.y)*fogBloomMix;bloom.z+=(volumeFog.z*fogBloomGain-bloom.z)*fogBloomMix;
        const float bg=fmaxf(0.f,p.bloomStrength)*(.65f+.55f*p.farGlow);const float fogEmission=.07f*farSmooth*smooth01(clamp01(fogCoverage/.08f));
        const float3 merged=make_float3(center.x+bloom.x*bg+volumeFog.x*fogEmission,center.y+bloom.y*bg+volumeFog.y*fogEmission,center.z+bloom.z*bg+volumeFog.z*fogEmission);float3 mapped=p.webParity?webToneMap(merged,p.highlightCompression):toneMap(merged,p.highlightCompression);
        if(p.sharpen>0.f){const int sr=max(1,min(4,(int)lrintf(p.sharpenRadius)));const int sx[4]={-sr,sr,0,0},sy[4]={0,0,-sr,sr};float3 blur=make_float3(0,0,0);
          #pragma unroll
          for(int q=0;q<4;++q){const float3 raw=linearPixel(fb,x+sx[q],y+sy[q],p);const float3 v=p.webParity?webToneMap(raw,p.highlightCompression):toneMap(raw,p.highlightCompression);blur.x+=v.x;blur.y+=v.y;blur.z+=v.z;}blur.x*=.25f;blur.y*=.25f;blur.z*=.25f;const float detailSharpen=p.webParity?p.sharpen:fmaxf(.55f,p.sharpen);const float s=fminf(1.5f,detailSharpen)*(1.f-.35f*farSmooth);mapped.x+=s*(mapped.x-blur.x);mapped.y+=s*(mapped.y-blur.y);mapped.z+=s*(mapped.z-blur.z);}
        const float r=clamp01(mapped.x),g=clamp01(mapped.y),b=clamp01(mapped.z);
        unsigned char* px = reinterpret_cast<unsigned char*>(params.output) + index*4;
        px[0] = (unsigned char)fminf(255.f, b*255.f);
        px[1] = (unsigned char)fminf(255.f, g*255.f);
        px[2] = (unsigned char)fminf(255.f, r*255.f);
        px[3] = 255;
        return;
    }
    if (index >= params.virtualN) return;
    const int i = (int)(index % (unsigned long long)params.baseN);
    int tile = (int)(index / (unsigned long long)params.baseN);
    const int ix = tile % p.tileX; tile /= p.tileX;
    const int iy = tile % p.tileY; tile /= p.tileY;
    const int iz = tile;
    const float* pos = reinterpret_cast<const float*>(params.pos);
    const float* col = reinterpret_cast<const float*>(params.col);
    const float* alpha = reinterpret_cast<const float*>(params.alpha);
    const float baseAlpha = alpha[i];
    if (baseAlpha <= 0.f) return;
    const float3 P = make_float3(pos[i*3] + ((float)ix-.5f*(float)(p.tileX-1))*p.boxSize,
                                 pos[i*3+1] + ((float)iy-.5f*(float)(p.tileY-1))*p.boxSize,
                                 pos[i*3+2] + ((float)iz-.5f*(float)(p.tileZ-1))*p.boxSize);
    const float3 v = viewMul(p.view, P);
    const float dist = sqrtf(v.x*v.x + v.y*v.y + v.z*v.z);
    const float depth = -v.z;
    if (dist > p.viewRange || depth < p.nearP || depth > p.farP) return;
    const float4 c = projMul(p.proj, v);
    if (c.w <= 1e-6f) return;
    const float nx = c.x/c.w, ny = c.y/c.w;
    if (nx < -1.2f || nx > 1.2f || ny < -1.2f || ny > 1.2f) return;
    const float px = (nx*.5f+.5f)*p.W, py = (1.f-(ny*.5f+.5f))*p.H;
    const float base = p.mode ? p.structSize : p.ptSize;
    const float maxPx=p.mode?(p.webParity?60.f:12.f):14.f;
    float size = fminf(fmaxf(base*(p.uSizeRef/depth), .5f), maxPx);
    if(p.mode&&!p.webParity) size=fminf(maxPx,size*(1.f+.08f*p.farGlow));
    const float radius = size*.5f;
    float att = smooth01(clamp01(1.f-dist/p.darkScale));
    const float bright = p.brightFloor + (1.f-p.brightFloor)*att;
    const float3 rgb = make_float3(col[i*3]*bright*p.exposure,
                                   col[i*3+1]*bright*p.exposure,
                                   col[i*3+2]*bright*p.exposure);
    // Keep 5x5x3 periodic geometry without treating its 75 copies as 75 light
    // sources.  This mirrors the nearest-periodic realtime preview at long
    // range while leaving the close halo's opacity untouched.
    const float tileCount = fmaxf(1.f, (float)(p.tileX*p.tileY*p.tileZ));
    const float periodicView = smooth01(clamp01((p.viewRange-300.f)/570.f));
    const float periodicEnergy = 1.f/(1.f+(tileCount-1.f)*periodicView);
    const float a = baseAlpha*p.opacity*periodicEnergy;
    float4* fb = reinterpret_cast<float4*>(params.framebuffer);
    const int x0=max(0,(int)floorf(px-radius)), x1=min(p.W-1,(int)ceilf(px+radius));
    const int y0=max(0,(int)floorf(py-radius)), y1=min(p.H-1,(int)ceilf(py+radius));
    for (int y=y0; y<=y1; ++y) for (int x=x0; x<=x1; ++x) {
        const float dx=(x+.5f-px)/radius, dy=(y+.5f-py)/radius, d2=dx*dx+dy*dy;
        if (d2>1.f) continue;
        const float sharpness=p.webParity?3.5f:fminf(12.f,fmaxf(1.f,p.glowSharpness));
        const float w = p.mode ? __expf(-sharpness*d2) : smooth01(clamp01((1.f-sqrtf(d2))/.75f));
        const float aw=a*w; const size_t j=(size_t)y*p.W+x;
        atomicAdd(&fb[j].x,rgb.x*aw); atomicAdd(&fb[j].y,rgb.y*aw);
        atomicAdd(&fb[j].z,rgb.z*aw); atomicAdd(&fb[j].w,aw);
    }
}
