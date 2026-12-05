# 安装与使用

所有源码命令从仓库根目录执行。使用 Python 3.11/3.12；Windows 安装包内置 Python，无需另建虚拟环境。

旧版用户（2.3.1 或 3.0.0/3.0.1）请先阅读[升级指南](upgrade-3.md)。

## Windows 安装包

从 [项目发布页](https://github.com/jiangyuyi/wingscribe/releases) 选择 `WingScribe-Setup-CPU-<版本>.exe` 或 `WingScribe-Setup-GPU-<版本>.exe`。GPU 包包含 CUDA 12.8 版 PyTorch，面向 NVIDIA CUDA 显卡；实际兼容性需结合驱动和 [发布验收](../development/release-checklist.md) 检查。

安装后通过快捷方式或安装目录的 `scripts/start_web.bat` 启动（就绪后会自动打开浏览器，未配置时跳转 `/settings`，已配置进入 `/`）。启动程序直接使用内置 Python，不复制开发机 venv。打开 `/settings` 配置源目录、输出目录与数据库路径（新安装默认预填用户数据目录，卸载后保留；支持新建或选择已有数据库文件）。首次本地识别采用镜像直连并支持 BioCLIP2 断点续传与 SHA-256 校验，下载量与所选模型有关。

## 源码安装

安装 ExifTool，并验证 `exiftool -ver` 能输出版本。依赖安装和模型下载需要网络。

```powershell
git clone https://github.com/jiangyuyi/wingscribe.git
cd wingscribe
uv sync --locked --extra cpu
.\.venv\Scripts\Activate.ps1
```

先安装 uv。NVIDIA GPU 可选择 `uv sync --locked --extra cu128`；本机已准备的 CPU/GPU 环境及启动方式见 [环境说明](../development/environment.md)。Linux 激活环境使用 `source .venv/bin/activate`。macOS 安装、Apple Silicon MPS 加速与 Homebrew ExifTool 指引见 [macOS 部署指南](macos.md)。

> **跨平台说明**：当前锁定文件覆盖 Windows / Linux；macOS 可按 [macOS 部署指南](macos.md) 使用 `uv venv` + `uv pip install` 运行（支持 Apple Silicon MPS）。原生 `.dmg` 打包仍在后续规划中。

新空库使用随项目附带的 AviList v2026 名录；已有 IOC 或 v2025b 库按 [分类数据指南](taxonomy.md) 先预览、备份，再显式迁移。模型预下载入口为 `python scripts/download_model.py`；所下载模型与生产选择应分别核对。

## Windows 安装包的 VC++ 前置依赖

CPU/GPU 安装器均需要 Microsoft Visual C++ x64 v14 运行库。本次干净 Windows 验证使用 14.51.36247；安装器以该版本为最低已验证基线，接受更新的 v14 版本。

缺少运行库时，交互安装会询问是否打开随包携带的微软安装器。请完成许可和管理员授权，并关闭其完成窗口，WingScribe 安装才能继续。取消、失败或需要重启时停止安装；不会自动重启，也不会在卸载 WingScribe 时删除共享运行库。静默安装遇到缺失依赖会报错退出，需要先部署运行库。

构建阶段固定运行库版本、SHA-256 并核验 Microsoft Authenticode；安装前再检查包内摘要。此修复已进入源码，旧的 0.0.0.5 测试包不具备前置检查，不能用旧包验证新流程。

## 首次处理

1. 用少量照片副本验证流程，目录可采用 `20260101_北京` 等可解析日期和地点的名称。
2. 在 `/settings` 确认源、输出和数据库路径；保存后重启使配置生效。
3. 进入 `/admin`，选择需要处理的目录启动流水线，检查日志和输出结果。
4. 回到图库检查裁切图、原图和 AI 候选，再进行人工校对。

`paths.output.write_back_to_source`（默认 `false`）统一控制自动流水线与人工校对是否将元数据写回原始照片。

命令行批处理（支持全量/增量扫描、按日期或指定目录执行）：

```powershell
# 按当前 config/settings.yaml 扫描全部启用源
python src/pipeline_runner.py

# 按日期范围扫描（YYYYMMDD）
python src/pipeline_runner.py --start-date 20260101 --end-date 20260131

# 指定目录运行（可用 --no-recursive 关闭子目录递归，--config 指定配置文件，--skip-check 跳过环境检查）
python src/pipeline_runner.py --folders "D:/Photos/Birds/20260320" --no-recursive
```

## 一键脚本说明

旧版终端一键部署/向导脚本（`deploy.ps1`、`deploy.sh`、`scripts/lib/*` 与 TUI 向导）已淘汰，推荐直接使用 `uv` 源码环境或 Windows 安装包。

## 常见问题

| 现象 | 检查方式 |
| --- | --- |
| 找不到 ExifTool | 在启动程序的同一终端验证 `exiftool -ver`；安装包检查 `tools/` |
| 首次识别慢 | 查看模型下载及文本特征编码日志；后续会使用缓存 |
| CUDA 不可用 | 运行 `python scripts/check_gpu.py`，核对实际 Python/PyTorch 环境；CPU wheel 不会启用 CUDA |
| 显存不足 | 在 `/settings` 或 `config/settings.yaml` 调小 `recognition.local.inference_batch_size`（默认 `16`），或改用 `processing.device: cpu` |
| 图片不显示或源目录不可见 | 核对绝对路径、挂载状态以及运行账户权限；多源路径见 [架构](../development/architecture.md) |
| 中文目科属缺失 | 检查 [分类映射文件](taxonomy.md)，不要运行已删除的一次性修复脚本 |

备份脚本位于 `scripts/backup_db.ps1` 和 `scripts/backup_db.sh`；执行前查看参数及目标目录。数据库备份不等于照片备份。


### 按文件夹选择处理范围

`/admin` 任务管理页当前仅展示按目录选择（“按日期范围”UI 入口已在当前版本隐藏），树形目录保持按需展开，勾选目录不会立即读取所有子目录：

- 开启 **包含子目录**：勾选父目录包含整棵子树，之后展开的子目录会继承选中。取消某个子目录会排除该子树，父目录显示半选 `−`；父目录直属照片仍会处理。
- 可以在排除的目录内重新勾选更深目录；以最近一层明确的选择为准。再次勾选父目录清除其下排除项，取消父目录取消整棵子树。
- 关闭递归时，每个目录独立选择，只处理其直属照片。递归和非递归分别保留选择，切换后核对上方“包含/排除”清单。
- 折叠和重新展开不丢选择；已经加载的目录使用缓存。没有展开的目录同样受父目录规则约束，扫描时新出现的子目录也会继承规则。仅勾选若干已加载子项，不会据此推断未知的整个父目录已全选。

启动确认会列出排除目录，任务先统一扫描枚举再以固定总数展示处理进度。页面刷新后临时选择重置，任务开始后的规则保存在该任务参数中，不因之后勾选变化而改变正在运行的任务。

### 任务状态与停止

管理页显示初始化、处理、停止中、已停止、已完成或失败。停止后会等待已开始的照片处理结束，期间不能启动第二个任务。失败时保留首个错误；下一次启动会建立新任务并清除上一轮状态。

照片工作线程抛出异常时，扫描历史记录为 `Failed`。扫描任务状态、原片版本与归档发布日志均已持久化至本地 SQLite，异常中断后重新发起扫描即可恢复归档并继续处理未完成项。
