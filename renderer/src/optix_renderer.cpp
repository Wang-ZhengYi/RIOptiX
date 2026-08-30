#include "optix_renderer.h"
#include <algorithm>
#include <climits>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <sstream>
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#endif
#include <cuda_runtime.h>
#include <optix.h>
#include <optix_function_table_definition.h>
#include <optix_stubs.h>
#include "cuda_splat_kernel.cuh"
#include "optix_launch_params.h"
#include "frame_overlays.h"

struct OptixRenderer::Impl {
    OptixDeviceContext context = nullptr;
    OptixModule module = nullptr;
    OptixProgramGroup raygen = nullptr;
    OptixProgramGroup miss = nullptr;
    OptixPipeline pipeline = nullptr;
    OptixShaderBindingTable sbt{};
    CUdeviceptr sbtRecord = 0;
    CUdeviceptr missRecord = 0;
    CUdeviceptr launchParams = 0;
};
namespace {
struct __align__(OPTIX_SBT_RECORD_ALIGNMENT) RaygenRecord { char header[OPTIX_SBT_RECORD_HEADER_SIZE]; };
void contextLog(unsigned int level, const char* tag, const char* message, void*) {
    std::fprintf(stderr, "[optix:%u:%s] %s\n", level, tag, message);
}
std::filesystem::path executableDirectory() {
#ifdef _WIN32
    std::wstring buffer(32768, L'\0');
    const DWORD size = GetModuleFileNameW(nullptr, buffer.data(), static_cast<DWORD>(buffer.size()));
    if (size > 0 && size < buffer.size()) {
        buffer.resize(size);
        return std::filesystem::path(buffer).parent_path();
    }
#endif
    return {};
}
std::filesystem::path resolveOptixIrPath() {
    const auto exeDir = executableDirectory();
    if (!exeDir.empty()) {
        const auto deployed = exeDir / "optix_splat.ptx";
        if (std::filesystem::is_regular_file(deployed)) return deployed;
    }
    const std::filesystem::path buildPath(OPTIX_IR_PATH);
    if (std::filesystem::is_regular_file(buildPath)) return buildPath;
    return exeDir.empty() ? buildPath : exeDir / "optix_splat.ptx";
}
std::string loadBinary(const std::filesystem::path& path) {
    std::ifstream in(path, std::ios::binary);
    return in ? std::string(std::istreambuf_iterator<char>(in), {}) : std::string();
}
}

#define CUDA_OK(call) do { cudaError_t e=(call); if(e!=cudaSuccess){err_=cudaGetErrorString(e); shutdown(); return false;} } while(0)
#define OPTIX_OK(call) do { OptixResult e=(call); if(e!=OPTIX_SUCCESS){err_=optixGetErrorString(e); shutdown(); return false;} } while(0)

bool OptixRenderer::init(int device, int width, int height, const ParticleSet& ps) {
    shutdown(); err_.clear(); W_=width; H_=height; baseN_=ps.baseCount(); virtualN_=ps.virtualCount();
    tileX_=ps.tileX; tileY_=ps.tileY; tileZ_=ps.tileZ; boxSize_=ps.boxSize;
    if (!baseN_ || W_<=0 || H_<=0 || baseN_>(size_t)INT_MAX) {
        err_="invalid dimensions"; return false;
    }
    CUDA_OK(cudaSetDevice(device)); CUDA_OK(cudaFree(0));
    OPTIX_OK(optixInit());
    impl_=new Impl;
    OptixDeviceContextOptions ctx{}; ctx.logCallbackFunction=contextLog; ctx.logCallbackLevel=2;
    OPTIX_OK(optixDeviceContextCreate(0,&ctx,&impl_->context));
    const auto irPath=resolveOptixIrPath();
    const std::string code=loadBinary(irPath);
    if(code.empty()){err_=std::string("cannot read OptiX PTX: ")+irPath.string(); shutdown(); return false;}
    OptixModuleCompileOptions mo{}; mo.optLevel=OPTIX_COMPILE_OPTIMIZATION_DEFAULT; mo.debugLevel=OPTIX_COMPILE_DEBUG_LEVEL_MINIMAL;
    OptixPipelineCompileOptions po{}; po.traversableGraphFlags=OPTIX_TRAVERSABLE_GRAPH_FLAG_ALLOW_SINGLE_GAS;
    po.numPayloadValues=2; po.numAttributeValues=2; po.pipelineLaunchParamsVariableName="params";
    po.pipelineLaunchParamsSizeInBytes=sizeof(OptixSplatLaunchParams);
    po.usesPrimitiveTypeFlags=OPTIX_PRIMITIVE_TYPE_FLAGS_CUSTOM;
    char log[4096]{}; size_t logSize=sizeof(log);
    OptixResult moduleResult = optixModuleCreate(impl_->context,&mo,&po,code.data(),code.size(),log,&logSize,&impl_->module);
    if (moduleResult != OPTIX_SUCCESS) {
        if (logSize > 1) std::fprintf(stderr, "[optix:module] %.*s\n", (int)logSize, log);
        err_ = std::string("optixModuleCreate: ") + optixGetErrorString(moduleResult);
        shutdown();
        return false;
    }
    OptixProgramGroupDesc pg{}; pg.kind=OPTIX_PROGRAM_GROUP_KIND_RAYGEN; pg.raygen.module=impl_->module; pg.raygen.entryFunctionName="__raygen__splat";
    OptixProgramGroupOptions pgo{}; logSize=sizeof(log);
    OPTIX_OK(optixProgramGroupCreate(impl_->context,&pg,1,&pgo,log,&logSize,&impl_->raygen));
    OptixProgramGroupDesc missDesc{}; missDesc.kind=OPTIX_PROGRAM_GROUP_KIND_MISS;
    logSize=sizeof(log);
    OPTIX_OK(optixProgramGroupCreate(impl_->context,&missDesc,1,&pgo,log,&logSize,&impl_->miss));
    OptixPipelineLinkOptions link{}; link.maxTraceDepth=1; logSize=sizeof(log);
    OptixProgramGroup groups[] = {impl_->raygen, impl_->miss};
    OPTIX_OK(optixPipelineCreate(impl_->context,&po,&link,groups,2,log,&logSize,&impl_->pipeline));
    OPTIX_OK(optixPipelineSetStackSize(impl_->pipeline,0,0,0,1));
    RaygenRecord record{}; OPTIX_OK(optixSbtRecordPackHeader(impl_->raygen,&record));
    CUDA_OK(cudaMalloc(reinterpret_cast<void**>(&impl_->sbtRecord),sizeof(record)));
    CUDA_OK(cudaMemcpy(reinterpret_cast<void*>(impl_->sbtRecord),&record,sizeof(record),cudaMemcpyHostToDevice));
    impl_->sbt.raygenRecord=impl_->sbtRecord;
    RaygenRecord missRecord{}; OPTIX_OK(optixSbtRecordPackHeader(impl_->miss,&missRecord));
    CUDA_OK(cudaMalloc(reinterpret_cast<void**>(&impl_->missRecord),sizeof(missRecord)));
    CUDA_OK(cudaMemcpy(reinterpret_cast<void*>(impl_->missRecord),&missRecord,sizeof(missRecord),cudaMemcpyHostToDevice));
    impl_->sbt.missRecordBase=impl_->missRecord;
    impl_->sbt.missRecordStrideInBytes=sizeof(missRecord);
    impl_->sbt.missRecordCount=1;
    CUDA_OK(cudaMalloc(reinterpret_cast<void**>(&impl_->launchParams),sizeof(OptixSplatLaunchParams)));
    CUDA_OK(cudaMalloc(&dPos_,sizeof(float)*3*baseN_)); CUDA_OK(cudaMalloc(&dCol_,sizeof(float)*3*baseN_));
    CUDA_OK(cudaMalloc(&dAlpha_,sizeof(float)*baseN_)); CUDA_OK(cudaMalloc(&dFb_,sizeof(float4)*(size_t)W_*H_));
    CUDA_OK(cudaMalloc(&dOut_,(size_t)W_*H_*4));
    CUDA_OK(cudaMemcpy(dPos_,ps.pos.data(),sizeof(Vec3)*baseN_,cudaMemcpyHostToDevice));
    CUDA_OK(cudaMemcpy(dCol_,ps.color.data(),sizeof(RGBf)*baseN_,cudaMemcpyHostToDevice));
    CUDA_OK(cudaMemcpy(dAlpha_,ps.alpha.data(),sizeof(float)*baseN_,cudaMemcpyHostToDevice));
    hostOut_.resize((size_t)W_*H_*4); ok_=true; return true;
}
void OptixRenderer::shutdown() {
    if(dPos_)cudaFree(dPos_); if(dCol_)cudaFree(dCol_); if(dAlpha_)cudaFree(dAlpha_); if(dFb_)cudaFree(dFb_); if(dOut_)cudaFree(dOut_);
    dPos_=dCol_=dAlpha_=dFb_=nullptr; dOut_=nullptr;
    if(impl_){if(impl_->launchParams)cudaFree((void*)impl_->launchParams); if(impl_->sbtRecord)cudaFree((void*)impl_->sbtRecord); if(impl_->missRecord)cudaFree((void*)impl_->missRecord);
      if(impl_->pipeline)optixPipelineDestroy(impl_->pipeline); if(impl_->miss)optixProgramGroupDestroy(impl_->miss); if(impl_->raygen)optixProgramGroupDestroy(impl_->raygen);
      if(impl_->module)optixModuleDestroy(impl_->module); if(impl_->context)optixDeviceContextDestroy(impl_->context); delete impl_; impl_=nullptr;}
    ok_=false;
}
void OptixRenderer::beginChunk(){std::printf("[mem][optix] chunk start: free VRAM = %.1f MB\n",(double)gpuFreeBytes()/1048576.0);}
void OptixRenderer::endChunk(){cudaDeviceSynchronize(); std::printf("[mem][optix] chunk end: free VRAM = %.1f MB\n",(double)gpuFreeBytes()/1048576.0);}
bool OptixRenderer::renderFrame(const CameraState& cam,const RenderParams& rp,uint8_t* out) {
    if(!ok_){err_="renderer not initialized";return false;} OptixSplatLaunchParams lp{};
    lp.pos=(CUdeviceptr)dPos_; lp.col=(CUdeviceptr)dCol_; lp.alpha=(CUdeviceptr)dAlpha_; lp.framebuffer=(CUdeviceptr)dFb_; lp.output=(CUdeviceptr)dOut_; lp.baseN=(int)baseN_; lp.virtualN=virtualN_;
    Vec3 target=cam.hasLookAt?cam.target:Vec3(cam.pos.x,cam.pos.y,cam.pos.z-1.f); Mat4 view=lookAtView(cam.pos,target,cam.roll); Mat4 proj=perspectiveHFov(cam.hFov,(float)W_/H_,rp.nearP,rp.farP);
    for(int i=0;i<16;++i){lp.splat.view[i]=view.m[i];lp.splat.proj[i]=proj.m[i];}
    auto& p=lp.splat; p.W=W_;p.H=H_;p.uSizeRef=rp.uSizeRef;p.darkScale=rp.darkScale;p.brightFloor=rp.brightFloor;p.opacity=rp.opacity;p.exposure=cam.exposure;p.viewRange=rp.viewRange;p.ptSize=rp.ptSize;p.structSize=rp.structSize;
    p.glowSharpness=rp.glowSharpness;const float cameraDistance=lenV(target-cam.pos);const float farT=std::clamp((cameraDistance-boxSize_*.35f)/std::max(1.f,boxSize_*1.5f),0.f,1.f);p.farGlow=rp.farGlow*farT*farT*(3.f-2.f*farT);
    p.bloomStrength=rp.bloomStrength;p.bloomRadius=rp.bloomRadius;p.bloomThreshold=rp.bloomThreshold;p.highlightCompression=rp.highlightCompression;p.sharpen=rp.sharpen;p.sharpenRadius=rp.sharpenRadius;
    p.webParity=rp.webParity?1:0;p.mode=rp.mode;p.tileX=tileX_;p.tileY=tileY_;p.tileZ=tileZ_;p.boxSize=boxSize_;p.nearP=rp.nearP;p.farP=rp.farP;p.bgR=rp.bgR;p.bgG=rp.bgG;p.bgB=rp.bgB;
    CUDA_OK(cudaMemset(dFb_,0,sizeof(float4)*(size_t)W_*H_));
    // OptiX limits a single launch dimension well below the uint32 range on
    // current drivers.  Full path-cache sampling with 5x5x3 virtual tiling can
    // exceed that limit, so accumulate the same virtual index space in ordered
    // batches without duplicating particle memory or changing the image.
    constexpr unsigned long long kMaxLaunchWidth = 1ull << 29;
    for (unsigned long long offset=0; offset<virtualN_; offset+=kMaxLaunchWidth) {
        lp.launchOffset=offset;
        const unsigned int count=(unsigned int)std::min(kMaxLaunchWidth,virtualN_-offset);
        CUDA_OK(cudaMemcpy((void*)impl_->launchParams,&lp,sizeof(lp),cudaMemcpyHostToDevice));
        OPTIX_OK(optixLaunch(impl_->pipeline,0,impl_->launchParams,sizeof(lp),&impl_->sbt,count,1,1));
    }
    lp.pass=1; lp.launchOffset=0; CUDA_OK(cudaMemcpy((void*)impl_->launchParams,&lp,sizeof(lp),cudaMemcpyHostToDevice));
    OPTIX_OK(optixLaunch(impl_->pipeline,0,impl_->launchParams,sizeof(lp),&impl_->sbt,(unsigned int)((size_t)W_*H_),1,1));
    CUDA_OK(cudaMemcpy(hostOut_.data(),dOut_,hostOut_.size(),cudaMemcpyDeviceToHost));frame_overlays::apply(hostOut_.data(),W_,H_,view,proj,rp,boxSize_);std::memcpy(out,hostOut_.data(),hostOut_.size()); return true;
}
size_t OptixRenderer::gpuFreeBytes()const{size_t f=0,t=0;cudaMemGetInfo(&f,&t);return f;}
