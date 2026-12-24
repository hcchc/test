#include <pag/file.h>
#include <pag/pag.h>

#include <chrono>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <sstream>
#include <string>
#include <vector>

namespace fs = std::filesystem;

namespace {

bool WriteRaw(const fs::path& path, const std::vector<uint8_t>& buf) {
  std::ofstream ofs(path, std::ios::binary);
  if (!ofs) {
    return false;
  }
  ofs.write(reinterpret_cast<const char*>(buf.data()), static_cast<std::streamsize>(buf.size()));
  return ofs.good();
}

}  // namespace

int main(int argc, char* argv[]) {
  std::string pagPath;
  std::string outDir;
  std::string jsonOutPath;

  for (int i = 1; i < argc; i++) {
    std::string arg = argv[i];
    if (arg == "--pag" && i + 1 < argc) {
      pagPath = argv[++i];
    } else if (arg == "--out-dir" && i + 1 < argc) {
      outDir = argv[++i];
    } else if (arg == "--json-out" && i + 1 < argc) {
      jsonOutPath = argv[++i];
    }
  }

  if (pagPath.empty() || outDir.empty()) {
    std::cerr << "Usage: pag_smoke_verify --pag <in.pag> --out-dir <dir> [--json-out <path>]\n";
    return 1;
  }

  fs::create_directories(outDir);

  auto emitJson = [&](const std::string& content) {
    if (!jsonOutPath.empty()) {
      std::ofstream ofs(jsonOutPath);
      ofs << content;
    } else {
      std::cout << content;
    }
  };

  auto tLoad0 = std::chrono::steady_clock::now();
  auto pagFile = pag::PAGFile::Load(pagPath);
  auto tLoad1 = std::chrono::steady_clock::now();
  double loadMs =
      std::chrono::duration_cast<std::chrono::microseconds>(tLoad1 - tLoad0).count() / 1000.0;

  if (pagFile == nullptr) {
    emitJson("{\n  \"loaded\": false,\n  \"error\": \"PAGFile::Load returned nullptr\"\n}\n");
    return 2;
  }

  int width = pagFile->width();
  int height = pagFile->height();
  float frameRate = pagFile->frameRate();
  int64_t durationUs = pagFile->duration();
  int numLayers = pagFile->numChildren();
  int numImages = pagFile->numImages();
  int numTexts = pagFile->numTexts();
  int numVideos = pagFile->numVideos();
  uint16_t tagLevel = pagFile->tagLevel();

  auto surface = pag::PAGSurface::MakeOffscreen(width, height);
  if (surface == nullptr) {
    emitJson(
        "{\n  \"loaded\": true,\n  \"surface_ok\": false,\n  \"error\": "
        "\"PAGSurface::MakeOffscreen returned nullptr\"\n}\n");
    return 3;
  }

  auto player = std::make_unique<pag::PAGPlayer>();
  player->setSurface(surface);
  player->setComposition(pagFile);

  struct SeekSpec {
    std::string label;
    double progress;
  };
  std::vector<SeekSpec> seeks = {
      {"0pct", 0.0},
      {"50pct", 0.5},
      {"100pct", 1.0},
  };

  size_t rowBytes = static_cast<size_t>(width) * 4;
  std::vector<uint8_t> rgbaBuf(rowBytes * static_cast<size_t>(height));

  std::ostringstream oss;
  oss << "{\n"
      << "  \"loaded\": true,\n"
      << "  \"surface_ok\": true,\n"
      << "  \"load_time_ms\": " << loadMs << ",\n"
      << "  \"width\": " << width << ",\n"
      << "  \"height\": " << height << ",\n"
      << "  \"frame_rate\": " << frameRate << ",\n"
      << "  \"duration_us\": " << durationUs << ",\n"
      << "  \"num_children\": " << numLayers << ",\n"
      << "  \"num_images\": " << numImages << ",\n"
      << "  \"num_texts\": " << numTexts << ",\n"
      << "  \"num_videos\": " << numVideos << ",\n"
      << "  \"tag_level\": " << tagLevel << ",\n"
      << "  \"max_supported_tag_level\": " << pag::PAGFile::MaxSupportedTagLevel() << ",\n"
      << "  \"seeks\": [\n";

  bool allOk = true;
  for (size_t idx = 0; idx < seeks.size(); idx++) {
    const auto& s = seeks[idx];
    auto t0 = std::chrono::steady_clock::now();
    player->setProgress(s.progress);
    bool flushed = player->flush();
    std::fill(rgbaBuf.begin(), rgbaBuf.end(), 0);
    bool readOk = surface->readPixels(pag::ColorType::RGBA_8888, pag::AlphaType::Unpremultiplied,
                                      rgbaBuf.data(), rowBytes);
    auto t1 = std::chrono::steady_clock::now();
    double renderMs =
        std::chrono::duration_cast<std::chrono::microseconds>(t1 - t0).count() / 1000.0;

    fs::path rawPath = fs::path(outDir) / ("render_" + s.label + ".rgba");
    bool wroteOk = readOk && WriteRaw(rawPath, rgbaBuf);
    if (!readOk || !wroteOk) {
      allOk = false;
    }

    size_t nonZeroAlpha = 0;
    uint8_t maxAlpha = 0;
    uint8_t maxRgb = 0;
    for (size_t p = 0; p < rgbaBuf.size(); p += 4) {
      uint8_t r = rgbaBuf[p];
      uint8_t g = rgbaBuf[p + 1];
      uint8_t b = rgbaBuf[p + 2];
      uint8_t a = rgbaBuf[p + 3];
      if (a > 0) {
        nonZeroAlpha++;
        if (a > maxAlpha) maxAlpha = a;
        uint8_t m = std::max(r, std::max(g, b));
        if (m > maxRgb) maxRgb = m;
      }
    }

    oss << "    {\n"
        << "      \"label\": \"" << s.label << "\",\n"
        << "      \"progress\": " << s.progress << ",\n"
        << "      \"current_frame\": " << player->currentFrame() << ",\n"
        << "      \"flush_changed\": " << (flushed ? "true" : "false") << ",\n"
        << "      \"read_pixels_ok\": " << (readOk ? "true" : "false") << ",\n"
        << "      \"render_time_ms\": " << renderMs << ",\n"
        << "      \"non_transparent_pixels\": " << nonZeroAlpha << ",\n"
        << "      \"max_alpha\": " << static_cast<int>(maxAlpha) << ",\n"
        << "      \"max_rgb\": " << static_cast<int>(maxRgb) << ",\n"
        << "      \"raw_rgba_path\": \"" << rawPath.string() << "\"\n"
        << "    }" << (idx + 1 < seeks.size() ? "," : "") << "\n";
  }

  oss << "  ],\n"
      << "  \"all_seeks_ok\": " << (allOk ? "true" : "false") << "\n"
      << "}\n";

  emitJson(oss.str());
  return allOk ? 0 : 4;
}
