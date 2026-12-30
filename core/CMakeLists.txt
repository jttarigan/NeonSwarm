# CMake build for the simulation core. Used by the Android NDK (externalNativeBuild)
# and any desktop consumer. The iOS app compiles core/src directly via Xcode.
# NOTE: not yet exercised locally (cmake is not installed on the dev machine);
# the host Makefile is the verified build path today.
cmake_minimum_required(VERSION 3.18)
project(neoncore LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

file(GLOB NEON_CORE_SOURCES ${CMAKE_CURRENT_SOURCE_DIR}/src/*.cpp)
add_library(neoncore STATIC ${NEON_CORE_SOURCES})
target_include_directories(neoncore PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/include)
target_compile_options(neoncore PRIVATE -fno-fast-math -ffp-contract=off -Wall -Wextra)

option(NEON_BUILD_TESTS "Build host tests" ON)
if(NEON_BUILD_TESTS AND NOT ANDROID AND NOT IOS)
    add_executable(neon_tests tests/determinism_test.cpp)
    target_link_libraries(neon_tests neoncore)
    add_executable(neon_headless tests/headless_run.cpp)
    target_link_libraries(neon_headless neoncore)
    enable_testing()
    add_test(NAME determinism COMMAND neon_tests)
endif()
