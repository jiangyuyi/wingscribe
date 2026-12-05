# 开发、测试与文档维护

协作约定以根目录 [AGENTS.md](../../AGENTS.md) 为准。先按 [环境说明](environment.md) 安装锁定依赖并激活对应 Python 环境，在仓库根目录运行：

```powershell
python -m pytest
python -m pytest tests/test_path_parser.py -v
```

`pytest.ini` 配置了严格标记（`--strict-markers`）并默认排除 `tests/packaging/`，以确保日常 TDD 快速反馈。需要统计分支覆盖率时显式传入 `--cov=src --cov-branch --cov-report=term-missing`；安装器安全校验单独运行 `python -m pytest tests/packaging`。行为变更需补相应测试；安装器变更另外执行 [构建说明](../../installer/README.md) 与 [发布验收](release-checklist.md)。

## 文档变更规则

1. 使用说明对照真实入口、参数和配置读取位置，不从旧 AI 回复复制“已支持”结论。
2. 当前问题只维护 [项目状态](status.md)，已完成计划不再作为活动上下文。
3. 新实验记录包含日期、数据/候选集标识、方法、指标和限制；生产接入状态明确写出。
4. 移动文档时更新仓库链接、发布工作流中的文档链接和文档索引。
5. 历史证据归档并加提示；已替代的一次性命令和重复草案可删除，在迁移记录说明去向。
6. 原始对话和本地资料先确认归属；不要把里面的私人路径、账号信息或未经验证的建议扩散到现行指南。

本轮文档整理使用本地文件工具和源码核查即可，无需安装额外 skill 或引入文档生成依赖。

## 关键工程约定与防回归清单

后续开发与 Bug 修复需严格遵守以下前后端耦合边界，避免局部修改遗漏关联入口：

1. **设置项前后端同步**：Web 设置页由后端 schema [config_helpers.py](../../src/web/config_helpers.py) 与前端 [settings.js](../../src/web/static/js/settings.js)（`buildInitialValues`、`renderAllForms`、`buildSavePayload.typeMap`）共同维护；新增或修改配置项时，须同步更新四处：`config_helpers.py`、`settings.js`、`config/settings.example.yaml` 与 [配置指南](../user/configuration.md)，并在 `tests/test_web_config_helpers.py` 加回归断言。
2. **静态脚本缓存破除**：`/lib/` 静态资源无内容哈希构建流程；修改 `src/web/static/js/*.js` 或 `css/*.css` 时，务必同步更新对应 Jinja 模板里的 `?v=...` 查询参数，防止用户浏览器 F5 仍命中旧缓存。
3. **原生 DOM 拼接安全**：禁用拼接不可信字符串的 `innerHTML`；使用原生 `Element.prototype.append(...)` 时禁止直接传入三元表达式产生的 `null`（会被 DOM 转成字面文本 `"null"`），应改用条件分支或 `window.WS.el()`（由 `tests/test_gallery_page_js.cjs` 守护）。
4. **ExifTool 与目录浏览统一边界**：任何外部工具探活都应复用 `ExifWriter._resolve_exiftool()`（`src/utils/env_check.py` 与 `ExifWriter` 共用）；Windows 原生系统弹窗通过 `native_picker.is_interactive_desktop()` + `TopMost` + `_picker_lock` 防挂死，非交互环境自动返回 `fallback: "web"` 由前端切换 `/api/config/fs_list`。
5. **SQLite 与 `pandas` 延迟导入边界**：禁止在 `src/` 其他模块散落裸写 `sqlite3.connect()`，统一走 `src/storage/sqlite_conn.py`；禁止在运行时模块顶部 `import pandas`（由 `tests/test_metadata_repositories.py` 守护）。
6. **锁文件强校验边界**：`pyproject.toml`、`uv.lock` 与 `installer/locks/manifest.json` 存在严格 SHA-256 校验（`tests/packaging/test_installer_lock.py`）；在没有 `uv` 同步刷新锁文件的环境中禁止单独改动 `pyproject.toml`。
