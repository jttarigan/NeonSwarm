# Converts a binary file into a C++ header with a uint32_t array (SPIR-V words).
file(READ ${IN} HEX_CONTENT HEX)
string(LENGTH "${HEX_CONTENT}" HEX_LEN)
math(EXPR BYTES "${HEX_LEN} / 2")
# Group into little-endian 32-bit words.
string(REGEX REPLACE "(..)(..)(..)(..)" "0x\\4\\3\\2\\1," WORDS "${HEX_CONTENT}")
file(WRITE ${OUT} "// generated from ${IN}\n#pragma once\n#include <cstdint>\n#include <cstddef>\nstatic const uint32_t ${NAME}_spv[] = {${WORDS}};\nstatic const size_t ${NAME}_spv_size = ${BYTES};\n")
