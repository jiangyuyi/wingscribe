# 从 WingScribe 2.3.1 或 3.0.x 升级到 3.0.2

1. 在旧版管理页停止扫描，等待正在处理的照片完成，然后关闭 Web 服务及其他访问同一数据库的程序。记下设置中的来源、归档和 SQLite 数据库的实际位置。
2. 把配置目录（包括本机私有的 `settings.yaml` 和 `secrets.yaml`）、关闭应用后的数据库目录及其备份复制到安装目录以外。确认照片来源和归档有独立备份，尤其是放在旧安装目录里的照片。如果使用 NAS，将数据库备份放在本机。保留旧安装，待新版验证通过后再处理旧环境。
3. 选择 CPU 或 NVIDIA GPU 包，安装到新的空目录（从 3.0.0 / 3.0.1 升级请安装同一硬件版本并提前备份配置与数据库）。提示缺少 VC++ x64 时，按提示完成微软运行库安装，关闭其完成窗口后继续。若提示重启，保存工作并重启 Windows，再运行安装器。遇到旧安装目录保护提示时，返回并选择新目录。
4. 从新快捷方式启动，打开 `http://127.0.0.1:8000/settings`。新安装默认在基础设置预填用户本机数据目录数据库路径（卸载后保留）。希望重新整理照片时，选用新的本地数据库和新的输出目录。先选择少量 JPEG 副本作为来源保存，验证识别、归档及选片后再添加主照片目录。
5. 希望保留已有标签时：
   - **2.3.1 或更早未版本化 IOC 库**：先对旧数据库的**副本**做名录迁移预览并检查报告，再运行 `python scripts/migrate_avilist.py --database <db> --apply --backup-dir <backups>` 升级到 AviList v2026。
   - **3.0.0 / 3.0.1 的 `AviList-v2025b` 库**：需运行显式升级 `python scripts/migrate_avilist.py --database <db> --upgrade-from AviList-v2025b --apply --backup-dir <backups>`（安装版将 `python` 替换为 `.\python\python.exe`），并在设置中将 `taxonomy_catalogue_path` 更新为 `data/references/avilist-v2026.csv` 以启用中国区域筛选。具体命令见[名录迁移与回退](taxonomy.md)。

需要回退时，先关闭新版，用旧版及升级前的配置、数据库备份恢复工作。保留新版输出供核对，避免两个版本同时写入同一数据库或输出目录。
