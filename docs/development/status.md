# 项目状态与后续路线

更新日期：2026-12-06。此页只维护当前真实状态、已知边界与分阶段规划；历史实施日志与早期研究均已移入 `docs/archive/`（并在 Git 标签 `archive/pre-cleanup-2026-11-30` 保留全量快照）。

## 已完成的重构基础（Phase 0–2）

1. **仓库与子系统瘦身**：
   - 仅保留本机 BioCLIP 与懂鸟 API；移除未验证的 4 个云适配器、通用 API、独立识别服务与 `/api/recognition/*`。
   - 淘汰旧版终端一键部署/TUI 脚本（`deploy.ps1`、`deploy.sh`、`scripts/lib/*` 等）与已损坏的一次性维护脚本。
   - 离线科研代码（`src/evaluation/`、`prior.py` 与对应脚本/测试）已从主分支删除（保留在归档标签与 `docs/archive/research/`）。
   - `config/settings.yaml` 已移出 Git 跟踪并加入 `.gitignore`。
2. **高危安全、一致性与性能修复**：
   - 修复 `/raw/`、`/processed/` 路径穿越与 `/api/pipeline/folders/`、`start_by_folders` 越界访问；默认监听改为 `127.0.0.1`，全站非 GET 请求启用同源校验，`/api/admin/rebuild_stats` 改为 POST。
   - 人工校对 `update_label` 统一遵守 `write_back_to_source`（默认 `false` 不改原图），并同步 `archive_publications`/`detections` 与 `taxonomy_version`。
   - 系统重置增加运行中任务与未恢复隔离原片保护；启动流水线时增加与选片任务的并发互斥；设置页重启改用新保存的 host/port 并错峰释放端口。
   - SQLite 统一开启 WAL 模式与 `busy_timeout=30000`；`CullingWeb.snapshot()` 消除 N+1 查询，`CullingWeb.media()` 接入本地磁盘缩略图缓存。
3. **测试体系与 CI 加速**：
   - 移除 `pytest.ini` 默认覆盖率插桩，隔离打包安全测试至 `tests/packaging/`，清理空壳 mock/冗余测试并补齐 `tests/test_web_security.py`。
   - 新增 PR/Push 自动 CI（`.github/workflows/ci.yml`），并在安装器工作流增加 `tests/packaging` 前置校验。

## 当前已知边界

- `pyproject.toml` 中仍有历史遗留依赖（`sqlalchemy`、`PyExifTool`、`transformers`）未实际导入；因与 `uv.lock` / `installer/locks/manifest.json` 强绑定，需在安装有 `uv` 的环境同步更新锁文件后再一并移除（`legacy_ioc_importer.py` 已改为延迟按需导入 `pandas`）。
- `/admin` 任务管理页已隐藏“按日期范围”入口（当前版本仅保留“按目录选择”，以避免日期范围语义歧义与边界 bug）；后端 `/api/pipeline/start`（`start_date`/`end_date`）、`TaskManager.start_pipeline`、`SmartScanner` 日期范围剪枝以及 CLI `--start-date`/`--end-date` 逻辑暂保持原样未删，待后续统一评审后清理。

## 已完成里程碑

- **Phase 3 — 离线暗房工作流与 Web UI 重做（已完成）**：
  - 统一四页 `base.html` 离线暗房主题与纯本地 SVG 图标，`/settings` 支持热生效与多源编辑，`/admin` 重整任务控制与“停止任务”。
  - 简化 `/culling` 为自动保存 + 快捷键 + 双图同步缩放/闪烁对比，并打通“识别并归档保留片”（`run_from_culling`，复用选片框并绕过模糊过滤）。
  - 重构 `/` 画廊与鸟种图鉴，新增灯箱 EXIF 面板、一键确认、多选批量纠错、筛选状态持久化，并修复分页拼接 `null` 与 `innerHTML` 问题。
- **Phase 4 — 后端仓储收敛、模型复用、分批推理与 macOS 文档（已完成）**：
  - 抽取统一 SQLite 连接与备份工厂 `src/storage/sqlite_conn.py`，并修复 `CullingStore.revision_history()` 同时间戳修订排序不稳定问题。
  - 将 `IOCManager` 拆分为 `TaxonomyRepository`、`PhotoRepository` 与延迟导入 `pandas` 的 `legacy_ioc_importer.py`，保留旧门面 100% 兼容。
  - 引入共享 `ModelPool`（Web / 选片 / 流水线跨任务复用检测与识别模型，并在模型配置变更热加载或停机时释放），补充 Apple Silicon `MPS` 设备检测与 macOS Homebrew ExifTool 自动探测。
  - 接通 `recognition.local.inference_batch_size` 图像分批推理、文本特征磁盘持久化缓存与可中断编码，并为 `src/pipeline_runner.py` 增加 `--config`/`--start-date`/`--end-date`/`--folders`/`--no-recursive`/`--skip-check` CLI 参数。
  - 修复后台非交互桌面浏览弹窗阻塞并加入暗房网页目录浏览器回退（`GET /api/config/fs_list`），补齐设置页 `inference_batch_size` 与 `mps` 表单字段，并统一 `env_check.py` 与 `ExifWriter` 的 ExifTool 探测逻辑。
- **3.0.1–3.0.2 上游同步与 UI/文档收口（已完成）**：
  - `/admin` 隐藏“按日期范围”前端入口并记录后台清理待办；同步上游 3.0.1–3.0.2 全部核心修复：
    - 安装目录页权限预校验、用户本机默认 `db_path` 预填与数据库新建/选择保存框、就绪后自动打开浏览器。
    - BioCLIP2 固定修订镜像直连断点续传与 SHA-256 校验（`src/recognition/model_download.py`）。
    - 图库物种校对保存中遮罩与重复提交防护（`#correction-progress` + `createCorrectionController`）。
    - 目录树递归继承 / 半选排除 / 先统计固定总数后处理的双阶段进度（`FolderSelection` + `phase`）。
    - 升级全球默认名录至 **AviList v2026**（11,172 种）及 Avibase 中国 1,539 种候选过滤（含 `upgrade-from AviList-v2025b` 迁移守卫与区域预览脚本），并保留 Phase 0–4 全部架构整合与精简边界。
  - 将中英文用户文档、配置指南、分类手册与项目状态统一对齐至最新版本，并基于实测 AviList v2026 扫描重截更新 `docs/screenshots/` 暗房界面截图。
- **4.0.0 正式发布准备（已完成）**：
  - 将 `pyproject.toml`、`uv.lock`、`installer/locks/manifest.json`、Inno 安装器及 CI 工作流版本统一升级至 `4.0.0`，新增中英文 `docs/releases/4.0.0.md` 并对齐全站版本引用。
  - 将安装器内嵌 Microsoft Visual C++ x64 运行库固定摘要从 `14.51.36247` 更新为微软当前签名版本 `14.52.37029`（`Valid` 微软数字签名校验通过），修复此前 `v3.0.2` 安装器 CI 在 `prepare_vcredist.ps1` 处失败的问题。
- **4.1.0 漏检召回与安全入库升级（已完成）**：
  - 新增 `BirdDetector.detect_with_fallback()`（`fallback_detect_imgsz: 1280`，仅在首次 `640` 检出为空时复检一次），并默认将 `processing.quality_mode` 调整为 `score_only`。
  - 新增 `processing.no_detection_policy: record_with_hint`（支持 `record_with_hint` / `record_only` / `skip`）：未检出原图安全入库且附中心 60% 区域 AI 参考候选，严格排除出 `species_stats` 与鸟种图鉴，人工选种后自动复制完整原图归档并写元数据。
  - 图库 `/` 状态栏增加「未检出」筛选与悬停/动态说明文本，`/admin` 新增实时及重启可恢复的任务结果分类统计（`summary`）。

## 关键里程碑与提交索引（Phase 0–4）

可通过 `git show <提交>` 追溯各阶段架构调整与实测修复细节（历史旧版完整快照保留在标签 `archive/pre-cleanup-2026-11-30` / `537a20a`）：

| 阶段 / 类型 | 提交 | 说明 |
| --- | --- | --- |
| Phase 0–2 | `17a5d36` | 退役冗余识别适配器与旧部署脚本、修复路径穿越/同源校验、启用 SQLite WAL 与磁盘缩略图缓存 |
| Phase 3A | `e6f58c2` | 统一离线暗房 `base.html`、`/settings` 多源编辑与热生效、重整 `/admin` |
| Phase 3B | `eadc70d` | 简化暗房 `/culling`（自动保存/快捷键/Synced Zoom/A-B Blink）并打通选片保留→归档闭环 |
| Phase 3C | `85564d5` | 重构 `/` 图库、灯箱 EXIF 面板、批量纠错与鸟种图鉴，消除前端 `innerHTML` XSS |
| 实测修复与合并 | `ae0f079`, `a3533db`, `7599471` | 文本特征磁盘持久化缓存、可中断编码、内置 `installer/tools/exiftool.exe` 解析、同步 3.0.0 与分页 `null` 修复 |
| Phase 4 | `24faed3`, `249cca4`, `d35a7f1` | `sqlite_conn` 工厂、修订排序去抖、`IOCManager` 仓储拆分、`ModelPool`、`MPS`/macOS 适配、分批推理与 CLI |
| 实测收尾 | `b1900b3`, `89b2a63`, `e08a48a` | 非交互桌面原生弹窗快速失败+网页目录浏览器、`settings.js` 缓存破除、补充设置页字段与 `env_check.py` ExifTool 对齐 |

## 后续远期路线

- 清理 `/admin` 隐藏“按日期范围”后遗留的后台逻辑（`/api/pipeline/start` 按日期范围路径、`TaskManager.start_pipeline`、`SmartScanner` 日期范围筛选及 CLI `--start-date`/`--end-date` 的取舍与测试整理）。
- 在带 `uv` 的环境清理 `pyproject.toml` 历史冗余依赖并重新导出 `uv.lock` / `installer/locks/*`。
- 原生 macOS `.dmg` 安装包制作与真机端到端验收。
- RAW 格式（CR3/NEF/ARW）与 RAW+JPEG 成对管理。
