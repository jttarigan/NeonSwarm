# Host build of the shared runtime + its test (links the core sources directly).
CXX      ?= clang++
CXXFLAGS ?= -std=c++17 -O2 -ffp-contract=off -Wall -Wextra -Wno-unused-parameter -Iinclude -I../core/include
CORE     := $(wildcard ../core/src/*.cpp)
SRCS     := $(wildcard src/*.cpp)
BUILD    := build

$(BUILD)/runtime_test: $(SRCS) $(CORE) tests/runtime_test.cpp include/neonrt/*.h
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) $(SRCS) $(CORE) tests/runtime_test.cpp -o $@

$(BUILD)/fusion_core_test: src/fusion_core.cpp tests/fusion_core_test.cpp include/neonrt/fusion_core.h
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) src/fusion_core.cpp tests/fusion_core_test.cpp -o $@

test: $(BUILD)/runtime_test $(BUILD)/fusion_core_test
	./$(BUILD)/runtime_test $(BUILD)/results
	./$(BUILD)/fusion_core_test ../models/fg

clean:
	rm -rf $(BUILD)

.PHONY: test clean
