# Repository Guidelines

## Project Structure & Module Organization
Core application code lives in `src/`, split by responsibility:
- `src/core/`: YOLO detection (`detector.py`), quality/focus scoring (`quality.py`, `focus.py`, `focus_modes.py`), cropping (`processor.py`), culling/quarantine domain (`culling*.py`, `quarantine_paths.py`), and IO/path utilities (`src/core/io/`).
- `src/application/`: culling and recoverable quarantine orchestration (`culling.py`, `quarantine*.py`).
- `src/storage/`: SQLite persistence for asset catalogue, scan observations, archive publication, job locks, culling cache, and quarantine journal.
- `src/recognition/`: local BioCLIP (`inference_local.py`, `model_registry.py`) and Dongniao API (`inference_dongniao.py`).
- `src/metadata/`: AviList/IOC taxonomy handling (`ioc_manager.py`, `avilist.py`, `taxonomy_catalogue.py`), location resolver, and ExifTool writing (`exif_writer.py`).
- `src/web/`: FastAPI app factory (`app.py`), routes (`routes/culling.py`), domain services (`*_service.py`), path helpers, and Jinja templates/static assets.
- `src/utils/`: typed settings validation (`settings.py`), YAML config loader, and environment check.

Production tests live in `tests/` (`test_*.py`), packaging verification tests live in `tests/packaging/`, runtime/config examples are under `config/`, and reference/sample data is in `data/`. Maintenance scripts are in `scripts/`. Windows installer sources are in `installer/`; treat `installer/build-*` artifacts as generated output.

## Build, Test, and Development Commands
- `uv sync --locked --extra cpu` (or `--extra cu128`) and `.\.venv\Scripts\Activate.ps1`: create/activate locked environment.
- `python src/web/app.py`: start the local Web UI (`http://127.0.0.1:8000`).
- `python src/pipeline_runner.py`: run full batch pipeline using `config/settings.yaml`.
- `python -m pytest`: run production test suite (`pytest.ini`).
- `python -m pytest tests/test_path_parser.py -v`: run a focused test file.
- `python -m pytest tests/packaging`: run installer/packaging security checks.
- `cd installer; powershell -ExecutionPolicy Bypass -File .\build.ps1 -Mode cpu -Version 1.0.0; iscc /DAppVersion=1.0.0 .\installer.iss`: build Windows installer.

## Coding Style & Naming Conventions
Use Python 3.11+ with 4-space indentation and PEP 8 naming:
- `snake_case` for functions/variables/files, `PascalCase` for classes, `UPPER_SNAKE_CASE` for constants.
- Keep modules focused by domain (`core`, `application`, `storage`, `recognition`, `metadata`, `web`).
- Prefer type hints for public interfaces and keep logging explicit for pipeline/debug flows.

## Testing Guidelines
Pytest is the standard (`pytest.ini` enforces `--strict-markers`; coverage is run explicitly via `--cov=src --cov-branch`).
- Name tests as `test_*.py`, classes `Test*`, functions `test_*`.
- Use markers when relevant: `unit`, `integration`, `slow`, `packaging`.
- Add/adjust tests with every behavior change, especially in path boundaries, DB transactions, culling/quarantine safety, and metadata flows.

## Maintenance Invariants
Keep these coupled boundaries in sync on every change:
- **Settings fields**: Updating user-configurable settings requires updating `src/web/config_helpers.py`, `src/web/static/js/settings.js` (`buildInitialValues`, `renderAllForms`, `buildSavePayload.typeMap`), `config/settings.example.yaml`, `docs/user/configuration.md`, and `tests/test_web_config_helpers.py`.
- **Static asset cache-busting**: When editing `src/web/static/js/*.js` or `css/*.css`, bump the `?v=...` query string in the Jinja template referencing it.
- **Native DOM safety**: Never pass ternary `null` directly into native `Element.prototype.append()` (it renders `"null"`); prefer conditional `appendChild()` or `window.WS.el()` and avoid `innerHTML` XSS. Guarded by `tests/test_gallery_page_js.cjs`.
- **SQLite, lazy `pandas`, ExifTool & lockfiles**: Route all SQLite connections/backups through `src/storage/sqlite_conn.py`; keep `pandas` lazily imported only inside `src/metadata/legacy_ioc_importer.py` (`tests/test_metadata_repositories.py`); resolve ExifTool via `ExifWriter._resolve_exiftool()` cleanly in both runtime and `src/utils/env_check.py`; never modify `pyproject.toml` without `uv` to regenerate `uv.lock` and `installer/locks/` (`tests/packaging/test_installer_lock.py`).

## Commit & Pull Request Guidelines
Follow the existing commit style seen in history: scoped, short prefixes such as `修复:`, `功能:`, `优化:`, `配置:`, `工具:` plus a concise summary.

For PRs, include:
- What changed and why.
- Linked issue/task (if any).
- Test evidence (`python -m pytest` output or equivalent).
- Screenshots for `src/web/templates/*` or UI behavior changes.

## Documentation Navigation
- Documentation index: [docs/README.md](docs/README.md)
- Architecture & data flow: [docs/development/architecture.md](docs/development/architecture.md)
- Current status & roadmap: [docs/development/status.md](docs/development/status.md)
- Development, testing & doc maintenance: [docs/development/contributing.md](docs/development/contributing.md)

Do not duplicate model versions, settings tables, or task progress here. Historical AI conversations and archived plans under `docs/archive/` are preserved as evidence only, not active operating instructions.
