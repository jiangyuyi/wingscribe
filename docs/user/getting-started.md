# 安装与使用

所有源码命令从仓库根目录执行。使用 Python 3.11/3.12；Windows 安装包内置 Python，无需另建虚拟环境。

旧版用户请先阅读[3.0.0 升级指南](upgrade-3.md)。

## Windows 安装包

从 [项目发布页](https://github.com/jiangyuyi/wingscribe/releases) 选择 `WingScribe-Setup-CPU-<版本>.exe` 或 `WingScribe-Setup-GPU-<版本>.exe`。GPU 包包含 CUDA 12.8 版 PyTorch，面向 NVIDIA CUDA 显卡；实际兼容性需结合驱动和 [发布验收](../development/release-checklist.md) 检查。

安装后通过快捷方式或安装目录的 `scripts/start_web.bat` 启动。启动程序直接使用内置 Python，不复制开发机 venv。打开 `/settings` 配置源目录与输出目录。首次本地推理可能需要下载 BioCLIP 权重，下载量与所选模型有关。

## 源码安装

安装 ExifTool，并验证 `exiftool -ver` 能输出版本。依赖安装和模型下载需要网络。

```powershell
git clone https://github.com/jiangyuyi/wingscribe.git
cd wingscribe
uv sync --locked --extra cpu
.\.venv\Scripts\Activate.ps1
```

先安装 uv。NVIDIA GPU 可选择 `uv sync --locked --extra cu128`；本机已准备的 CPU/GPU 环境及启动方式见 [环境说明](../development/environment.md)。Linux 激活环境使用 `source .venv/bin/activate`。当前锁文件只覆盖 Windows/Linux，macOS 尚未验证。

首次启动时无需预先准备 `config/settings.yaml`：直接执行 `python src/web/app.py --host 127.0.0.1 --port 8000` 并访问 `http://127.0.0.1:8000`，程序会自动展示设置页（默认只监听 `127.0.0.1`），填好源目录与输出目录保存即可热生效（仅修改监听地址、端口或数据库路径时需要重启）。若提前从 `config/settings.example.yaml` 复制配置，请按 [配置指南](configuration.md) 填入合法绝对路径，切勿覆盖已有配置。

> **跨平台提示**：当前安装包与锁定环境覆盖 Windows / Linux；**macOS 部署支持已列入后续路线**（见 [项目状态](../development/status.md)），目前可在 macOS 上参照 Python 3.11/3.12 + `uv` + Homebrew `exiftool` 自行源码试运行。

新空库使用随项目附带的 AviList v2025b 名录；已有 IOC 库按 [分类数据指南](taxonomy.md) 先预览、备份，再显式迁移。模型预下载入口为 `python scripts/download_model.py`；所下载模型与生产选择应分别核对。

## Windows 安装包的 VC++ 前置依赖

CPU/GPU 安装器均需要 Microsoft Visual C++ x64 v14 运行库。本次干净 Windows 验证使用 14.51.36247；安装器以该版本为最低已验证基线，接受更新的 v14 版本。

缺少运行库时，交互安装会询问是否打开随包携带的微软安装器。请完成许可和管理员授权，并关闭其完成窗口，WingScribe 安装才能继续。取消、失败或需要重启时停止安装；不会自动重启，也不会在卸载 WingScribe 时删除共享运行库。静默安装遇到缺失依赖会报错退出，需要先部署运行库。

构建阶段固定运行库版本、SHA-256 并核验 Microsoft Authenticode；安装前再检查包内摘要。此修复已进入源码，旧的 0.0.0.5 测试包不具备前置检查，不能用旧包验证新流程。

## 首次处理

1. 用少量照片副本验证流程，目录可采用 `20260101_北京` 等可解析日期和地点的名称。
2. 在 `/settings` 确认源、输出和数据库路径；保存后重启使配置生效。
3. 进入 `/admin`，按日期或文件夹启动处理，检查日志和输出结果。
4. 回到图库检查裁切图、原图和 AI 候选，再进行人工校对。

`paths.output.write_back_to_source`（默认 `false`）统一控制自动流水线与人工校对是否将元数据写回原始照片。

命令行批处理（按当前 `config/settings.yaml` 全量/增量扫描；如需指定日期范围请在管理页 `/admin` 操作）：

```powershell
python src/pipeline_runner.py
```

## 一键脚本说明

旧版终端一键部署/向导脚本（`deploy.ps1`、`deploy.sh`、`scripts/lib/*` 与 TUI 向导）已淘汰，推荐直接使用 `uv` 源码环境或 Windows 安装包。

## 常见问题

| 现象 | 检查方式 |
| --- | --- |
| 找不到 ExifTool | 在启动程序的同一终端验证 `exiftool -ver`；安装包检查 `tools/` |
| 首次识别慢 | 查看模型下载及文本特征编码日志；后续会使用缓存 |
| CUDA 不可用 | 运行 `python scripts/check_gpu.py`，核对实际 Python/PyTorch 环境；CPU wheel 不会启用 CUDA |
| 显存不足 | 可改用 `processing.device: cpu`；当前流水线尚未实际应用 `local.inference_batch_size` 分批，不能依靠调小该字段解决 |
| 图片不显示或源目录不可见 | 核对绝对路径、挂载状态以及运行账户权限；多源路径见 [架构](../development/architecture.md) |
| 中文目科属缺失 | 检查 [分类映射文件](taxonomy.md)，不要运行已删除的一次性修复脚本 |

备份脚本位于 `scripts/backup_db.ps1` 和 `scripts/backup_db.sh`；执行前查看参数及目标目录。数据库备份不等于照片备份。


### 任务状态与停止

管理页显示初始化、处理、停止中、已停止、已完成或失败。停止后会等待已开始的照片处理结束，期间不能启动第二个任务。失败时保留首个错误；下一次启动会建立新任务并清除上一轮状态。

照片工作线程抛出异常时，扫描历史记录为 `Failed`。扫描任务状态、原片版本与归档发布日志均已持久化至本地 SQLite，异常中断后重新发起扫描即可恢复归档并继续处理未完成项。
