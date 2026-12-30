cmake_minimum_required(VERSION 3.22)
project(neonswarm LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(ROOT ${CMAKE_CURRENT_SOURCE_DIR}/../../../../..)

# Simulation core + shared runtime (same sources the iOS app and host tests use).
file(GLOB CORE_SOURCES ${ROOT}/core/src/*.cpp)
file(GLOB RUNTIME_SOURCES ${ROOT}/runtime/src/*.cpp)

# GLSL → SPIR-V at build time, embedded as byte arrays.
set(GLSLC ${ANDROID_NDK}/shader-tools/${ANDROID_NDK_HOST_SYSTEM_NAME}/glslc)
if(NOT EXISTS ${GLSLC})
    file(GLOB GLSLC_CANDIDATES ${ANDROID_NDK}/shader-tools/*/glslc)
    list(GET GLSLC_CANDIDATES 0 GLSLC)
endif()
set(SHADERS grid.vert grid.frag instances.vert instances.frag blit.vert blit.frag
    instances_aux.vert instances_aux.frag grid_aux.frag fg_prep.comp fg_pack.comp fg_compose.comp
    lights.vert lights.frag grid_lit.frag grid_lit_aux.frag bloom_down.frag bloom_up.frag)
set(SHADER_INCLUDES ${CMAKE_CURRENT_SOURCE_DIR}/shaders/common.glsl ${CMAKE_CURRENT_SOURCE_DIR}/shaders/fg_common.glsl
    ${CMAKE_CURRENT_SOURCE_DIR}/shaders/bloom_common.glsl)
set(SPV_HEADERS)
foreach(S ${SHADERS})
    string(REPLACE "." "_" NAME ${S})
    set(SPV ${CMAKE_CURRENT_BINARY_DIR}/${S}.spv)
    set(HDR ${CMAKE_CURRENT_BINARY_DIR}/spv/${NAME}.h)
    add_custom_command(OUTPUT ${HDR}
        COMMAND ${CMAKE_COMMAND} -E make_directory ${CMAKE_CURRENT_BINARY_DIR}/spv
        COMMAND ${GLSLC} -O --target-env=vulkan1.1 -o ${SPV} ${CMAKE_CURRENT_SOURCE_DIR}/shaders/${S}
        COMMAND ${CMAKE_COMMAND} -DIN=${SPV} -DOUT=${HDR} -DNAME=${NAME} -P ${CMAKE_CURRENT_SOURCE_DIR}/embed.cmake
        DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/shaders/${S} ${SHADER_INCLUDES} ${CMAKE_CURRENT_SOURCE_DIR}/embed.cmake
        COMMENT "glslc ${S}")
    list(APPEND SPV_HEADERS ${HDR})
endforeach()

add_library(neonswarm SHARED
    jni_bridge.cpp engine.cpp vk_renderer.cpp npu_probe.cpp frame_interpolator.cpp fg_sweep.cpp
    ${CORE_SOURCES} ${RUNTIME_SOURCES} ${SPV_HEADERS})
target_include_directories(neonswarm PRIVATE ${ROOT}/core/include ${ROOT}/runtime/include ${CMAKE_CURRENT_BINARY_DIR})
target_compile_options(neonswarm PRIVATE -ffp-contract=off -fno-fast-math -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers)
target_compile_definitions(neonswarm PRIVATE VK_USE_PLATFORM_ANDROID_KHR)
set_source_files_properties(npu_probe.cpp frame_interpolator.cpp fg_sweep.cpp PROPERTIES COMPILE_OPTIONS "-Wno-deprecated-declarations")   # NNAPI is deprecated but still the vendor-neutral NPU path
target_link_libraries(neonswarm android nativewindow log vulkan neuralnetworks)
