# 架构与数据流

核对日期：2026-12-05。本文说明 Phase 3–4 重构后的当前代码分工；现状与后续计划见 [项目状态](status.md)。

## 主要模块

| 位置（相对仓库根目录） | 职责 |
| --- | --- |
| `src/pipeline_runner.py` | `WingScribePipeline`：扫描、检测、质量检查、裁切、分批识别、归档、`run_from_culling` 与 CLI 入口 |
| `src/core/` | YOLO 检测器（`detector.py`，含 CUDA/MPS/CPU 自动回退）、共享模型生命周期池（`model_pool.py`）、质量评估（`quality.py`）、裁切处理器（`processor.py`）、连拍分组与合焦评分（`culling*.py`、`focus*.py`）、隔离路径边界（`quarantine_paths.py`） |
| `src/core/io/` | 严格文件遍历（`local.py`）、路径解析与输出模板（`path_parser.py`、`path_generator.py`、`path_utils.py`） |
| `src/application/` | 选片与可恢复隔离编排（`culling.py`、`quarantine.py`、`quarantine_execution.py`） |
| `src/storage/` | 统一 SQLite 连接与备份工厂（`sqlite_conn.py`）、原片目录与增量分析（`catalogue.py`、`scan_observer.py`）、持久任务锁（`job_session.py`、`pipeline_jobs.py`）、归档发布日志（`archive_publication.py`）、选片缓存与隔离日志（`culling.py`、`quarantine.py`） |
| `src/recognition/` | 本地 BioCLIP（`inference_local.py`，含文本特征磁盘缓存与图像分批编码、`model_registry.py`）与懂鸟 API（`inference_dongniao.py`） |
| `src/metadata/` | AviList 分类库与仓储（`avilist.py`、`taxonomy_catalogue.py`、`taxonomy_repository.py`、`photo_repository.py`、`legacy_ioc_importer.py`、`ioc_manager.py` 兼容门面）、ExifTool 写入（`exif_writer.py`）、地点解析（`location_resolver.py`） |
| `src/web/` | FastAPI 工厂 `create_app`（`app.py`）、选片与“识别并归档保留片”路由（`routes/culling.py`）、图库/配置/任务/管理/分类/选片服务（`gallery_service.py`、`*_service.py`）、路径安全与离线暗房 Jinja 前端 |

## 自动识别流水线

目录扫描 → 日期/地点解析 → YOLO 鸟体检测 → 质量模式判断 → 裁切 → 本地 BioCLIP / 懂鸟识别与 Top-K → 归档发布日志 / 元数据 / SQLite。

样例配置选择 YOLO26n 与 BioCLIP2。`legacy_reject` 保留模糊过滤，`score_only` 记录质量分不跳过，`disabled` 关闭计算；质量分不参与物种排序。

`src/storage/catalogue.py`、`scan_observer.py`、`job_session.py` 与 `archive_publication.py` 负责原片版本登记、同库独占锁、增量复用、严格目录遍历和断点恢复，并统一通过 `src/storage/sqlite_conn.py` 建立带 `busy_timeout=30000` / WAL 模式的连接与校验备份，详见 [原片与任务存储契约](asset-catalogue.md)。

## JPEG 选片、可恢复隔离与一键归档

`src/application/culling.py` 与 `src/web/culling_service.py` 独立执行 JPEG 分组与主体合焦评分，将结果缓存至 `culling_result_cache` 与本地磁盘缩略图缓存（`cache/culling/`）。人工标为“拒绝”的原片经预览确认后，由 `QuarantineExecutor` 移动至同源 `.wingscribe-quarantine/<operation_id>/` 并支持预览恢复；选为“保留”的原片可通过 `POST /api/culling/snapshots/{sid}/archive`（`WingScribePipeline.run_from_culling`）直接进入识别与归档闭环，复用选片阶段 YOLO 框、主体选择并绕过模糊拒绝。

## 模型生命周期复用

`WebRuntime` 维护共享 `ModelPool`（`src/core/model_pool.py`），在选片 worker 与批处理流水线之间按 `(权重路径, 设备)` 复用 YOLO `BirdDetector`，按 `(模型标识, 设备, 镜像, 文本缓存目录)` 复用 `LocalBirdRecognizer`；配置热生效导致模型或设备变更时自动清理缓存池，服务关闭时统一释放。

## 人工校对

`POST /api/update_label` 读取照片和分类信息，必要时移动裁切文件，写入裁切图元数据；仅当 `paths.output.write_back_to_source: true` 时才写入原图元数据，然后提交人工标签、当前分类版本和路径同步更新，并更新物种统计。

## 数据与安全边界

- SQLite 统一开启 WAL 模式与 `busy_timeout=30000`。
- Web 静态文件路由（`/raw/*`、`/processed/*`）与目录浏览/运行接口均强制校验源目录与输出目录组件级边界。
- 非只读 HTTP 请求统一执行同源校验；默认监听 `127.0.0.1`。

## 应用实例与启动

`src.web.app.create_app()` 显式创建 Web 应用，`app.state.runtime` 保存实例配置、路径、模板、ExifWriter 和 TaskManager；导入模块不读取个人配置或初始化数据库。脚本入口为 `python src/web/app.py`（或 `uvicorn src.web.app:create_app --factory`）。
