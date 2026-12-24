cmake_minimum_required(VERSION 3.13)
project(pag-firework-tools LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

if (NOT DEFINED LIBPAG_ROOT)
    set(LIBPAG_ROOT "/home/antigravity/libpag")
endif ()

set(LIBPAG_VENDOR_DIR "${LIBPAG_ROOT}/linux/vendor")
set(LIBPAG_INCLUDE_DIR "${LIBPAG_VENDOR_DIR}/libpag/include")

add_definitions(-DSWIFTSHADER -DGL_GLEXT_PROTOTYPES -DEGL_EGLEXT_PROTOTYPES -D__STDC_FORMAT_MACROS)

if (APPLE)
    set(LIBPAG_LIB "${LIBPAG_VENDOR_DIR}/libpag/mac/x64/libpag.a")
    set(SWIFTSHADER_EGL "${LIBPAG_VENDOR_DIR}/swiftshader/mac/x64/libEGL.dylib")
    set(SWIFTSHADER_GLES "${LIBPAG_VENDOR_DIR}/swiftshader/mac/x64/libGLESv2.dylib")
    find_library(APPLICATION_SERVICES_FRAMEWORK ApplicationServices REQUIRED)
    find_library(QUARTZ_CORE QuartzCore REQUIRED)
    find_library(COCOA Cocoa REQUIRED)
    find_library(FOUNDATION Foundation REQUIRED)
    find_library(VIDEOTOOLBOX VideoToolbox)
    find_library(COMPRESSION_LIBRARIES NAMES compression)
    set(PLATFORM_LIBS
        ${APPLICATION_SERVICES_FRAMEWORK}
        ${QUARTZ_CORE}
        ${COCOA}
        ${FOUNDATION}
        ${VIDEOTOOLBOX}
        ${COMPRESSION_LIBRARIES}
    )
else ()
    set(LIBPAG_LIB "${LIBPAG_VENDOR_DIR}/libpag/linux/x64/libpag.a")
    set(SWIFTSHADER_EGL "${LIBPAG_VENDOR_DIR}/swiftshader/linux/x64/libEGL.so")
    set(SWIFTSHADER_GLES "${LIBPAG_VENDOR_DIR}/swiftshader/linux/x64/libGLESv2.so")
    set(CMAKE_CXX_FLAGS "${CMAKE_CXX_FLAGS} -pthread -fPIC")
    set(CMAKE_EXE_LINKER_FLAGS "${CMAKE_EXE_LINKER_FLAGS} -no-pie")
    find_package(Threads REQUIRED)
    find_package(ZLIB REQUIRED)
    set(PLATFORM_LIBS ${CMAKE_THREAD_LIBS_INIT} ${ZLIB_LIBRARIES} dl)
endif ()

include_directories(${LIBPAG_INCLUDE_DIR})

add_executable(pag_packer pag_packer.cpp)
target_link_libraries(pag_packer ${LIBPAG_LIB} ${SWIFTSHADER_EGL} ${SWIFTSHADER_GLES} ${PLATFORM_LIBS})
set_target_properties(pag_packer PROPERTIES BUILD_RPATH "${LIBPAG_VENDOR_DIR}/swiftshader/linux/x64")

add_executable(pag_smoke_verify pag_smoke_verify.cpp)
target_link_libraries(pag_smoke_verify ${LIBPAG_LIB} ${SWIFTSHADER_EGL} ${SWIFTSHADER_GLES} ${PLATFORM_LIBS})
set_target_properties(pag_smoke_verify PROPERTIES BUILD_RPATH "${LIBPAG_VENDOR_DIR}/swiftshader/linux/x64")
