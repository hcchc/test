# 手绘烟花 -> 透明底 PAG 自动化转换工具

极简手绘烟花网页（绘制 + 发射预览 + 导出 JSON）与 Linux/macOS 无头 `.pag` 转换工具链（方案 A：`VideoComposition` H.264 分屏 Alpha，透明底，兼容 Android/iOS/Web）。

---

## 目录说明

```text
pag-firework-test/
├── web/
│   └── index.html                  # 零依赖手绘烟花网页（绘制 / 发射播放 / 导出 firework.json）
├── input/
│   ├── firework.json               # 默认烟花配置
│   └── drawn_heart_sample.json     # 网页导出的手绘爱心烟花 JSON 示例
├── scripts/
│   ├── render_frames.py            # 按 JSON 生成直通 RGBA 透明序列帧
│   ├── encode_h264_alpha.py        # RGB+Alpha 16px 宏块分屏 + 4px 防黑边外扩 + H.264 编码
│   ├── convert_to_pag.sh           # 一键入口：JSON -> 透明序列帧 -> .pag -> 冒烟校验
│   └── verify_pag.py               # libpag 离屏解码、0/50/100% 抽检与黑白/透明图导出
├── tools/
│   ├── pag_packer.cpp              # 基于 libpag Codec::Encode 的原生封包器
│   ├── pag_smoke_verify.cpp        # 基于 libpag + SwiftShader 的离屏校验器
│   ├── CMakeLists.txt
│   └── build_tools.sh              # 编译 pag_packer & pag_smoke_verify
└── out/                            # 产物目录（firework.pag、report.json、预览图）
```

---

## 0. Linux 服务器生产 Docker 方式（推荐：直接拉取现成镜像，免拉代码、免 `docker build`）

镜像已由 GitHub Actions（[.github/workflows/pag-firework-docker.yml](../.github/workflows/pag-firework-docker.yml)）自动构建并发布到公开仓库 **`ghcr.io/hcchc/pag-firework:latest`**，内置无头 Google Chrome（WebGL2 SwiftShader）、Node.js 22、`fonts-noto-cjk` 中文字体、`ffmpeg` 及预编译 `libpag` 工具，**无 GPU 的普通 Linux 服务器可直接跑新版 WebGL2 高清文字/图案/手绘烟花**：

```bash
# 1. 拉取现成生产镜像（公开镜像，免登录、免构建）
docker pull ghcr.io/hcchc/pag-firework:latest

# 2. 转换网页导出的 firework_webgl.json -> 透明底高清 .pag（Linux 生产务必加 --shm-size=1g）
docker run --rm --shm-size=1g \
  -v /data/fireworks:/data \
  ghcr.io/hcchc/pag-firework:latest \
  --input /data/firework_webgl.json \
  --output /data/firework_hd.pag \
  --crf 20 --preset fast --bleed-px 2 --skip-verify

# 3. 冒烟自检（可选：直接用内置「新年快乐」720x1280 示例验证服务器并输出报告与预览图）
mkdir -p ./out_check
docker run --rm --shm-size=1g \
  -v "$(pwd)/out_check:/data" \
  ghcr.io/hcchc/pag-firework:latest \
  --input /app/input/webgl_happy_new_year.json \
  --output /data/firework_webgl_hd.pag \
  --crf 20 --preset fast --bleed-px 2
```

> **如需自行本地构建镜像**（例如定制脚本后不走 CI）：仓库已内置预编译工具包 `prebuilt/pag-tools-linux-x64.tar.gz`（15 MB），执行 `docker build --platform linux/amd64 -t pag-firework:latest .` 即可免 C++ 编译构建（全量从 `Tencent/libpag` 源码编译版见 `Dockerfile.source`）。

---

## 1. 本地直接运行方式（非 Docker）

> **macOS 提示**：`tools/build_tools.sh` 已支持在 macOS 上自动下载官方预编译通用包 `libpag_4.5.108_macOS_arm64_x86_64.zip`（9 MB），**无需编译 `libpag` 源码，也无需安装完整 Xcode 或 Ninja**，直接运行 `./tools/build_tools.sh` 约 3 秒即可完成。

### A. 日常运行期依赖（已具备 `tools/build/pag_packer` 二进制时）

| 依赖 | 用途 | Ubuntu / Debian 安装命令 | macOS 安装命令 |
| :--- | :--- | :--- | :--- |
| `python3` (>= 3.10) | 帧渲染与流程胶水 | `sudo apt-get install -y python3 python3-pip` | `brew install python` |
| `Pillow` (PIL) | 生成 RGBA 帧与边缘外扩 | `pip3 install Pillow` | `pip3 install Pillow` |
| `ffmpeg` (含 `libx264`) | 方案 A H.264+Alpha 编码 | `sudo apt-get install -y ffmpeg` | `brew install ffmpeg` |
| `libEGL.so` / `libGLESv2.so` | `pag_smoke_verify` 离屏校验（可选） | `build_tools.sh` 已自动拷入 `tools/build/`（`$ORIGIN`） | 随官方 `libpag.framework` 自带 |

### B. 首次编译期依赖（仅 Linux 源码编译 `libpag` 需要）

- **Ubuntu 24.04 / Debian**：
  ```bash
  sudo apt-get update
  sudo apt-get install -y git git-lfs cmake ninja-build g++ yasm zlib1g-dev libx11-dev ffmpeg python3-pip
  pip3 install Pillow
  # 另需 Node.js (>= 18) 与 npm，用于运行 libpag 的 depsync/build_pag
  ```

### C. 首次构建 `libpag` 与原生工具

```bash
# macOS（无需拉取 libpag 源码，3 秒完成）：
./pag-firework-test/tools/build_tools.sh

# Linux（首次编译 libpag 约 6~10 分钟，之后可安全 rm -rf ~/libpag）：
git clone --depth 1 https://github.com/Tencent/libpag.git ~/libpag
cd ~/libpag && git lfs install && ./sync_deps.sh && ./linux/build_pag.sh
LIBPAG_ROOT=~/libpag ./pag-firework-test/tools/build_tools.sh
```

---

## 2. 使用步骤（手绘 -> JSON -> 透明底 `.pag`）

### 步骤 1：打开手绘烟花网页绘制并导出 JSON

直接双击打开 `web/index.html`（零依赖，无需起服务），或在目录执行：
```bash
python3 -m http.server 8080 -d pag-firework-test/web
# 浏览器打开 http://localhost:8080
```
1. 在圆形画板内手绘烟花（或点击右上角 `♥ 爱心` / `★ 星形` 示例）。
2. 点击 **▶ 发射播放** 预览夜空绽放效果。
3. 点击 **⬇ 导出 JSON**，保存 `firework.json`。

### 步骤 2：一键转换为透明底 `.pag`

```bash
# 基础用法：将导出的 JSON 转为透明底 H.264+Alpha .pag 并做离屏校验
./scripts/convert_to_pag.sh \
  --input ~/Downloads/firework.json \
  --output ./out/my_firework.pag

# 移动端极速小体积模式（CRF=25, fast 预设, 2px 防黑边外扩，跳过预览图生成）
./scripts/convert_to_pag.sh \
  --input ~/Downloads/firework.json \
  --output ./out/my_firework.pag \
  --crf 25 --preset fast --bleed-px 2 --skip-verify

# 切换其他编码模式（不依赖 ffmpeg 时可用 cropped_webp / cropped_png）
./scripts/convert_to_pag.sh \
  --input ~/Downloads/firework.json \
  --output ./out/my_firework.pag \
  --mode cropped_webp
```

### 步骤 3：Android / iOS 端透明底集成播放

产出的 `.pag` 本身即为**纯透明背景**，可直接叠加在任意页面或视频层之上：

- **Android (`build.gradle`)**：
  ```groovy
  implementation 'com.tencent.tav:libpag:4.4.80' // 或最新稳定版
  ```
  ```kotlin
  // XML 中确保 PAGView 不设不透明 background
  val pagFile = PAGFile.Load(assets, "firework.pag") // 或 PAGFile.Load(localFilePath)
  pagView.composition = pagFile
  pagView.setRepeatCount(0) // 0=无限循环，1=播放一次
  pagView.play()
  ```
- **iOS (`Podfile`)**：
  ```ruby
  pod 'libpag'
  ```
  ```swift
  pagView.backgroundColor = .clear
  pagView.isOpaque = false
  if let path = Bundle.main.path(forResource: "firework", ofType: "pag"),
     let pagFile = PAGFile.load(path) {
      pagView.setComposition(pagFile)
      pagView.setRepeatCount(0)
      pagView.play()
  }
  ```
- **Web 快速预览**：直接拖入 https://pag.io/player.html 即可验证透明底与播放效果。
