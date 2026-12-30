cmake_minimum_required(VERSION 3.21)

project("fs-bld" LANGUAGES C)

set(CMAKE_C_STANDARD 17)
set(CMAKE_C_STANDARD_REQUIRED ON)

option(DEV_MODE "Developer mode with extra compilation checks" OFF)

if(NOT DEFINED CMAKE_OSX_DEPLOYMENT_TARGET)
  set(CMAKE_OSX_DEPLOYMENT_TARGET "10.11" CACHE STRING "macOS deployment target")
endif()

include(CheckCCompilerFlag)
function(add_c_flag_if_supported)
  foreach(flagname ${ARGN})
    string(REPLACE "-" "_" TEST_RESULT ${flagname})
    string(REPLACE "=" "_" TEST_RESULT ${TEST_RESULT})
    check_c_compiler_flag(${flagname} HAVE_FLAG_${TEST_RESULT})
    if (HAVE_FLAG_${TEST_RESULT})
      add_compile_options(${flagname})
    endif()
  endforeach()
endfunction()

if(DEV_MODE)
  message(STATUS "Using developer mode")
  set(CMAKE_C_EXTENSIONS OFF)
  add_c_flag_if_supported(-Wall -Wextra -Wpedantic -Wfatal-errors)
endif()

# --- MEDIA-FORGE FORK START: ctest sees the corec parity test ---
include(CTest)
# --- MEDIA-FORGE FORK END ---

add_subdirectory("corec")
add_subdirectory("libebml2")
add_subdirectory("libmatroska2")
add_subdirectory("mkparts")
add_subdirectory("mkclean")
