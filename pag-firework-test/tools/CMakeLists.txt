cmake_minimum_required(VERSION 3.13)
project(pag-firework-tools LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

if (APPLE)
    # Prefer official prebuilt macOS universal (arm64 + x86_64) libpag.framework
    set(MACOS_FW_DIR "${CMAKE_CURRENT_SOURCE_DIR}/vendor/macos/libpag.xcframework/macos-arm64_x86_64")
    if (DEFINED LIBPAG_MACOS_FRAMEWORK_DIR)
        set(MACOS_FW_DIR "${LIBPAG_MACOS_FRAMEWORK_DIR}")
    endif ()

    if (EXISTS "${MACOS_FW_DIR}/libpag.framework")
        message(STATUS "Using prebuilt macOS libpag.framework at ${MACOS_FW_DIR}")
        set(LIBPAG_INCLUDE_DIR "${MACOS_FW_DIR}/libpag.framework/Headers")
        include_directories(${LIBPAG_INCLUDE_DIR})

        add_executable(pag_packer pag_packer.cpp)
        target_link_options(pag_packer PRIVATE "-F${MACOS_FW_DIR}" "-framework" "libpag")
        set_target_properties(pag_packer PROPERTIES
            BUILD_RPATH "${MACOS_FW_DIR}"
            INSTALL_RPATH "@executable_path/../vendor/macos/libpag.xcframework/macos-arm64_x86_64"
        )

        add_executable(pag_smoke_verify pag_smoke_verify.cpp)
        target_link_options(pag_smoke_verify PRIVATE "-F${MACOS_FW_DIR}" "-framework" "libpag")
        set_target_properties(pag_smoke_verify PROPERTIES
            BUILD_RPATH "${MACOS_FW_DIR}"
            INSTALL_RPATH "@executable_path/../vendor/macos/libpag.xcframework/macos-arm64_x86_64"
        )
    else ()
        if (NOT DEFINED LIBPAG_ROOT)
            set(LIBPAG_ROOT "$ENV{HOME}/libpag")
        endif ()
        set(LIBPAG_VENDOR_DIR "${LIBPAG_ROOT}/linux/vendor")
        if (CMAKE_SYSTEM_PROCESSOR MATCHES "arm64")
            set(MAC_ARCH "arm64")
        else ()
            set(MAC_ARCH "x64")
        endif ()
        set(LIBPAG_LIB "${LIBPAG_VENDOR_DIR}/libpag/mac/${MAC_ARCH}/libpag.a")
        set(SWIFTSHADER_EGL "${LIBPAG_VENDOR_DIR}/swiftshader/mac/${MAC_ARCH}/libEGL.dylib")
        set(SWIFTSHADER_GLES "${LIBPAG_VENDOR_DIR}/swiftshader/mac/${MAC_ARCH}/libGLESv2.dylib")
        include_directories("${LIBPAG_VENDOR_DIR}/libpag/include")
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
        add_executable(pag_packer pag_packer.cpp)
        target_link_libraries(pag_packer ${LIBPAG_LIB} ${SWIFTSHADER_EGL} ${SWIFTSHADER_GLES} ${PLATFORM_LIBS})
        add_executable(pag_smoke_verify pag_smoke_verify.cpp)
        target_link_libraries(pag_smoke_verify ${LIBPAG_LIB} ${SWIFTSHADER_EGL} ${SWIFTSHADER_GLES} ${PLATFORM_LIBS})
    endif ()
else ()
    if (NOT DEFINED LIBPAG_ROOT)
        set(LIBPAG_ROOT "/home/antigravity/libpag")
    endif ()
    set(LIBPAG_VENDOR_DIR "${LIBPAG_ROOT}/linux/vendor")
    set(LIBPAG_INCLUDE_DIR "${LIBPAG_VENDOR_DIR}/libpag/include")
    set(LIBPAG_LIB "${LIBPAG_VENDOR_DIR}/libpag/linux/x64/libpag.a")
    set(SWIFTSHADER_EGL "${LIBPAG_VENDOR_DIR}/swiftshader/linux/x64/libEGL.so")
    set(SWIFTSHADER_GLES "${LIBPAG_VENDOR_DIR}/swiftshader/linux/x64/libGLESv2.so")

    add_definitions(-DSWIFTSHADER -DGL_GLEXT_PROTOTYPES -DEGL_EGLEXT_PROTOTYPES -D__STDC_FORMAT_MACROS)
    set(CMAKE_CXX_FLAGS "${CMAKE_CXX_FLAGS} -pthread -fPIC")
    set(CMAKE_EXE_LINKER_FLAGS " -no-pie")
    find_package(Threads REQUIRED)
    find_package(ZLIB REQUIRED)
    set(PLATFORM_LIBS ${CMAKE_THREAD_LIBS_INIT} ${ZLIB_LIBRARIES} dl)

    include_directories(${LIBPAG_INCLUDE_DIR})

    add_executable(pag_packer pag_packer.cpp)
    target_link_libraries(pag_packer ${LIBPAG_LIB} ${SWIFTSHADER_EGL} ${SWIFTSHADER_GLES} ${PLATFORM_LIBS})
    set_target_properties(pag_packer PROPERTIES BUILD_RPATH "$ORIGIN;${LIBPAG_VENDOR_DIR}/swiftshader/linux/x64")

    add_executable(pag_smoke_verify pag_smoke_verify.cpp)
    target_link_libraries(pag_smoke_verify ${LIBPAG_LIB} ${SWIFTSHADER_EGL} ${SWIFTSHADER_GLES} ${PLATFORM_LIBS})
    set_target_properties(pag_smoke_verify PROPERTIES BUILD_RPATH "$ORIGIN;${LIBPAG_VENDOR_DIR}/swiftshader/linux/x64")
endif ()
