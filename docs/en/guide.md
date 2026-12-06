# WingScribe 4.1.0 user guide

[English README](../../README.en.md) · [中文文档总览](../README.md)

Follow [Install on Windows](#install-on-windows) for a new installation, or [Upgrade from 2.3.1 or 3.0.x](#upgrade-from-231-or-30x) if you have an existing library. For a shoot already on disk, use [Scan and correct species](#scan-and-correct-species) to build a gallery, or [Cull a JPEG burst](#cull-a-jpeg-burst) to review photographs. For macOS Apple Silicon (`MPS`), see [macOS deployment guide](../user/macos.md).

## Install on Windows

Download the files from the [4.1.0 release](https://github.com/jiangyuyi/wingscribe/releases/tag/v4.1.0). The CPU edition is one EXE. The GPU edition contains the EXE and all `WingScribe-Setup-GPU-4.1.0-N.bin` parts. Keep the original names and put the parts in one directory. The accompanying `.sha256.json` for your edition lists each file's size and SHA-256 (`Get-FileHash -Algorithm SHA256 <filename>` in PowerShell).

Run the EXE. Setup includes embedded Python, ExifTool, and YOLO26n weights. It checks directory write permissions directly on the directory page and verifies Microsoft Visual C++ x64 v14 runtime (`14.51.36247` tested minimum), prompting interactively if missing.

Start WingScribe from the desktop or Start menu shortcut. Your default browser opens automatically once the local server binds (`/settings` on first run, `/` once configured). BioCLIP weights are fetched on first local recognition; pinned `bioclip-2` downloads directly from the configured HuggingFace mirror with resume support and full SHA-256 verification. Encoded text features are cached under `data/models/text_cache/*.pt` so subsequent runs start rapidly offline.

## Upgrade from 2.3.1 or 3.0.x

1. Stop active processing and culling tasks, then close WingScribe and any process using its database. Record your `settings.yaml`, `secrets.yaml`, output directory, and SQLite database paths.
2. Back up configuration files and your SQLite database outside the installation directory. Back up photo sources separately.
3. Install 4.1.0 into a **new, empty directory** (when upgrading 3.0.x/4.0.0, install the same CPU or GPU variant after backing up). If setup detects a legacy uninstall log, pick a fresh directory.
4. For a fresh start, keep the prefilled per-user database path (`%LOCALAPPDATA%\WingScribe\data\wingscribe.db`) and test on a small copy folder first.
5. To keep historical labels:
   - From **2.3.1 or older IOC databases**: run the preview and `migrate_avilist.py --apply` flow in [Species catalogue and migration](#species-catalogue-and-migration).
   - From **3.0.0 / 3.0.1 (`AviList-v2025b`)**: run the explicit `--upgrade-from AviList-v2025b --apply` migration below and update `taxonomy_catalogue_path` to `data/references/avilist-v2026.csv` before using China region filtering.

## Configure paths and recognition

Open **设置** (`/settings`), switch between Dark/Light studio themes in the navbar if desired, and configure:

- **照片来源目录** (`paths.sources`): Add one or more absolute source folders (local disks or mounted NAS shares), toggle `启用` (`enabled`) / `递归子目录` (`recursive`), and optionally specify a folder regex `structure_pattern`.
- **输出目录** (`paths.output.root_dir`) & **SQLite 数据库路径** (`paths.db_path`): Use the native **浏览** dialog, or use the automatic in-browser directory/file picker (`GET /api/config/fs_list`) when running in a headless/non-interactive session. The database picker accepts either an existing `.db`/`.sqlite` file or a new filename. On new installations, `db_path` defaults to `%LOCALAPPDATA%\WingScribe\data\wingscribe.db` (Windows) so uninstalling the app preserves your library.

Most settings—including sources, output paths, models, `processing.device`, `recognition.local.inference_batch_size`, and Dongniao credentials (saved separately to `config/secrets.yaml`)—**hot-reload immediately on save** (clearing the idle shared `ModelPool` automatically if model settings changed). Only changing `web.host`, `web.port`, or `paths.db_path` requires clicking **立即重启服务**.

Example `config/settings.yaml`:

```yaml
paths:
  sources:
    - path: "D:/BirdPhotos/Originals"
      recursive: true
      enabled: true
  output:
    root_dir: "D:/BirdPhotos/Archive"
    structure_template: "{source_structure}/{filename}_{species_cn}_{confidence}"
    write_back_to_source: false
  db_path: "data/db/wingscribe.db"
  taxonomy_catalogue_path: "data/references/avilist-v2026.csv"
processing:
  device: "auto"  # auto | cuda | mps | cpu
recognition:
  mode: "local"   # local | dongniao
  region_filter: "auto"  # auto | china | global | null
  local:
    model_type: "bioclip-2"  # bioclip-2 | bioclip-2.5-vith14 | bioclip
    inference_batch_size: 16
web:
  host: "127.0.0.1"
  port: 8000
```

`paths.output.write_back_to_source` (default `false`) uniformly controls whether metadata is written back to **original photos** for **both** automated pipeline archiving and manual species corrections. Keep it `false` while testing or if you share files with the `/culling` SHA-256 decision cache.

### Folder selection on `/admin`

The Web UI exposes folder-tree selection (`按目录选择`; the date-range UI tab is hidden in this release):

- **Include subfolders (`包含子目录`) checked**: Selecting a parent selects its entire subtree lazily without eagerly listing a large NAS. Unchecking a child excludes that subtree (`排除：...`) and shows a mixed `−` state on ancestors while keeping the parent's direct photos included. Deeper descendants can still be re-included explicitly.
- **Unchecked**: Folders are independent and only direct photos in checked folders are processed.
- Recursive and non-recursive selections are remembered separately until page refresh; verify the summary textarea above the tree before starting. Running tasks snapshot their rules and report a two-phase progress bar (`正在扫描...` with `—` percent until total file count is fixed, then `processed/total`).

### Archive naming templates

`{source_structure}` preserves the relative directory hierarchy below the source; `{filename}` is the original stem; `{species_sci}`, `{species_cn}`, `{confidence}`, `{date}`, `{year}`, `{month}`, `{day}`, and `{location}` are populated from detection and path metadata.

## Scan and correct species

1. Put a small batch of JPEG copies in a dated folder such as `20261001_公园`. In `/admin`, select the folder in the tree and click **开始处理**. Watch real-time WebSocket logs or click **停止任务** for cooperative shutdown after active photos finish.
2. Open the gallery (`/`) to switch between **照片墙** (Photo Grid) and **鸟种图鉴** (Species Life-List), filter by confirmation status / text (single Chinese character searches supported) / taxonomy tree / date / location, or inspect full-size crops, originals, and EXIF in the fullscreen Lightbox.
3. Click **确认 AI 识别正确** or **修正鸟种名称** (single or multi-select batch edit). A progress overlay prevents duplicate submissions while database records, archived filenames, and EXIF metadata are updated.

From a source checkout, CLI batch runs support both folder selection and historical date-range filtering:

```powershell
# Full / incremental scan of all enabled sources
python src/pipeline_runner.py

# Specific folders (--no-recursive disables subfolder recursion)
python src/pipeline_runner.py --folders "D:/BirdPhotos/Originals/20261001" --no-recursive

# Date range filter (YYYYMMDD; cannot combine with --folders)
python src/pipeline_runner.py --start-date 20260101 --end-date 20260131
```

## Cull a JPEG burst

Open **选片** (`/culling`) from the gallery. Pick an enabled source and optional subfolder, adjust max gap (seconds) and max burst span (seconds), and start analysis. Reopen saved analyses from the sidebar:

- Keyboard navigation (`←`/`→`, `1`/`2`/`3`, `Space`/`B`/`K`/`U`/`R`), synchronized 100% zoom/pan, and A-B blink comparison, with auto-saving **保留** (Keep), **待定** (Undecided), **拒绝** (Reject) decisions, subject-box overrides, and group split/merge revisions.
- **Keepers -> Recognize & Archive**: Click **识别并归档保留片** (`run_from_culling`) to send kept photos straight into YOLO box reuse (skipping `blur_threshold` filtering) and BioCLIP/Dongniao archiving.
- **Quarantine & Restore**: Click **预览拒绝原片清单** to review rejected original JPEGs, then confirm moving them into `.wingscribe-quarantine/<operation-id>/` on the same source. Items can be restored back to their original paths from **隔离历史**.

## Species catalogue and migration

WingScribe 4.1.0 defaults to **AviList v2026** (11,172 species; see [avilist-v2026.json](../../data/references/avilist-v2026.json)) and restores **Avibase China filtering** (**1,539 species** combining CN, Taiwan, Hong Kong, and Macau checklists; see [china-avilist-v2026.json](../../data/references/china-avilist-v2026.json)).

- `recognition.region_filter: auto` uses global candidates if a photo's location text matches the foreign dictionary (`config/dictionaries/foreign_countries.txt`), and China candidates otherwise (including blank/Unknown). `china` forces China; `global` or legacy `null` forces all 11,172 species. Regional restriction applies only to `local` inference (`dongniao` rejects `china`/`auto` explicitly).
- Previewing regional recheck on an existing DB (read-only): `python -m scripts.preview_regional_recheck --database data/db/wingscribe.db --output data/backups/regional-preview.json` (on installed Windows runtime: `.\python\python.exe scripts/preview_regional_recheck.py ...`).

To migrate an older database explicitly (stop the server first):

```powershell
# From 2.3.1 / unversioned IOC database (preview then apply):
python scripts/migrate_avilist.py --database data/db/wingscribe.db --report data/backups/avilist-preview.json
python scripts/migrate_avilist.py --database data/db/wingscribe.db --apply --backup-dir data/backups --report data/backups/avilist-migration.json

# From 3.0.0 / 3.0.1 AviList-v2025b database:
python scripts/migrate_avilist.py --database data/db/wingscribe.db --upgrade-from AviList-v2025b --apply --backup-dir data/backups --report data/backups/avilist-2026-upgrade.json
```

All migrations preserve existing photo labels and manual corrections untouched, archive prior taxonomy tables/history, and create verified SQLite backups (`pre_schema_backup` / `backup_path`).

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| First run shows `/settings` or API returns 409 | Configure valid source + output directories, save, and restart only if port/host/DB changed. |
| First recognition takes longer | First run may download BioCLIP2 weights and encode candidate text features once into `data/models/text_cache/*.pt`. |
| CUDA / MPS or out-of-memory error | Lower `recognition.local.inference_batch_size` (default `16`) in `/settings`, run `python scripts/check_gpu.py`, or switch `processing.device` to `cpu`. |
| Metadata read/write errors | Check `exiftool -ver` (or macOS Homebrew `exiftool` / Windows bundled `installer/tools/exiftool.exe`). |
| Native browse dialog does not open | Headless/non-interactive desktop sessions automatically fall back to the built-in dark-studio Web directory picker. |
| Need a backup | Stop active tasks and back up your SQLite database directory, `config/` files, sources, outputs, and `.wingscribe-quarantine/`. |
