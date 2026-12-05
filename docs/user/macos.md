# macOS 部署与使用指南

适用系统：**macOS 13+**（Apple Silicon M1–M4 支持 Metal **MPS** 硬件加速；Intel Mac 使用 CPU），Python **3.11 / 3.12**。

## 1. 安装基础工具（Homebrew 与 ExifTool）

如尚未安装 Homebrew，请先按 [brew.sh](https://brew.sh) 指引安装，然后执行：

```bash
brew install exiftool uv
exiftool -ver
```

> WingScribe 在 macOS 上会自动按以下顺序查找 ExifTool：`EXIFTOOL_PATH` → `PATH` 中的 `exiftool` → `/opt/homebrew/bin/exiftool`（Apple Silicon）→ `/usr/local/bin/exiftool`（Intel Mac）。因此即使从非登录 Shell 启动，也可直接识别 Homebrew 安装的 ExifTool。

## 2. 创建虚拟环境并安装依赖

`pyproject.toml` 中的 `[tool.uv].environments` 当前仅锁定了 `win32` 与 `linux`（因为 `pytorch-cpu` / `pytorch-cu128` 索引不提供 macOS 专用 wheel），因此 macOS 建议使用 `uv venv` + `uv pip install` 从官方 PyPI 安装支持 MPS 的 PyTorch：

```bash
git clone https://github.com/jiangyuyi/wingscribe.git
cd wingscribe

uv venv --python 3.12
source .venv/bin/activate

# 从官方 PyPI 安装 PyTorch（包含 Apple Silicon MPS 支持）
uv pip install torch==2.10.0 torchvision==0.25.0

# 安装项目其余依赖（与 pyproject.toml 保持一致）
uv pip install \
  "ultralytics==8.4.14" "numpy>=1.26.4,<2" "opencv-python>=4.8,<4.12" \
  "Pillow>=10,<13" "requests>=2.31,<3" "fastapi>=0.115.6,<1" \
  "uvicorn[standard]>=0.34,<1" "jinja2>=3.1.6,<4" "python-multipart>=0.0.20,<1" \
  "pyyaml>=6,<7" "websockets>=14,<17" "open-clip-torch>=2.23,<4" \
  "httpx>=0.28,<1" "pydantic>=2.5.3,<3"
```

如需运行测试或使用旧版 IOC Excel 导入，可额外安装：

```bash
uv pip install "pytest>=8,<10" "pytest-cov>=6,<8" "pytest-mock>=3.14,<4" "pandas>=2.2,<3" "openpyxl>=3.1,<4"
```

## 3. 验证 MPS 与模型准备

```bash
python -c "import torch; print('mps available:', torch.backends.mps.is_available())"
```

Apple Silicon 设备建议在启动前启用 CPU 回退开关，防止个别算子不支持 MPS 时直接中断：

```bash
export PYTORCH_ENABLE_MPS_FALLBACK=1
```

在设置页 `/settings` 或 `config/settings.yaml` 中：

- `processing.device`: 设为 `"auto"`（优先检测 CUDA，其次 MPS，最后 CPU），也可显式设为 `"mps"` 或 `"cpu"`；如出现 MPS 运行时错误，程序会自动回退到 CPU。
- `processing.yolo_model`: 设为 `"data/models/yolo26n.pt"`（如从源码仓库首次启动，请先预下载模型或将安装包中的模型放入 `data/models/`）。
- 预下载 BioCLIP 权重（可选）：

```bash
python scripts/download_model.py
```

## 4. 启动 Web UI 与命令行批处理

启动本地 Web 界面（首次无配置文件时自动进入 `/settings` 配置目录并热生效）：

```bash
python src/web/app.py --host 127.0.0.1 --port 8000
```

在浏览器打开 `http://127.0.0.1:8000` 即可使用。

也可直接通过命令行运行识别流水线：

```bash
# 按配置文件全量/增量扫描
python src/pipeline_runner.py

# 按日期范围运行
python src/pipeline_runner.py --start-date 20260101 --end-date 20260131

# 指定目录运行（可加 --no-recursive 关闭子目录递归）
python src/pipeline_runner.py --folders "/Volumes/Photos/Birds/20260320" --no-recursive
```

## 5. NAS 挂载、权限与常见问题

- **SMB NAS 目录**：在 Finder 通过 **前往 → 连接服务器（⌘K）** 挂载 `smb://...` 后，目录位于 `/Volumes/<共享名>/...`，在 `/settings` 中直接填写该绝对路径即可。
- **macOS 隐私权限（TCC）**：首次从终端读写外置硬盘或受保护目录时，请在 **系统设置 → 隐私与安全性 → 文件与文件夹 / 完全磁盘访问权限** 中允许所使用的终端应用（如 Terminal / iTerm2）。
- **内存占用排查**：若单批裁切过多导致统一内存紧张，可在 `/settings`（或 `config/settings.yaml`）调小 `recognition.local.inference_batch_size`（默认 `16`）。

| 现象 | 检查与处理方式 |
| --- | --- |
| 找不到 ExifTool | 运行 `which exiftool` 与 `exiftool -ver`；Homebrew 默认路径 `/opt/homebrew/bin/exiftool` 会被自动探测 |
| MPS 不可用 | 确认非 Rosetta (`arm64` Python：`python -c "import platform; print(platform.machine())"`) 且已安装标准 PyPI `torch` |
| 部分算子报 MPS unsupported | 启动前执行 `export PYTORCH_ENABLE_MPS_FALLBACK=1`；或将 `processing.device` 设为 `"cpu"` |
| 外置磁盘 / NAS 提示无权限 | 在系统隐私设置中授予终端访问可移动宗卷/网络宗卷权限，并确认 `/Volumes/...` 已挂载 |
