# Host build of the simulation core + tests (macOS/Linux, clang or gcc).
# No -ffast-math and no FMA contraction: bitwise reproducibility across builds
# (-O0 vs -O2, host vs device) matters more than a few cycles.
CXX      ?= clang++
CXXFLAGS ?= -std=c++17 -O2 -ffp-contract=off -Wall -Wextra -Wno-unused-parameter -Iinclude
SRCS     := $(wildcard src/*.cpp)
BUILD    := build

all: $(BUILD)/neon_tests $(BUILD)/neon_headless

$(BUILD)/neon_tests: $(SRCS) tests/determinism_test.cpp src/*.h include/neon/neon_core.h
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) $(SRCS) tests/determinism_test.cpp -o $@

$(BUILD)/neon_headless: $(SRCS) tests/headless_run.cpp src/*.h include/neon/neon_core.h
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) $(SRCS) tests/headless_run.cpp -o $@

test: $(BUILD)/neon_tests
	./$(BUILD)/neon_tests

clean:
	rm -rf $(BUILD)

.PHONY: all test clean
