# WingScribe (飞羽志)

[简体中文](README.md) | **English**

WingScribe helps bird photographers work through a shoot on their own computer. It detects birds, crops images, suggests species, writes metadata, and organizes the results in a searchable dark-studio gallery. You can also compare bursts at full resolution, send keepers directly into recognition and archiving, and move rejected JPEGs into a recoverable quarantine.

[Download WingScribe 4.0.0](https://github.com/jiangyuyi/wingscribe/releases/tag/v4.0.0) · [English user guide](docs/en/guide.md) · [Upgrading from 2.3.1 / 3.0.x](docs/en/guide.md#upgrade-from-231-or-30x)

## First run on Windows

1. Download the **CPU** installer for general use, or the **GPU** installer for a compatible NVIDIA graphics card. For GPU, download **every numbered `.bin` part** from the same release and put them beside the `.exe` before starting it.
2. Start WingScribe from its shortcut — your browser opens automatically once the local service is ready (`/settings` on first run, `/` once configured). Under **系统设置** (Settings), select a photo source containing a few JPEG copies and a separate output folder. New installations prefill a writable per-user database path (`%LOCALAPPDATA%\WingScribe\data\wingscribe.db`) preserved across uninstalls. Most settings hot-reload without restarting (only changing `web.host`, `web.port`, or `paths.db_path` requires a restart).
3. Open `/admin` to select folders and start processing (the date-range tab is hidden in the Web UI in this release). The first local BioCLIP2 run downloads pinned weights directly with resumable progress/SHA-256 verification and caches encoded text features to disk for subsequent runs. Open `/` to inspect crops, original photos, EXIF metadata, and batch species corrections, or open `/culling` to review bursts.

The application interface is in Chinese with an offline Dark/Light studio theme. The English guide lists the corresponding on-screen actions. **`paths.output.write_back_to_source` (default `false`) governs both automatic pipeline runs and manual species corrections** so original photos stay untouched unless explicitly enabled.

## What you can do

| Task | How WingScribe handles it |
| --- | --- |
| Identify and archive birds | YOLO26n detects bird subjects. Local BioCLIP2 (plus BioCLIP v1 / experimental 2.5) or Dongniao API ranks species against **AviList v2026** (11,172 global species / 1,539 Avibase China species). |
| Select shoot folders | Lazy directory tree with recursive inheritance, mixed states, subtree exclusions, and two-phase fixed-total progress tracking. |
| Compare a burst | Score the main subject, compare two crops at native resolution with synced zoom and A-B blink, save Keep/Undecided/Reject automatically, and archive keepers directly. |
| Revisit a shoot | SQLite (`WAL`) tracks file versions, scan observations, and regional selection signatures so unchanged analyses can be reused. |
| Review rejects | Save a Reject decision first, preview the exact list, then move files to recoverable `.wingscribe-quarantine/` on the same source. |
| Use a NAS or macOS | Open photos via OS-mounted shares (`/Volumes/...` on macOS, mapped/UNC paths on Windows); keep SQLite on local disk. |

## Run from source

From the repository root, with Python 3.11 or 3.12, `uv`, and ExifTool available:

```powershell
uv sync --locked --extra cpu
.\.venv\Scripts\Activate.ps1
python src/web/app.py --host 127.0.0.1 --port 8000
```

For CUDA 12.8 on Windows/Linux, use `--extra cu128` instead of `--extra cpu`. For macOS Apple Silicon (`MPS`) and Homebrew ExifTool setup, see [macOS deployment guide](docs/user/macos.md). The Web UI has no built-in authentication and binds `127.0.0.1` by default; keep it on localhost or a trusted local network.

## Further reading

The [English guide](docs/en/guide.md) covers installation, upgrades, configuration, folder selection, culling, AviList v2026 migration, CLI batch options, and troubleshooting. For planned multi-language UI options, see the [localization feasibility assessment](docs/en/localization-feasibility.md). The [Chinese documentation index](docs/README.md) links to full architecture notes, engineering status, and historical archives (`docs/archive/` and Git tag `archive/pre-cleanup-2026-11-30`).

WingScribe is released under the [MIT license](LICENSE). Bundled catalogues, regional checklists, and third-party tools keep their own attributions and licenses. Thanks to AviList, Avibase, IOC World Bird List, BioCLIP, Ultralytics, and contributors.
