#pragma once
#include <cuda.h>
#include "cuda_splat_kernel.cuh"

struct OptixSplatLaunchParams {
    CUdeviceptr pos;
    CUdeviceptr col;
    CUdeviceptr alpha;
    CUdeviceptr framebuffer;
    CUdeviceptr output;
    unsigned long long launchOffset;
    unsigned long long virtualN;
    int baseN;
    int pass; // 0 = splat, 1 = finalize
    SplatParams splat;
};
