#include <pag/file.h>
#include <pag/pag.h>

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <sstream>
#include <string>
#include <vector>

namespace fs = std::filesystem;

namespace {

std::unique_ptr<pag::ByteData> ReadFileToByteData(const fs::path& path) {
  std::ifstream ifs(path, std::ios::binary | std::ios::ate);
  if (!ifs) {
    return nullptr;
  }
  auto size = ifs.tellg();
  if (size <= 0) {
    return nullptr;
  }
  ifs.seekg(0, std::ios::beg);
  std::vector<uint8_t> buf(static_cast<size_t>(size));
  if (!ifs.read(reinterpret_cast<char*>(buf.data()), size)) {
    return nullptr;
  }
  return pag::ByteData::MakeCopy(buf.data(), buf.size());
}

bool ReadFileToVector(const fs::path& path, std::vector<uint8_t>& out) {
  std::ifstream ifs(path, std::ios::binary | std::ios::ate);
  if (!ifs) {
    return false;
  }
  auto size = ifs.tellg();
  if (size <= 0) {
    return false;
  }
  ifs.seekg(0, std::ios::beg);
  out.resize(static_cast<size_t>(size));
  return static_cast<bool>(ifs.read(reinterpret_cast<char*>(out.data()), size));
}

bool WriteBytesToFile(const fs::path& path, const void* data, size_t len) {
  std::ofstream ofs(path, std::ios::binary);
  if (!ofs) {
    return false;
  }
  ofs.write(reinterpret_cast<const char*>(data), static_cast<std::streamsize>(len));
  return ofs.good();
}

struct FrameEntry {
  fs::path file;
  int32_t x = 0;
  int32_t y = 0;
  bool isKeyframe = true;
};

// Minimal TSV manifest format: <filename>\t<x>\t<y>\t<isKeyframe(0|1)>
bool LoadManifest(const fs::path& manifestPath, std::vector<FrameEntry>& out) {
  std::ifstream ifs(manifestPath);
  if (!ifs) {
    return false;
  }
  auto baseDir = manifestPath.parent_path();
  std::string line;
  while (std::getline(ifs, line)) {
    if (line.empty() || line[0] == '#') {
      continue;
    }
    std::istringstream iss(line);
    std::string fname;
    int32_t x = 0;
    int32_t y = 0;
    int kf = 1;
    if (!(iss >> fname >> x >> y >> kf)) {
      continue;
    }
    FrameEntry e;
    e.file = fs::path(fname).is_absolute() ? fs::path(fname) : (baseDir / fname);
    e.x = x;
    e.y = y;
    e.isKeyframe = (kf != 0);
    out.push_back(std::move(e));
  }
  return !out.empty();
}

struct AnnexBNalu {
  uint8_t type = 0;
  std::vector<uint8_t> bytesWithStartCode;  // Always prefixed with 00 00 00 01
};

// Parse raw Annex-B H.264 bitstream into individual NALUs normalized to 4-byte start code.
std::vector<AnnexBNalu> ParseAnnexBNalus(const std::vector<uint8_t>& data) {
  std::vector<size_t> startOffsets;
  std::vector<size_t> prefixLens;

  size_t i = 0;
  while (i + 3 < data.size()) {
    if (data[i] == 0x00 && data[i + 1] == 0x00) {
      if (data[i + 2] == 0x01) {
        startOffsets.push_back(i);
        prefixLens.push_back(3);
        i += 3;
        continue;
      } else if (i + 3 < data.size() && data[i + 2] == 0x00 && data[i + 3] == 0x01) {
        startOffsets.push_back(i);
        prefixLens.push_back(4);
        i += 4;
        continue;
      }
    }
    i++;
  }

  std::vector<AnnexBNalu> nalus;
  for (size_t idx = 0; idx < startOffsets.size(); idx++) {
    size_t payloadStart = startOffsets[idx] + prefixLens[idx];
    size_t payloadEnd = (idx + 1 < startOffsets.size()) ? startOffsets[idx + 1] : data.size();
    if (payloadStart >= payloadEnd) {
      continue;
    }
    size_t payloadLen = payloadEnd - payloadStart;
    AnnexBNalu nalu;
    nalu.type = data[payloadStart] & 0x1F;
    nalu.bytesWithStartCode.resize(4 + payloadLen);
    nalu.bytesWithStartCode[0] = 0x00;
    nalu.bytesWithStartCode[1] = 0x00;
    nalu.bytesWithStartCode[2] = 0x00;
    nalu.bytesWithStartCode[3] = 0x01;
    std::memcpy(nalu.bytesWithStartCode.data() + 4, data.data() + payloadStart, payloadLen);
    nalus.push_back(std::move(nalu));
  }
  return nalus;
}

void PrintUsage() {
  std::cerr
      << "Usage:\n"
      << "  BitmapSequence mode:\n"
      << "    pag_packer (--frames-dir <dir> | --manifest <frames.tsv>) --output <out.pag>\n"
      << "               --width <W> --height <H> --fps <FPS>\n"
      << "  VideoSequence (H.264 RGB+Alpha) mode:\n"
      << "    pag_packer --h264 <stream.h264> --output <out.pag> --width <W> --height <H>\n"
      << "               --fps <FPS> [--alpha-start-x <X>] [--alpha-start-y <Y>]\n"
      << "  Optional flags:\n"
      << "    [--test-reserialize] [--test-template <tpl.pag> <img.webp> <out_tpl.pag>]\n";
}

}  // namespace

int main(int argc, char* argv[]) {
  std::string framesDir;
  std::string manifestPath;
  std::string h264Path;
  std::string outputPath;
  int32_t width = 0;
  int32_t height = 0;
  int32_t alphaStartX = 0;
  int32_t alphaStartY = 0;
  float fps = 30.0f;
  bool testReserialize = false;
  std::string tplPagPath;
  std::string tplImgPath;
  std::string tplOutPath;

  for (int i = 1; i < argc; i++) {
    std::string arg = argv[i];
    if (arg == "--frames-dir" && i + 1 < argc) {
      framesDir = argv[++i];
    } else if (arg == "--manifest" && i + 1 < argc) {
      manifestPath = argv[++i];
    } else if (arg == "--h264" && i + 1 < argc) {
      h264Path = argv[++i];
    } else if (arg == "--output" && i + 1 < argc) {
      outputPath = argv[++i];
    } else if (arg == "--width" && i + 1 < argc) {
      width = std::stoi(argv[++i]);
    } else if (arg == "--height" && i + 1 < argc) {
      height = std::stoi(argv[++i]);
    } else if (arg == "--alpha-start-x" && i + 1 < argc) {
      alphaStartX = std::stoi(argv[++i]);
    } else if (arg == "--alpha-start-y" && i + 1 < argc) {
      alphaStartY = std::stoi(argv[++i]);
    } else if (arg == "--fps" && i + 1 < argc) {
      fps = std::stof(argv[++i]);
    } else if (arg == "--test-reserialize") {
      testReserialize = true;
    } else if (arg == "--test-template" && i + 3 < argc) {
      tplPagPath = argv[++i];
      tplImgPath = argv[++i];
      tplOutPath = argv[++i];
    } else {
      PrintUsage();
      return 1;
    }
  }

  bool isVideoMode = !h264Path.empty();
  if (outputPath.empty() || width <= 0 || height <= 0 || fps <= 0.0f ||
      (!isVideoMode && framesDir.empty() && manifestPath.empty())) {
    PrintUsage();
    return 1;
  }

  auto tStart = std::chrono::steady_clock::now();

  std::vector<pag::Composition*> compositions;
  std::vector<pag::ImageBytes*> images = {};
  size_t totalInputBytes = 0;
  size_t frameCount = 0;
  int keyframeCount = 0;
  std::string compositionKind = isVideoMode ? "VideoComposition" : "BitmapComposition";

  if (isVideoMode) {
    std::vector<uint8_t> bitstream;
    if (!ReadFileToVector(h264Path, bitstream)) {
      std::cerr << "Failed to read H.264 file: " << h264Path << "\n";
      return 2;
    }
    totalInputBytes = bitstream.size();
    auto nalus = ParseAnnexBNalus(bitstream);

    std::vector<uint8_t> spsBytes;
    std::vector<uint8_t> ppsBytes;
    std::vector<pag::VideoFrame*> videoFrames;

    pag::Frame frameIdx = 0;
    for (const auto& nalu : nalus) {
      if (nalu.type == 7 && spsBytes.empty()) {
        spsBytes = nalu.bytesWithStartCode;
      } else if (nalu.type == 8 && ppsBytes.empty()) {
        ppsBytes = nalu.bytesWithStartCode;
      } else if (nalu.type == 5 || nalu.type == 1) {
        auto* vf = new pag::VideoFrame();
        vf->isKeyframe = (nalu.type == 5);
        if (vf->isKeyframe) {
          keyframeCount++;
        }
        vf->frame = frameIdx++;
        vf->fileBytes =
            pag::ByteData::MakeCopy(nalu.bytesWithStartCode.data(), nalu.bytesWithStartCode.size())
                .release();
        videoFrames.push_back(vf);
      }
    }

    if (spsBytes.empty() || ppsBytes.empty() || videoFrames.empty()) {
      std::cerr << "Invalid H.264 stream: sps=" << spsBytes.size() << " pps=" << ppsBytes.size()
                << " frames=" << videoFrames.size() << "\n";
      for (auto* vf : videoFrames) delete vf;
      return 3;
    }

    frameCount = videoFrames.size();

    auto* composition = new pag::VideoComposition();
    composition->id = 1;
    composition->width = width;
    composition->height = height;
    composition->duration = static_cast<pag::Frame>(frameCount);
    composition->frameRate = fps;
    composition->backgroundColor = {0, 0, 0};

    auto* sequence = new pag::VideoSequence();
    sequence->composition = composition;
    sequence->width = width;
    sequence->height = height;
    sequence->frameRate = fps;
    sequence->alphaStartX = alphaStartX;
    sequence->alphaStartY = alphaStartY;
    sequence->headers.push_back(pag::ByteData::MakeCopy(spsBytes.data(), spsBytes.size()).release());
    sequence->headers.push_back(pag::ByteData::MakeCopy(ppsBytes.data(), ppsBytes.size()).release());
    sequence->frames = std::move(videoFrames);

    composition->sequences.push_back(sequence);
    compositions.push_back(composition);
  } else {
    std::vector<FrameEntry> entries;
    if (!manifestPath.empty()) {
      if (!LoadManifest(manifestPath, entries)) {
        std::cerr << "Failed to load manifest: " << manifestPath << "\n";
        return 2;
      }
    } else {
      if (!fs::exists(framesDir)) {
        std::cerr << "Frames directory not found: " << framesDir << "\n";
        return 2;
      }
      for (const auto& entry : fs::directory_iterator(framesDir)) {
        if (!entry.is_regular_file()) {
          continue;
        }
        auto ext = entry.path().extension().string();
        std::transform(ext.begin(), ext.end(), ext.begin(), ::tolower);
        if (ext == ".png" || ext == ".webp") {
          FrameEntry fe;
          fe.file = entry.path();
          fe.x = 0;
          fe.y = 0;
          fe.isKeyframe = true;
          entries.push_back(std::move(fe));
        }
      }
      std::sort(entries.begin(), entries.end(),
                [](const FrameEntry& a, const FrameEntry& b) {
                  return a.file.filename().string() < b.file.filename().string();
                });
    }

    if (entries.empty()) {
      std::cerr << "No image frames found.\n";
      return 3;
    }

    frameCount = entries.size();
    auto* composition = new pag::BitmapComposition();
    composition->id = 1;
    composition->width = width;
    composition->height = height;
    composition->duration = static_cast<pag::Frame>(entries.size());
    composition->frameRate = fps;
    composition->backgroundColor = {0, 0, 0};

    auto* sequence = new pag::BitmapSequence();
    sequence->composition = composition;
    sequence->width = width;
    sequence->height = height;
    sequence->frameRate = fps;

    for (const auto& fe : entries) {
      auto* frame = new pag::BitmapFrame();
      frame->isKeyframe = fe.isKeyframe;
      if (fe.isKeyframe) keyframeCount++;
      auto data = ReadFileToByteData(fe.file);
      if (data == nullptr || data->length() == 0) {
        std::cerr << "Failed to read frame image: " << fe.file << "\n";
        delete frame;
        delete sequence;
        delete composition;
        return 4;
      }
      totalInputBytes += data->length();
      auto* rect = new pag::BitmapRect();
      rect->x = fe.x;
      rect->y = fe.y;
      rect->fileBytes = data.release();
      frame->bitmaps.push_back(rect);
      sequence->frames.push_back(frame);
    }
    composition->sequences.push_back(sequence);
    compositions.push_back(composition);
  }

  auto pagFileModel = pag::Codec::VerifyAndMake(compositions, images);
  if (pagFileModel == nullptr) {
    std::cerr << "pag::Codec::VerifyAndMake returned nullptr.\n";
    return 5;
  }
  pagFileModel->fileAttributes.scene =
      isVideoMode ? "firework-video-h264-alpha" : "firework-bitmap-sequence";
  pagFileModel->fileAttributes.author = "pag-firework-test";

  auto encoded = pag::Codec::Encode(pagFileModel);
  if (encoded == nullptr || encoded->length() == 0) {
    std::cerr << "pag::Codec::Encode returned empty ByteData.\n";
    return 6;
  }

  fs::path outPath(outputPath);
  if (outPath.has_parent_path()) {
    fs::create_directories(outPath.parent_path());
  }
  if (!WriteBytesToFile(outPath, encoded->data(), encoded->length())) {
    std::cerr << "Failed to write output file: " << outputPath << "\n";
    return 7;
  }

  auto tEnd = std::chrono::steady_clock::now();
  double encodeMs =
      std::chrono::duration_cast<std::chrono::microseconds>(tEnd - tStart).count() / 1000.0;

  // Optional secondary serialization verification
  bool reserializeOk = false;
  size_t reserializeBytes = 0;
  if (testReserialize) {
    auto decoded = pag::Codec::Decode(encoded->data(), static_cast<uint32_t>(encoded->length()), "");
    if (decoded != nullptr) {
      decoded->fileAttributes.scene = "firework-reserialized-ok";
      auto reencoded = pag::Codec::Encode(decoded);
      if (reencoded != nullptr && reencoded->length() > 0) {
        auto redecoded =
            pag::Codec::Decode(reencoded->data(), static_cast<uint32_t>(reencoded->length()), "");
        if (redecoded != nullptr && redecoded->fileAttributes.scene == "firework-reserialized-ok") {
          reserializeOk = true;
          reserializeBytes = reencoded->length();
        }
      }
    }
  }

  // Optional template image replacement + serialization check
  bool templateRuntimeOk = false;
  bool templateSerializeOk = false;
  size_t templateOutBytes = 0;
  int templateNumImages = 0;
  if (!tplPagPath.empty() && !tplImgPath.empty() && !tplOutPath.empty()) {
    auto tplBytes = ReadFileToByteData(tplPagPath);
    auto imgBytes = ReadFileToByteData(tplImgPath);
    if (tplBytes != nullptr && imgBytes != nullptr) {
      auto runtimePag = pag::PAGFile::Load(tplBytes->data(), tplBytes->length());
      if (runtimePag != nullptr && runtimePag->numImages() > 0) {
        templateNumImages = runtimePag->numImages();
        auto pagImg = pag::PAGImage::FromBytes(imgBytes->data(), imgBytes->length());
        if (pagImg != nullptr) {
          runtimePag->replaceImage(0, pagImg);
          templateRuntimeOk = true;
        }
      }
      auto fileModel =
          pag::Codec::Decode(tplBytes->data(), static_cast<uint32_t>(tplBytes->length()), "");
      if (fileModel != nullptr && !fileModel->images.empty()) {
        auto* targetImg = fileModel->images[0];
        delete targetImg->fileBytes;
        targetImg->fileBytes =
            pag::ByteData::MakeCopy(imgBytes->data(), imgBytes->length()).release();
        auto outData = pag::Codec::Encode(fileModel);
        if (outData != nullptr && outData->length() > 0) {
          if (WriteBytesToFile(tplOutPath, outData->data(), outData->length())) {
            auto reloaded = pag::PAGFile::Load(tplOutPath);
            if (reloaded != nullptr) {
              templateSerializeOk = true;
              templateOutBytes = outData->length();
            }
          }
        }
      }
    }
  }

  std::cout << "{\n"
            << "  \"status\": \"ok\",\n"
            << "  \"composition_type\": \"" << compositionKind << "\",\n"
            << "  \"has_alpha\": "
            << ((isVideoMode ? (alphaStartX > 0 || alphaStartY > 0) : true) ? "true" : "false")
            << ",\n"
            << "  \"alpha_start_x\": " << alphaStartX << ",\n"
            << "  \"alpha_start_y\": " << alphaStartY << ",\n"
            << "  \"output\": \"" << outputPath << "\",\n"
            << "  \"frames\": " << frameCount << ",\n"
            << "  \"keyframes\": " << keyframeCount << ",\n"
            << "  \"width\": " << width << ",\n"
            << "  \"height\": " << height << ",\n"
            << "  \"fps\": " << fps << ",\n"
            << "  \"tag_level\": " << pagFileModel->tagLevel() << ",\n"
            << "  \"max_supported_tag_level\": " << pag::Codec::MaxSupportedTagLevel() << ",\n"
            << "  \"input_payload_bytes\": " << totalInputBytes << ",\n"
            << "  \"output_pag_bytes\": " << encoded->length() << ",\n"
            << "  \"encode_time_ms\": " << encodeMs << ",\n"
            << "  \"reserialize_tested\": " << (testReserialize ? "true" : "false") << ",\n"
            << "  \"reserialize_ok\": " << (reserializeOk ? "true" : "false") << ",\n"
            << "  \"reserialize_bytes\": " << reserializeBytes << ",\n"
            << "  \"template_tested\": " << (!tplPagPath.empty() ? "true" : "false") << ",\n"
            << "  \"template_num_images\": " << templateNumImages << ",\n"
            << "  \"template_runtime_replace_ok\": " << (templateRuntimeOk ? "true" : "false")
            << ",\n"
            << "  \"template_serialize_ok\": " << (templateSerializeOk ? "true" : "false") << ",\n"
            << "  \"template_out_bytes\": " << templateOutBytes << "\n"
            << "}\n";
  return 0;
}
