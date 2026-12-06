# 文档总览

[English user guide](en/guide.md) · [软件界面中英切换可行性评估（英文）](en/localization-feasibility.md)

现行文档核对日期：2026-12-05。核对对象为精简与 UI 现代化重构后的本地源码、配置样例、测试架构和构建脚本。

## 按用途阅读

| 用途 | 文档 |
| --- | --- |
| 安装、启动、首次处理、排错 | [安装与使用](user/getting-started.md) |
| macOS 安装、MPS 加速与排错 | [macOS 部署与使用](user/macos.md) |
| 配置字段、路径与写回行为 | [配置指南](user/configuration.md) |
| JPEG 分组选片、模式及人工标记 | [选片使用说明](user/culling.md) |
| 网络照片目录 | [NAS 设置](user/nas.md) |
| AviList 名录与中文显示名 | [分类数据](user/taxonomy.md) |
| 模块职责与数据流 | [架构](development/architecture.md) |
| 原片、分析和任务存储边界 | [存储契约](development/asset-catalogue.md) |
| 当前状态、已知问题与后续路线 | [项目状态](development/status.md) |
| 版本发布记录 | [4.1.0 发布说明](releases/4.1.0.md)、[4.0.0 发布说明](releases/4.0.0.md)、[3.0.2 发布说明](releases/3.0.2.md)、[3.0.1 发布说明](releases/3.0.1.md)、[3.0.0 升级指南](user/upgrade-3.md) |
| 开发、测试与文档维护规则 | [贡献指南](development/contributing.md) |
| 锁定开发环境 | [锁定开发环境](development/environment.md) |
| Windows 构建与验收 | [安装器构建](../installer/README.md)、[统一验收清单](development/release-checklist.md) |
| 地点词典和只读预览 | [地点标准化](reference/location-resolution.md) |
| 查阅早期决策、旧计划或离线研究 | [历史档案](archive/README.md) |

## 目录与维护约定

- `user/`：给使用者的操作说明。
- `reference/`：接口、数据格式和能力边界。
- `development/`：架构、开发规范、当前状态与发布验收。
- `archive/`：历史记录、早期计划与离线评测报告，不作为当前操作指令。
- `screenshots/`：现有界面截图。

同一事实只指定一个维护位置：配置字段在配置指南，当前状态与路线在项目状态。
