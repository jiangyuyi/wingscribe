# WingScribe（飞羽志）

**简体中文** | [English](README.en.md)

面向鸟类摄影的本地照片识别与整理工具：扫描照片目录，检测和裁切鸟体，识别物种，写入元数据，并通过 Web 图库进行人工校对。

这是一个开源个人项目；文档按当前仓库实现整理，早期方案、实验结果与离线评测保留在历史归档中。

[4.0.0 发布说明](docs/releases/4.0.0.md) · [从旧版升级](docs/user/upgrade-3.md) · [文档总览](docs/README.md) · [安装与使用](docs/user/getting-started.md) · [配置](docs/user/configuration.md) · [项目状态与路线](docs/development/status.md)

## 当前能力

- JPEG 连拍自动分组，支持辅助比较、每组最多三张推荐、双图同步缩放/闪烁对比、手动标记，以及选片保留直通识别归档与预览后可恢复隔离。
- `/admin` 按目录树批量扫描（支持子树排除与双阶段固定总数进度），YOLO26n 检测、裁切、可配置质量检查与实时日志。
- 本地 BioCLIP2（支持自动断点续传与 SHA-256 校验、文本特征磁盘缓存，及 BioCLIP v1 / 2.5 实验选项）与懂鸟 API 识别、Top-K 候选、AviList v2026（11,172 种）全球名录与 Avibase 中国区域范围（1,539 种）过滤。
- 离线暗房 Web UI（深浅色主题切换）：图库筛选、灯箱 EXIF 面板、单张/批量人工校对、按模板归档与 EXIF/IPTC/XMP 写入。
- Windows CPU / NVIDIA CUDA 12.8、macOS Apple Silicon（MPS）源码部署，支持本机磁盘与挂载 NAS；SQLite 数据库（WAL 模式）。

## 开始使用

Windows 安装包入口：[GitHub Releases](https://github.com/jiangyuyi/wingscribe/releases)。选择 CPU 或 NVIDIA GPU 包，安装后通过快捷方式启动，在 `/settings` 配置照片源和输出目录。

源码运行使用 Python 3.11/3.12、uv 和 ExifTool，具体环境见 [锁定开发环境](docs/development/environment.md)。在仓库根目录执行：

```powershell
uv sync --locked --extra cpu
.\.venv\Scripts\Activate.ps1
```

无配置文件也可直接启动 `python src/web/app.py --host 127.0.0.1 --port 8000`，首次访问 `http://127.0.0.1:8000` 会进入设置页，完成配置保存即可热生效（修改端口或数据库路径时重启生效）。首次使用、名录导入见 [安装与使用](docs/user/getting-started.md)，macOS Apple Silicon (MPS) 部署见 [macOS 部署指南](docs/user/macos.md)。

`paths.output.write_back_to_source`（默认 `false`）统一约束自动流水线与人工校对是否写回原图元数据；首次验证建议使用照片副本。当前 Web 工具面向本机/可信环境，默认监听 `127.0.0.1`。

## 界面

![照片画廊与分类浏览](docs/screenshots/gallery-overview.png)

![AI 候选与人工校对](docs/screenshots/species-correction.png)

| 批处理管理 | 配置页面 |
| --- | --- |
| ![批处理](docs/screenshots/pipeline-admin.png) | ![配置](docs/screenshots/settings.png) |

## 进一步阅读

- 使用者：[NAS](docs/user/nas.md)、[名录与中文分类](docs/user/taxonomy.md)、[JPEG 选片](docs/user/culling.md)。
- 开发者：[架构](docs/development/architecture.md)、[开发与测试](docs/development/contributing.md)、[安装器构建](installer/README.md)。
- 历史与研究归档：[归档说明](docs/archive/README.md)（早期计划、实施流水账与离线模型评测已归档至历史标签 `archive/pre-cleanup-2026-11-30` 与 `docs/archive/`）。

项目使用 [MIT 许可证](LICENSE)。感谢 AviList、IOC World Bird List、BioCLIP、Ultralytics 及相关开源项目。
