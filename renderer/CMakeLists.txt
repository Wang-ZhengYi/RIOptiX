cmake_minimum_required(VERSION 3.18)
project(dm3dscatter_win LANGUAGES CXX CUDA)

option(DM_ENABLE_OPTIX "Build the optional NVIDIA OptiX backend" ON)

find_package(CUDAToolkit REQUIRED)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# Default GPU arch: RTX 30xx(86)/RTX 40xx(89). Override with:
#   cmake -DCMAKE_CUDA_ARCHITECTURES=86 ..   (see your GPU compute capability)
if(NOT DEFINED CMAKE_CUDA_ARCHITECTURES)
  set(CMAKE_CUDA_ARCHITECTURES 86 89)
endif()

add_executable(dm3dscatter_win
  src/main.cpp
  src/csv_keyframes.cpp
  src/particles.cpp
  src/renderer.cpp
  src/cuda_splat_kernel.cu
  src/video_writer.cpp
)

target_include_directories(dm3dscatter_win PRIVATE src)
target_link_libraries(dm3dscatter_win PRIVATE CUDA::cudart)

if(DM_ENABLE_OPTIX)
  find_path(OPTIX_INCLUDE_DIR optix.h
    HINTS "${OPTIX_ROOT}" "$ENV{OPTIX_ROOT}" "$ENV{OPTIX_SDK_DIR}"
    PATH_SUFFIXES include)
  if(OPTIX_INCLUDE_DIR)
    # PTX is intentionally used here instead of OptiX IR.  Some driver/toolkit
    # combinations accept optixInit() but reject an .optixir module during
    # optixModuleCreate().  PTX is compiled successfully by the same driver.
    set(OPTIX_IR_DIR "${CMAKE_CURRENT_BINARY_DIR}/generated")
    set(OPTIX_IR "${OPTIX_IR_DIR}/optix_splat.ptx")
    file(MAKE_DIRECTORY "${OPTIX_IR_DIR}")
    add_custom_command(
      OUTPUT "${OPTIX_IR}"
      COMMAND "${CMAKE_CUDA_COMPILER}" --ptx --std=c++17
              -I"${OPTIX_INCLUDE_DIR}" -I"${CMAKE_CURRENT_SOURCE_DIR}/src"
              "$<$<CONFIG:Debug>:-G>"
              -o "${OPTIX_IR}" "${CMAKE_CURRENT_SOURCE_DIR}/src/optix_splat.cu"
      DEPENDS src/optix_splat.cu src/optix_launch_params.h src/cuda_splat_kernel.cuh
      COMMAND_EXPAND_LISTS VERBATIM)
    add_custom_target(dm_optix_ir DEPENDS "${OPTIX_IR}")
    add_dependencies(dm3dscatter_win dm_optix_ir)
    target_sources(dm3dscatter_win PRIVATE src/optix_renderer.cpp)
    target_include_directories(dm3dscatter_win PRIVATE "${OPTIX_INCLUDE_DIR}")
    target_compile_definitions(dm3dscatter_win PRIVATE
      DM_HAS_OPTIX=1 OPTIX_IR_PATH="${OPTIX_IR}")
    target_link_libraries(dm3dscatter_win PRIVATE CUDA::cuda_driver)
    add_custom_command(TARGET dm3dscatter_win POST_BUILD
      COMMAND "${CMAKE_COMMAND}" -E copy_if_different
              "${OPTIX_IR}" "$<TARGET_FILE_DIR:dm3dscatter_win>/optix_splat.ptx"
      COMMENT "Deploying OptiX PTX beside dm3dscatter_win")
    add_executable(dm_optix_smoke tests/optix_smoke.cpp src/optix_renderer.cpp)
    add_dependencies(dm_optix_smoke dm_optix_ir)
    target_include_directories(dm_optix_smoke PRIVATE src "${OPTIX_INCLUDE_DIR}")
    target_compile_definitions(dm_optix_smoke PRIVATE OPTIX_IR_PATH="${OPTIX_IR}")
    target_link_libraries(dm_optix_smoke PRIVATE CUDA::cudart CUDA::cuda_driver)
    add_custom_command(TARGET dm_optix_smoke POST_BUILD
      COMMAND "${CMAKE_COMMAND}" -E copy_if_different
              "${OPTIX_IR}" "$<TARGET_FILE_DIR:dm_optix_smoke>/optix_splat.ptx"
      COMMENT "Deploying OptiX PTX beside dm_optix_smoke")
    message(STATUS "OptiX backend enabled: ${OPTIX_INCLUDE_DIR}")
  else()
    message(STATUS "OptiX SDK not found; CUDA backend only. Set OPTIX_ROOT to the SDK directory.")
  endif()
endif()
