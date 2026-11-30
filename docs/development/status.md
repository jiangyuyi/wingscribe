# 项目状态与后续路线

更新日期：2026-11-30。此页只维护当前真实状态、已知边界与分阶段规划；历史实施日志与早期研究均已移入 `docs/archive/`（并在 Git 标签 `archive/pre-cleanup-2026-11-30` 保留全量快照）。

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

- `pyproject.toml` 中仍有历史遗留依赖（`sqlalchemy`、`PyExifTool`、`transformers`）未实际导入；需在带 `uv` 环境中同步更新 `uv.lock` 与 `scripts/export_installer_lock.py` 后一并清理。
- `recognition.local.batch_size`（文本编码固定 512）与 `inference_batch_size` 暂未接通流水线切分批次。
- 图库前端与选片界面尚未完成整合简化（见下方 Phase 3）。

## 后续整改路线

- **Phase 3 — 产品工作流与 Web UI 重做**：
  - 简化选片页面：取消复杂分组分支树与多模式切换，改为自动保存 + 快捷键（保留/拒绝/切换）+ 恢复双图同步缩放与 A/B 闪烁对比。
  - 打通“选片保留 → 一键识别归档”，并复用选片阶段已计算的 YOLO 检测框与主体。
  - 统一四页 Jinja 基础模板与本地离线图标；画廊补充点击看大图灯箱（含快门/光圈/ISO/焦段）、一键确认 AI 结果、多选批量改鸟种、修复翻页丢筛选与 XSS。
  - 管理页补回“停止任务”按钮；设置页支持多源编辑、模型选择与标签页切换不丢编辑。
- **Phase 4 — 后端仓储与后台任务收敛**：
  - 拆分 `IOCManager`（退役旧 Excel/pandas 导入），统一 SQLite 仓储与连接工厂。
  - 合并流水线与选片为统一后台任务队列与共享模型实例，实现 `inference_batch_size` 与 `pipeline_runner.py` CLI 参数，并清理上述历史冗余依赖。
- **跨平台与格式扩展（远期）**：
  - **macOS 部署支持**（Apple Silicon MPS / ExifTool 打包与启动流程）。
  - RAW 格式（CR3/NEF/ARW）与 RAW+JPEG 成对管理。
