# PAG 直播间高清烟花自动化转换工具链

本项目提供 **WebGL2 HDR+Bloom 高清烟花创作网页**（支持写字 / 图案 / 手绘）到 **透明底 `.pag` 动效文件**（Android / iOS / Web 通用）的端到端自动化方案，并通过 GitHub Actions 自动发布开箱即用的生产 Docker 镜像。

## 核心入口

- **详细文档与使用指南**：[pag-firework-test/README.md](./pag-firework-test/README.md)
- **WebGL2 高清烟花网页**：[pag-firework-test/web/index.html](./pag-firework-test/web/index.html)（支持写字 / 7 种图案 / 自由手绘 + 金属焰色 + 直播间陪衬礼花 + 导出 JSON）
- **现成生产 Docker 镜像**：`ghcr.io/hcchc/pag-firework:latest`（免编译、免登录、内置无头 Chrome WebGL2 + Node 22 + Noto 中文字体 + `ffmpeg` + 预编译 `libpag`）
- **已验证高清透明 `.pag` 样本**：[pag-firework-test/out/firework_webgl_hd.pag](./pag-firework-test/out/firework_webgl_hd.pag)（720×1280 @ 30fps，5 秒「新年快乐」，可直接拖入 https://pag.io/player.html 预览）

## 生产服务器一句话调用

```bash
docker pull ghcr.io/hcchc/pag-firework:latest
docker run --rm --shm-size=1g -v /data/fireworks:/data \
  ghcr.io/hcchc/pag-firework:latest \
  --input /data/firework_webgl.json \
  --output /data/firework_hd.pag \
  --crf 20 --preset fast --bleed-px 2 --skip-verify
```