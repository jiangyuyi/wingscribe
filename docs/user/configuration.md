# WingScribe 配置指南

核对日期：2026-12-06。以下以代码实际读取为准；表中数值是配置示例，不保证所有缺省回退相同。系统主要使用 `config/` 目录下的两个 YAML 文件进行配置：

1.  `settings.yaml`: 主配置文件，包含路径、处理逻辑和应用行为设置。
2.  `secrets.yaml`: 安全配置文件，用于存储 API 密钥（此文件不会被 Git 追踪）。

---

## 1. 主配置 (`settings.yaml`)

### A. 路径配置 (`paths`)

控制 WingScribe 从哪里读取图片以及将结果保存到何处。

**路径约定**：所有命令在项目根目录运行：
- `sources.path` 和 `output.root_dir` 使用**绝对路径**
- 其他相对路径（`references_path`, `taxonomy_catalogue_path`, `model_cache_dir`）相对于**项目根目录**（包含 `src/` 与 `config/` 的目录）
- 移除了 `base_dir` 配置项

| 参数 | 描述 | 默认值 / 示例 |
| :--- | :--- | :--- |
| `sources` | 定义需要扫描图片的源目录（**必填，绝对路径**）。 | 见下文 |
| `output.root_dir` | 处理后图片的保存目录（**必填，绝对路径**）。 | `D:/Photos/Birds/Output` |
| `references_path` | 参考数据目录（相对于项目根目录）。 | `data/references` |
| `db_path` | SQLite 数据库文件路径；新安装默认预填用户数据目录（如 `%LOCALAPPDATA%\WingScribe\data\wingscribe.db`），源码运行默认 `data/db/wingscribe.db`。 | `data/db/wingscribe.db` |
| `taxonomy_catalogue_path` | 固定版本 AviList CSV 名录路径（相对于项目根目录）。 | `data/references/avilist-v2026.csv` |
| `china_catalogue_path` | 中国候选 CSV 及同名 JSON；留空使用内置、固定校验的 Avibase 地域并集（1,539 种）。 | `data/references/china-avilist-v2026.csv` |
| `model_cache_dir` | 模型缓存目录，存放下载的 YOLO、BioCLIP 等模型文件（相对于项目根目录）。 | `data/models` |

#### 源目录定义 (`sources`)
`sources` 列表中的每一项可以包含以下属性：
*   `path`: 文件夹路径，**必须使用绝对路径**（如 `D:/Photos/Birds/2026`）。
*   `recursive`: `true` 表示递归扫描子文件夹。
*   `enabled`: `true` 表示启用此源。
*   `structure_pattern` (可选): 用于从文件夹结构中提取元数据（日期、地点）的正则表达式。
    *   *默认*: 使用内部逻辑猜测 `YYYYMMDD_地点` 格式。
    *   *自定义*: 使用命名组 `(?P<date>...)` 和 `(?P<location>...)`。

以下片段应放在 `paths` 下：

```yaml
paths:
  sources:
    - path: "D:/Photos/Birds/2026"
      recursive: true
      enabled: true
```

自定义正则的日期输出须与路径解析逻辑匹配，先用测试目录验证。

#### 输出配置 (`paths.output`)

| 参数 | 描述 |
| :--- | :--- |
| `root_dir` | 处理后图片的保存目录（**必填，绝对路径**，如 `D:/Photos/Birds/Output`）。 |
| `write_back_to_source` | `true`: 将 EXIF 数据直接写回**源文件**（同时适用于自动流水线与图库人工校对）。`false` (默认): 不修改原始素材，只写入归档裁切图与数据库。 |
| `structure_template` | 定义处理后图片的文件夹结构和文件名格式。 |

**模板变量:**
*   `{date}`, `{year}`, `{month}`, `{day}`: 路径解析元数据中的日期；不要据此假定已经采集秒级 EXIF 时间。
*   `{location}`: 从文件夹名获取的地点。
*   `{species_cn}`: 鸟种中文名 (例如 "麻雀")。
*   `{species_sci}`: 拉丁学名 (例如 "Passer montanus")。
*   `{confidence}`: 置信度字符串，例如 `85pct`。
*   `{filename}`: 原始文件名的主干，不含扩展名。
*   `{source_structure}`: 保留源目录的相对层级结构。

---

### B. 处理设置 (`processing`)

控制计算机视觉流水线的参数。

| 参数 | 描述 | 默认值 |
| :--- | :--- | :--- |
| `device` | 硬件加速。选项: `auto` (自动检测 CUDA / Apple Silicon MPS / CPU), `cuda` (NVIDIA GPU), `mps` (Apple Silicon GPU), `cpu`。 | `auto` |
| `yolo_model` | YOLO 检测模型路径，不作跨模型性能保证。 | `data/models/yolo26n.pt` |
| `confidence_threshold` | **检测**鸟类目标的最低置信度 (0-1)。 | `0.5` |
| `fallback_detect_imgsz` | 常规尺寸未检测到鸟类时自动提高输入分辨率复检（设为 `0` 关闭）。 | `1280` |
| `no_detection_policy` | YOLO 仍未检出鸟类时的策略：`record_with_hint`（原图安全入库并生成中心 60% 区域 AI 参考候选，不计入图鉴与输出目录）、`record_only`（仅入库待标注）或 `skip`（旧行为直接跳过）。 | `record_with_hint` |
| `blur_threshold` | 拉普拉斯方差阈值。仅在 `legacy_reject` 下用于跳过模糊图片；小于等于 0 时该模式不计算质量。 | `40.0` |
| `quality_mode` | 质量处理模式。`score_only` 全部入库并记录质量分供排序筛选；`legacy_reject` 保持旧版模糊过滤；`disabled` 关闭质量计算。 | `score_only` |
| `target_size` | 识别前裁切图的缩放尺寸 (像素)。 | `640` |
| `crop_padding` | 在检测到的鸟类方框周围额外保留的像素。 | `200` |

在启用质量计算的 `legacy_reject`（阈值大于 0）和 `score_only` 模式下，新处理照片会把综合质量分及完整子指标保存到数据库，便于后续审计；`disabled` 及升级前的历史照片保持空值。当前质量分不会参与物种排序，也不会额外删除照片。

---

### C. 识别设置 (`recognition`)

配置用于识别物种的 AI 引擎。

| 参数 | 描述 | 选项 |
| :--- | :--- | :--- |
| `mode` | 使用的识别引擎。 | `local` (BioCLIP 本地), `dongniao` (懂鸟 API) |
| `region_filter` | 推理前限定候选。`auto`：地点命中国外名称词典用全球，其余（含未知）用中国；`china` 固定中国；`global`/旧 `null` 全球。中国 1,539 种，全球 11,172 种，适配 AviList v2026。实际范围见任务日志（仅支持 `local`）。 | 默认 `auto`；可选 `china`、`global`、`null` |
| `top_k` | 保存的备选物种数量。 | `5` |
| `alternatives_threshold` | 如果首选结果置信度高于此值 (0-100)，Web 界面将不显示备选建议（认为非常可信）。 | `70` |
| `low_confidence_threshold` | 低于此分数的匹配将被标记为"不确定"。 | `60` |
| `hf_mirror` | HuggingFace 镜像加速地址。国内服务器使用 `https://hf-mirror.com`，国外留空。 | `""` |

#### 引擎特定配置

**本地模型 (BioCLIP):**
```yaml
recognition:
  local:
    # 2.5 保持实验选项；显式指定模型，避免缺省回退差异
    model_type: "bioclip-2"
    batch_size: 512
    inference_batch_size: 16
```

支持的本地模型为 `bioclip`、`bioclip-2` 和实验性的 `bioclip-2.5-vith14`。未知名称会直接报错。请显式设置 `recognition.local.model_type`：样例使用 `bioclip-2`，但流水线缺少该项时回退 `bioclip`。

- `local.batch_size`：控制候选物种文本标签编码的批大小；`cuda` 按配置值（默认 `512`），`mps` 默认 `256`，`cpu` 自动封顶 `64`；编码后的文本特征会自动持久化缓存至 `paths.model_cache_dir/text_cache/*.pt`（fp16）。
- `local.inference_batch_size`：控制本地图像前向推理的分批大小（默认 `16`），可在设置页「高级设置 → 本地推理批大小」调整，显存或统一内存紧张时调小此项即可有效降低峰值显存占用。

---

### D. Web 服务设置 (`web`)

| 参数 | 描述 | 默认值 |
| :--- | :--- | :--- |
| `host` | Web 服务器监听地址。`127.0.0.1` 表示仅本机，`0.0.0.0` 表示允许局域网访问。 | `127.0.0.1` |
| `port` | Web 服务器端口。 | `8000` |
| `log_level` | 日志等级。`info` 仅显示摘要信息，`debug` 显示每张图片的处理详情。 | `info` |

---

## 2. 密钥配置 (`secrets.yaml`)

此文件保存您的 API 密钥。默认情况下不存在此文件，您需要手动创建。

### 流水线密钥结构

```yaml
recognition:
  dongniao:
    key: "填写懂鸟密钥"
    url: "填写实际懂鸟服务 URL"
```

仅在使用 `recognition.mode: dongniao` 时填写；`local` 模式无需创建或填写此文件。

## 3. 启动参数与 CLI 入口

- Web 入口：`python src/web/app.py [--host 127.0.0.1] [--port 8000]`，命令行参数优先于 `web.host` / `web.port`。当前代码没有读取 `WS_HOST` / `WS_PORT`，不再将其列为可用覆盖方式。
- 命令行批处理：`python src/pipeline_runner.py [--config config/settings.yaml] [--start-date YYYYMMDD] [--end-date YYYYMMDD] [--folders DIR ...] [--no-recursive] [--skip-check]`（其中 `--folders` 不能与日期参数混用）。环境检查与实际写入均通过 `ExifWriter._resolve_exiftool()` 统一探测 `EXIFTOOL_PATH`、`PATH`、仓库内置 `installer/tools/exiftool.exe` 与 macOS Homebrew 路径。

---

## 4. 配置示例

### Windows 示例
```yaml
paths:
  # 照片源目录（必填，绝对路径）
  sources:
    - path: "D:/Photos/Birds/2026"
      recursive: true
      enabled: true

  # 输出目录（必填，绝对路径）
  output:
    root_dir: "D:/Photos/Birds/Output"
    structure_template: "{source_structure}/{filename}_{species_cn}_{confidence}"
    write_back_to_source: false

  # 以下路径相对于项目根目录
  references_path: data/references
  db_path: data/db/wingscribe.db
  taxonomy_catalogue_path: data/references/avilist-v2026.csv
  model_cache_dir: data/models

processing:
  device: "auto"
  yolo_model: "yolo26n.pt"
  confidence_threshold: 0.5
  fallback_detect_imgsz: 1280
  no_detection_policy: "record_with_hint"
  blur_threshold: 40.0
  quality_mode: "score_only"
  target_size: 640
  crop_padding: 200

recognition:
  mode: "local"
  region_filter: "auto"
  top_k: 5
  alternatives_threshold: 70
  low_confidence_threshold: 60
  hf_mirror: "https://hf-mirror.com"
  local:
    model_type: "bioclip-2"
    inference_batch_size: 16

web:
  host: "127.0.0.1"
  port: 8000
  log_level: "info"
```

### Linux 示例
```yaml
paths:
  # 照片源目录（必填，绝对路径）
  sources:
    - path: "/mnt/pictures/Birds/2026"
      recursive: true
      enabled: true

  # 输出目录（必填，绝对路径）
  output:
    root_dir: "/mnt/pictures/Birds/Output"
    structure_template: "{source_structure}/{filename}_{species_cn}_{confidence}"
    write_back_to_source: false

  # 以下路径相对于项目根目录
  references_path: data/references
  db_path: data/db/wingscribe.db
  taxonomy_catalogue_path: data/references/avilist-v2026.csv
  model_cache_dir: data/models

processing:
  device: "auto"
  yolo_model: "yolo26n.pt"
  confidence_threshold: 0.5
  fallback_detect_imgsz: 1280
  no_detection_policy: "record_with_hint"
  blur_threshold: 40.0
  quality_mode: "score_only"
  target_size: 640
  crop_padding: 200

recognition:
  mode: "local"
  region_filter: "auto"
  top_k: 5
  alternatives_threshold: 70
  low_confidence_threshold: 60
  hf_mirror: "https://hf-mirror.com"
  local:
    model_type: "bioclip-2"
    inference_batch_size: 16

web:
  host: "127.0.0.1"
  port: 8000
```

---

## 5. Web 配置页面

 WingScribe 提供了 Web 配置界面，您可以通过以下方式访问：

- 地址：`http://localhost:8000`（如果端口为 8000）
- 进入「设置」页面可以修改配置

**配置页面映射**：

| Web 页面字段 | 配置文件项 |
| :--- | :--- |
| 照片基准目录 | `paths.sources[0].path` |
| 输出目录 | `paths.output.root_dir` |


### 首次启动和配置修复

没有 `config/settings.yaml` 时可打开设置页填写源目录与输出目录，默认只监听 `127.0.0.1`。配置不完整或格式错误时，处理接口会被阻止，数据库不会初始化。

- **热生效与重启边界**：修改照片源目录、输出目录、模型与识别参数、设备或批大小后保存即热生效（无运行中任务且模型签名变更时会自动清理共享模型池），仅修改 `web.host`、`web.port` 或 `paths.db_path` 时需要重启服务。
- **路径浏览与无桌面回退**：点击设置页“浏览”按钮时，在交互式 Windows 桌面下会置顶弹出系统目录/文件选择框；若运行在后台非交互会话、无图形桌面或弹窗异常环境，会自动切换为内置暗房网页目录浏览器（`GET /api/config/fs_list`），可直接浏览本地盘符、挂载 NAS 及常见扩展名文件。

保存会校验启用的源目录、输出目录和端口，并采用原子替换。若现有 YAML 语法或字段结构损坏，请先手动修复该文件；设置页会显示错误，不会覆盖损坏文件。源照片目录暂不可访问时会告警，请检查 NAS 连接。


数据库路径可选择已有 SQLite 文件，也可在选择窗口输入新的文件名。选择动作填入路径，保存设置并重启后使用该文件。取消选择保留原输入，留空使用安装目录下 `data/db/wingscribe.db`。请选本机可写目录。


首次安装时，“数据库路径”显示在基础设置，默认预填 `%LOCALAPPDATA%\WingScribe\data\wingscribe.db` 的完整路径，保存在当前用户本机数据目录。卸载器只清理安装载荷，这份数据库保留。已有配置沿用原路径，缺省或空的旧路径显示原安装目录中的 `data/db/wingscribe.db`，读取设置不会移动文件。
