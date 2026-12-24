# 直播间高清烟花（WebGL2 HDR+Bloom）-> 透明底 PAG 自动化工具链

集 **WebGL2 高清烟花创作网页**（支持 **写字 / 7 种图案 / 自由手绘**、HDR 过曝、6 级 Bloom 泛光、10 采样拉丝拖尾、金属焰色演变、二次爆炸层次与直播间陪衬礼花）与 **无头自动化 `.pag` 转换流水线** 于一体：

- **渲染引擎**：基于 MIT 开源 `iamaddy/fireworks-playground` 改造的 WebGL2 HDR+Bloom 引擎，导出时关闭夜空/城市背景，着色器直出**无黑边直通 RGBA 透明帧**（默认竖屏 `720×1280 @ 30fps`，5 秒 150 帧；兼容旧版 Pillow 渲染 JSON）。
- **PAG 封装方案**：`VideoComposition`（H.264 Main Profile **Level 4.2** + BT.601 限幅 + 16px 宏块隔离带 + 2px RGB 防黑边外扩），横竖屏自适应分屏（宽高均 ≤ 2048），**100% 透明底**，全机型兼容 Android `MediaCodec` / iOS `VideoToolbox` / Web `libpag`。
- **生产部署**：GitHub Actions 自动构建并推送到公开镜像 **`ghcr.io/hcchc/pag-firework:latest`**，Linux 服务器免拉代码、免编译、无 GPU 也可直接 `docker pull` 开跑。

---

## 目录说明

```text
.
├── .github/workflows/
│   └── pag-firework-docker.yml             # CI 自动构建并推送 ghcr.io/hcchc/pag-firework:latest
└── pag-firework-test/
    ├── Dockerfile                          # 生产镜像（Node 22 + Chrome WebGL2 + Noto 中文字体 + ffmpeg + 预编译 libpag）
    ├── Dockerfile.source                   # 从 Tencent/libpag 源码全量编译版 Dockerfile
    ├── prebuilt/
    │   └── pag-tools-linux-x64.tar.gz      # 预编译 Linux x64 工具包（15 MB，含 pag_packer/pag_smoke_verify/SwiftShader）
    ├── web/
    │   ├── index.html                      # WebGL2 高清烟花网页（写字/图案/手绘 + 发射预览 + 导出 JSON + ?headless=1 透明采帧）
    │   └── LICENSE.fireworks-playground.txt # MIT 开源协议声明
    ├── input/
    │   ├── webgl_happy_new_year.json       # WebGL2 720×1280 5秒「新年快乐」+ 陪衬礼花示例
    │   ├── drawn_heart_sample.json         # 旧版 Pillow 手绘爱心 JSON 示例（兼容保留）
    │   └── firework.json                   # 默认测试配置
    ├── scripts/
    │   ├── render_webgl_frames.mjs         # 零依赖 Node 22 无头 Chrome CDP 采帧器（驱动 web/index.html?headless=1）
    │   ├── render_frames.py                # 备用 Python Pillow 透明帧生成器（兼容旧版 JSON）
    │   ├── encode_h264_alpha.py            # 横竖屏自适应 RGB+Alpha 分屏 + 边缘外扩 + H.264 Level 4.2 编码
    │   ├── convert_to_pag.sh               # 一键入口：自动识别 webgl2/pillow -> 编码 .pag -> libpag 冒烟校验
    │   └── verify_pag.py                   # libpag 离屏加载、0/50/100% 抽检、透明底与边缘审计、黑白/透明图导出
    ├── tools/
    │   ├── pag_packer.cpp                  # 基于 libpag Codec::Encode 的原生封包器（支持 VideoComposition 与 BitmapComposition）
    │   ├── pag_smoke_verify.cpp            # 基于 libpag + SwiftShader 的离屏渲染校验器
    │   ├── CMakeLists.txt
    │   └── build_tools.sh                  # macOS 自动拉官方 9 MB 预编译通用包 / Linux 链接 libpag.a
    └── out/
        ├── firework_webgl_hd.pag           # 已验证 720×1280 5秒高清透明底「新年快乐」.pag 产物
        ├── report.json                     # 最新 libpag 离屏冒烟与透明底审计报告
        ├── preview_black.png               # 0/50/100% 黑底叠加三联抽检图
        ├── preview_white.png               # 0/50/100% 白底叠加三联抽检图
        └── preview_transparent_50pct.png   # 50% 帧未叠底色的原始透明 RGBA 图
```

---

## 1. Linux 服务器生产使用（推荐：直接拉取现成 Docker 镜像）

无需拉代码、无需在服务器 `docker build`、无需 GPU：

```bash
# 1. 拉取公开生产镜像（免登录、免编译）
docker pull ghcr.io/hcchc/pag-firework:latest

# 2. 将网页导出的 firework_webgl.json 转为透明底高清 .pag（务必加 --shm-size=1g）
docker run --rm --shm-size=1g \
  -v /data/fireworks:/data \
  ghcr.io/hcchc/pag-firework:latest \
  --input /data/firework_webgl.json \
  --output /data/firework_hd.pag \
  --crf 20 --preset fast --bleed-px 2 --skip-verify

# 3. 冒烟自检（可选：用容器内置「新年快乐」示例验证并输出 report.json 与预览图）
mkdir -p ./out_check
docker run --rm --shm-size=1g \
  -v "$(pwd)/out_check:/data" \
  ghcr.io/hcchc/pag-firework:latest \
  --input /app/input/webgl_happy_new_year.json \
  --output /data/firework_webgl_hd.pag \
  --crf 20 --preset fast --bleed-px 2
```

- 每次修改 `pag-firework-test/` 下代码并推送到分支，GitHub Actions 会自动重新构建并更新 `ghcr.io/hcchc/pag-firework:latest`（也可在 Actions 页面手动触发 `Run workflow` 打自定义版本 tag）。
- 如需本地自行构建镜像：在 `pag-firework-test/` 目录执行 `docker build --platform linux/amd64 -t pag-firework:latest .`（直接解压内置 15 MB 预编译工具包，免 C++ 编译）。

---

## 2. 创作与导出流程（网页 -> JSON -> 透明底 `.pag`）

### 步骤 1：在网页中创作烟花并导出 JSON

直接双击打开 `web/index.html`（离线零依赖），或起静态服务访问：
```bash
python3 -m http.server 8080 -d pag-firework-test/web
# 浏览器打开 http://localhost:8080
```
1. 选择创作模式：
   - **写字**：输入 1~8 个字（如「新年快乐」「谢谢榜一大哥」）。
   - **图案**：内置 7 种造型（爱心 / 星星 / 笑脸 / 光环 / 水滴 / 小鱼 / 波浪）。
   - **手绘**：在夜空画布上自由绘制（停笔 0.7 秒自动试放）。
2. 选择 **焰色**（随机 / 锶红 `Sr` / 钡绿 `Ba` / 铜蓝 `Cu` / 钠金 `Na` / 紫 `Sr+Cu`）与 **直播间陪衬礼花** 开关。
3. 点击 **▶ 发射播放** 预览 HDR+Bloom 效果，满意后点击右上角 **⬇ 导出 JSON**，保存 `firework_webgl.json`（包含 `"engine": "webgl2"`、分辨率、帧率、时长与创作数据）。

### 步骤 2：转换为透明底 `.pag`

- **生产服务器**：直接执行第 1 节中的 `docker run ... ghcr.io/hcchc/pag-firework:latest`。
- **本地 Mac / Linux**：
  ```bash
  # 高清档（CRF=18~20，720×1280 5秒约 3.8~4.7 MB）
  ./scripts/convert_to_pag.sh \
    --input ~/Downloads/firework_webgl.json \
    --output ~/Downloads/my_live_firework.pag \
    --crf 20 --preset fast --bleed-px 2 --skip-verify

  # 均衡体积档（CRF=22~24，约 2~2.5 MB）
  ./scripts/convert_to_pag.sh \
    --input ~/Downloads/firework_webgl.json \
    --output ~/Downloads/my_live_firework.pag \
    --crf 23 --preset fast --bleed-px 2 --skip-verify
  ```

### 步骤 3：Android / iOS 端透明底叠加播放

产出的 `.pag` 本身即为**纯透明底**，可直接叠加在直播间视频流或任意 UI 之上：

- **Android（`build.gradle`）**：
  ```groovy
  implementation 'com.tencent.tav:libpag:4.4.80' // 或最新稳定版
  ```
  ```kotlin
  // XML 中不要给 PAGView 设置不透明 background
  pagView.composition = PAGFile.Load(assets, "firework_webgl_hd.pag") // 或本地文件路径
  pagView.setRepeatCount(0) // 0=循环播放，1=单次播放
  pagView.play()
  ```
- **iOS（`Podfile`）**：
  ```ruby
  pod 'libpag'
  ```
  ```swift
  pagView.backgroundColor = .clear
  pagView.isOpaque = false
  if let path = Bundle.main.path(forResource: "firework_webgl_hd", ofType: "pag"),
     let pagFile = PAGFile.load(path) {
      pagView.setComposition(pagFile)
      pagView.setRepeatCount(0)
      pagView.play()
  }
  ```
- **在线预览**：直接将 `.pag` 拖入 https://pag.io/player.html 即可验证透明底与动画效果。

---

## 3. 本地非 Docker 运行依赖与构建说明

仅当不走 Docker、要在 Mac / Linux 宿主机直接跑 `./scripts/convert_to_pag.sh` 时需要：

| 依赖 | 用途 | Ubuntu / Debian | macOS |
| :--- | :--- | :--- | :--- |
| `Node.js` (>= 22) | 运行 `render_webgl_frames.mjs`（使用内置 `WebSocket`/`fetch`） | Node 22 官方包 | `brew install node` |
| `Google Chrome` | 无头 WebGL2 HDR+Bloom 透明采帧 | 官方 `.deb`（勿用 Snap 版） | 安装 Google Chrome.app |
| 中文字体 | 写字模式渲染中文（无豆腐块） | `sudo apt-get install -y fonts-noto-cjk` | 系统自带 PingFang SC |
| `python3` + `Pillow` | RGB 边缘外扩、流程编排与校验 | `sudo apt-get install -y python3 python3-pil` | `brew install python && pip3 install Pillow` |
| `ffmpeg` (含 `libx264`) | 方案 A H.264+Alpha 编码 | `sudo apt-get install -y ffmpeg` | `brew install ffmpeg` |
| `pag_packer` 原生工具 | 将 H.264 封包为标准 `.pag` | 见下方构建命令 | 见下方构建命令 |

**构建 `pag_packer` / `pag_smoke_verify`：**
```bash
# macOS（首次需同意一次 Xcode 协议：sudo xcodebuild -license accept）
# 自动下载官方 9 MB 通用 libpag.framework（支持 arm64/x86_64），无需拉源码，约 3 秒完成：
./tools/build_tools.sh

# Linux（如不解压 prebuilt/pag-tools-linux-x64.tar.gz 而需从源码重编 libpag）：
git clone --depth 1 https://github.com/Tencent/libpag.git ~/libpag
cd ~/libpag && git lfs install && ./sync_deps.sh && ./linux/build_pag.sh
LIBPAG_ROOT=~/libpag ./tools/build_tools.sh
```
