cmake_minimum_required(VERSION 3.20)
project(tempo CXX)

if(MSVC)
  message(FATAL_ERROR "Tempo uses GCC builtins and flags. Build with GCC (MinGW-w64, w64devkit or MSYS2 on Windows): "
                      "put g++ on PATH, delete the build folder and configure with -DCMAKE_CXX_COMPILER=g++.")
endif()

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

option(TEMPO_NATIVE "Tune for the build machine's CPU" ON)
set(TEMPO_SANITIZE "" CACHE STRING "Sanitizers to build with (GCC/Clang on Linux), e.g. thread or address,undefined")

include(CheckCXXCompilerFlag)
check_cxx_compiler_flag(-march=native TEMPO_HAS_MARCH_NATIVE)
check_cxx_compiler_flag(-mpopcnt TEMPO_HAS_POPCNT) # x86 only
find_package(Threads REQUIRED)

add_library(tempo_core STATIC
  src/bitboard.cpp
  src/position.cpp
  src/search.cpp
  src/eval.cpp
  src/datagen.cpp
  src/nnue.cpp
)
target_compile_options(tempo_core PUBLIC -Wall -Wextra)
target_link_libraries(tempo_core PUBLIC Threads::Threads)
if(TEMPO_NATIVE AND TEMPO_HAS_MARCH_NATIVE)
  target_compile_options(tempo_core PUBLIC -march=native)
elseif(TEMPO_HAS_POPCNT)
  target_compile_options(tempo_core PUBLIC -mpopcnt)
endif()
if(TEMPO_SANITIZE)
  target_compile_options(tempo_core PUBLIC -fsanitize=${TEMPO_SANITIZE} -g)
  target_link_options(tempo_core PUBLIC -fsanitize=${TEMPO_SANITIZE})
endif()

add_executable(tempo src/main.cpp)
target_link_libraries(tempo PRIVATE tempo_core)

add_executable(tempo-tune tools/tune.cpp)
target_link_libraries(tempo-tune PRIVATE tempo_core)

if(MINGW)
  target_link_options(tempo PRIVATE -static)
  target_link_options(tempo-tune PRIVATE -static)
endif()
