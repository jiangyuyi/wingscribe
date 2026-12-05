# 项目状态与后续路线

更新日期：2026-12-05。此页只维护当前真实状态、已知边界与分阶段规划；历史实施日志与早期研究均已移入 `docs/archive/`（并在 Git 标签 `archive/pre-cleanup-2026-11-30` 保留全量快照）。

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
  - 新增并对齐 [macOS 部署指南](../user/macos.md) 与开发/架构文档。

## 后续远期路线

- 在带 `uv` 的环境清理 `pyproject.toml` 历史冗余依赖并重新导出 `uv.lock` / `installer/locks/*`。
- 原生 macOS `.dmg` 安装包制作与真机端到端验收。
- RAW 格式（CR3/NEF/ARW）与 RAW+JPEG 成对管理。
