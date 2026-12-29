---
Status: active
Owner: CT
Created: 2026-06-14
Last verified: 2026-12-16
Kind: architecture
---

# pdomain-ocr-simple-gui — Module Map

**Last updated:** 2026-12-16

Per-module reference. Each entry gives a one-line responsibility and its
key public surface (types, functions, hooks). Derived from current source.

---

## Backend — `src/pdomain_ocr_simple_gui/`

### Top-level modules

| Module | Responsibility | Key public surface |
|--------|---------------|-------------------|
| `app.py` | FastAPI app factory (route registration, suite route mount, auth middleware, static mount) and lifespan (prefs, dispatcher) | `create_app()` |
| `app_preferences.py` | App-owned preferences adapter separating app settings from suite-wide prefs | `AppPreferencesAdapter` |
| `activity_gate.py` | Server-owned active-operation counter guarding migration and desktop shutdown | `ActivityGate` |
| `auth.py` | Token auth for mutating endpoints; suite middleware | `require_token` (Depends), `suite_token_middleware` |
| `cache_configuration.py` | Model cache root resolution and safe provider-cache validation | `resolve_cache_paths()` |
| `constants.py` | Shared app identity (`APP_ID`) | `APP_ID` |
| `desktop.py` | Desktop GUI launcher entry point (`pdomain-ocr-simple-gui-desktop`) | `main()` |
| `locations.py` | Centralized app-owned config/data/state/cache root resolution and override tracking | `get_locations()` |
| `migration.py` | Safe copy-and-verify app data migration between roots | `MigrationManager` |
| `model_catalog.py` | DocTR and layout model catalog metadata | model descriptors |
| `model_download.py` | Managed model download orchestration and progress tracking | `ModelDownloadManager` |
| `models.py` | Pydantic data models | `ProjectSpec`, `ProjectStatus`, `PageResult`, `AppPrefs` |
| `pathsafety.py` | Path containment and traversal helpers | containment helpers |
| `recent_projects.py` | Record queued projects and remove deleted projects from app preferences | `add_recent_project()`, `remove_recent_project()` |
| `storage.py` | Project storage, canonical page artifacts, and text and JSON exports | `get_projects_root()`, `read_project()`, `write_project()`, `read_page_sidecar()`, `write_page_artifacts()`, `write_combined_outputs()`, `refresh_page_outputs()`, `list_projects()`, `validate_project_id()` |
| `__main__.py` | CLI entry point — `pdomain-ocr-simple-gui [--port N] [--host H]`; registers with the suite through `bootstrap_spa()` before `uvicorn.run()` | `main()` |
| `_testjobs.py` | Test-job signature shared by `purge_test_jobs` and tests: e2e fixture id prefixes and a pytest-tmp source-path check | `TEST_JOB_PREFIX`, `TEST_JOB_PREFIXES`, `is_test_job()`, `is_test_source_path()` |

Compatibility alias modules (`desktop_runtime.py`, `desktop_update_worker.py`, `instance.py`, `job_creation.py`, `job_service.py`, `job_status.py`, `layout_pass.py`, `lifecycle.py`, `page_words.py`, `pipeline.py`, `ports.py`, `startup_page.py`, `uninstall_support.py`, `viewer_images.py`) remain at top level and re-export from `jobs/`, `desktop_shell/`, and `uninstall/` so existing dotted paths and `python -m` invocations keep working (`tests/test_moved_module_paths.py`).

### `jobs/`

| Module | Responsibility | Key public surface |
|--------|---------------|-------------------|
| `job_creation.py` | Validate job inputs and prepare the source, output, and project spec | `CreateJobRequest`, `prepare_job()` |
| `job_service.py` | Per-project OCR reservations, batch limits, and run scheduling | `JobService.create_job()`, `rerun_job()`, `rerun_page()`, `cancel_job()`, `delete_job()` |
| `job_status.py` | Apply the lifecycle statechart and record batch and page progress in project storage | `queued_status()`, `start_batch()`, `update_page_result()`, `finish_batch()` |
| `layout_pass.py` | PP-DocLayout-Plus-L detection on the upright page, passed to `Page.reorganize_page` (word dropping off) | `reorganize_ocr_page()`, `LayoutSession`, `load_layout_detector()`, `detect_page_layout()` |
| `page_words.py` | Read word overlays from current and legacy OCR sidecars | `load_page_words()` |
| `pipeline.py` | Image collection, batch OCR, and shared page processing | `collect_images()`, `run_project()`, `process_ocr_page()`, `extract_words()`, `OCRDispatcher` (Protocol) |
| `viewer_images.py` | Find page scans and cache browser transcodes in the project directory | `resolve_page_image()`, `prepare_viewer_image()` |

### `desktop_shell/`

| Module | Responsibility | Key public surface |
|--------|---------------|-------------------|
| `desktop_runtime.py` | Desktop runtime discovery, instance handshake, and version/update coordination | desktop runtime helpers |
| `desktop_update_worker.py` | Detached update staging, verification, restart, and rollback worker | update worker CLI and helpers |
| `instance.py` | Single-instance lock and authenticated runtime record | instance record helpers |
| `lifecycle.py` | Browser lease tracking, grace timers, and cooperative shutdown | `LifecycleManager` |
| `ports.py` | Held-socket port selection (`--port`, env var, default `12080`) | `PREFERRED_PORT`, port binding helpers |
| `startup_page.py` | Local startup handoff page rendered while the backend initializes | startup page helpers |

### `uninstall/`

| Module | Responsibility | Key public surface |
|--------|---------------|-------------------|
| `support.py` | Safety checks, owned-path verification, and finalization for native uninstalls | uninstall preparation and finalization helpers |

### `routes/`

| Module | Responsibility | Endpoints |
|--------|---------------|-----------|
| `config.py` | Runtime config (deploy mode, device, engine list, CUDA) | `GET /api/config` |
| `job_context.py` | Shared route helpers for resolving job context and active-work guards | internal route helpers |
| `jobs.py` | Job CRUD and HTTP adapter for batch OCR | `POST /api/jobs`, `GET /api/jobs`, `GET /api/jobs/{id}`, `DELETE /api/jobs/{id}`, `POST /api/jobs/{id}/rerun` |
| `lifecycle.py` | Desktop session bootstrap, WebSocket leases, keep-running preference, and quit | `/api/lifecycle/*` |
| `locations.py` | Effective storage roots and data migration status/control | `/api/locations/*` |
| `pages.py` | Per-page sidecar, image streaming, text save, single-page rerun | `GET /api/pages/{id}/{idx}`, `GET .../image`, `PUT .../text`, `POST .../rerun` |
| `prefs.py` | App preferences (recent projects, jobs location, output defaults) | `GET /api/prefs`, `PUT /api/prefs` |
| `updates.py` | Desktop update check, staging, restart, and progress polling | `/api/updates/*` |
| `uploads.py` | File upload source management | `POST /api/uploads`, `DELETE /api/uploads/{id}` |
| `downloads.py` | Job output zip download with content-type filter | `GET /api/jobs/{id}/download` |
| `words.py` | HTTP adapter for word overlays | `GET /api/pages/{id}/{idx}/words` |
| `model_cache.py` | DocTR model cache status + pre-download | `GET /api/models/cache`, `POST /api/models/precache` |

### `sources/`

| Module | Responsibility | Key public surface |
|--------|---------------|-------------------|
| `local_path.py` | Validate and resolve a local filesystem path source against `SOURCE_ROOT_ALLOWLIST`; ZIP size/traversal checks | `LocalPathSource`, `get_allowlist()` |
| `uploaded_files.py` | Resolve the upload staging root and staged file sources | `get_upload_root()`, `UploadedFilesSource` |

### `output/`

| Module | Responsibility | Key public surface |
|--------|---------------|-------------------|
| `config.py` | Resolve and validate output directory; output format config | `OutputConfig`, `resolve_output_dir()`, `OutputConfigError` |
| `artifacts.py` | Store each job's output mode and remove verified managed output | `write_job_output_mode()`, `read_job_output_mode()`, `remove_job_outputs()` |

### `statecharts/`

| Module | Responsibility | Key public surface |
|--------|---------------|-------------------|
| `job_lifecycle.py` | Backend job lifecycle state machine; validate allowed transitions | `JobLifecycleMachine`, `transition_job_state()`, `assert_job_transition()`, `narrow_job_state()`, `aggregate_pages_state()`, `InvalidJobTransition` |

### `runtime/`

| Module | Responsibility | Key public surface |
|--------|---------------|-------------------|
| `mode.py` | App deployment mode detection (local / managed) | `Mode` enum, `read_mode()` |
| `container_detect.py` | Detect whether running inside a container | `detect_containerized()` |
| `ocr_engines.py` | Tesseract/DocTR availability introspection | `OcrEngineStatus`, `detect_tesseract()`, `detect_ocr_engines()`, `is_engine_request_available()` |

### `testing/`

| Module | Responsibility | Key public surface |
|--------|---------------|-------------------|
| `fake_dispatcher.py` | Deterministic fake `OCRDispatcher` for test isolation; every page returns one fixed text with full word geometry | `FakeStageDispatcher` |

### `scripts/`

| Module | Responsibility |
|--------|---------------|
| `purge_test_jobs.py` | Dev utility: remove leaked e2e test jobs (pytest-tmp source, legacy `e2etestjob-`-style id prefix, or empty degenerate job) from the projects, output, and jobs-meta roots; dry-run unless `--apply` |

---

## Frontend — `frontend/src/`

### Pages

| File | Route | Responsibility |
|------|-------|---------------|
| `pages/HomePage.tsx` | `/`, `/new-job` | Source picker + inline job config + recent projects |
| `pages/ResultsPage.tsx` | `/jobs/:id` | Live-polling job status; per-page rows with state |
| `pages/PageViewPage.tsx` | `/jobs/:id/pages/:idx` | Zoomable page image + editable OCR text + save/rerun |
| `pages/ModelDownloadPage.tsx` | `/jobs/model-download` | Starts or retries model downloads and displays file progress from the app's shared query |
| `pages/TesseractHelpPage.tsx` | `/help/tesseract` | Tesseract engine installation guide |

- `pages/usePageEditorShortcuts.ts` registers screen-specific keyboard actions.
- `lib/jobDownloads.ts` defines the ZIP options and URLs shared by the job
  results screen, page editor toolbar, and download shortcuts.

### Components

| File | Responsibility |
|------|---------------|
| `components/SourcePicker.tsx` | Tabbed source selection: local path / file upload / drag-drop |
| `components/JobSourceSelection.tsx` | Chooses which source pickers to show for the runtime profile and current selection |
| `components/JobConfigInline.tsx` | Inline job config form: engine, language, output dir |
| `components/projectName.ts` | Derives the initial project name from a local path or upload identifier |
| `components/CudaSetupGuidance.tsx` | CUDA installation guidance, always shown under Settings > Compute. The help link targets the published guide, `https://github.com/pdomain/pdomain-ocr-simple-gui/blob/master/docs/runbooks/cuda-setup.md` |
| `components/JobsLocationSettings.tsx` | Jobs output location preference panel |
| `components/ModelCacheSettings.tsx` | DocTR model pre-cache status + trigger |
| `components/OutputConfigPanel.tsx` | Output destination selector: next to source, specified path, or managed |
| `components/PageViewerWithZoom.tsx` | Wraps the pdomain-ui `ArtifactViewer` in a CSS-transform zoom layer with fit-to-page default and zoom in/out |
| `components/PageEditorToolbar.tsx` | Renders page navigation, the page indicator, and editor actions with shortcut hints |
| `components/JobPagesTable.tsx` | Displays page status and previews and handles row activation by mouse or keyboard |
| `components/JobOutputActions.tsx` | Copies the output path and displays its confirmation alongside the rerun button |
| `components/BusyButton.tsx` | Ignores clicks while a request runs, and keeps the keyboard focus |
| `components/DeleteJobDialog.tsx` | Asks before a job is deleted, with a separate warning for a job of v0.5.7 or earlier |
| `components/RecentProjectsList.tsx` | Renders the home page's recent projects and opens the selected job |
| `components/ApiTokenSettings.tsx` | Settings panel to view (masked), set, and clear the `pdomain.apiToken` localStorage key |

### API hooks — `api/`

| File | Responsibility | Key exports |
|------|---------------|-------------|
| `api/apiFetch.ts` | Shared fetch wrapper: reads `localStorage["pdomain.apiToken"]` and attaches `Authorization: Bearer` when set | `apiFetch()` |
| `api/recentProjects.ts` | Reads and validates one recent-project snapshot for the home table and source suggestions | `recentProjectsQuery` |
| `api/useOcrJob.ts` | Polls job status through pdomain-ui `useLongJob`. Restarts polling on an accepted rerun and keeps late responses from updating a different job view. | `useOcrJob()`, `OcrJobData`, `UseOcrJobResult`, `JobFetchError` |
| `api/jobRequest.ts` | Sends a job command, gives up after 30 seconds, and returns the reason for a failure | `sendJobRequest()`, `refusalDetail()` |
| `api/useDeleteJob.ts` | Deletes a job and refreshes the jobs list | `useDeleteJob()` |
| `api/usePageEditor.ts` | Owns the editor draft, page queries, and cache updates after saves and reruns | `usePageEditor()` |
| `api/pageEditorApi.ts` | Builds page and image URLs, reads API responses, and sends text edits and reruns | `readPage()`, `readPageJob()`, `readPageWords()`, `pageImageUrl()`, `savePageText()`, `rerunPage()` |
| `api/modelDownload.ts` | Shares model status across the app shell, home, and progress screen. Publishes the start response before polling resumes. | `modelDownloadQuery`, `useModelDownloadStatus()`, `useStartModelDownload()` |
| `api/config.ts` | Single fetch+parse site for `GET /api/config`, consumed by `ConfigContext` and `jobCreationMachine` | `fetchRuntimeConfig()`, `RuntimeConfig`, `OcrEngineConfig` |

### Statecharts — `statecharts/`

| File | Responsibility | Key exports |
|------|---------------|-------------|
| `statecharts/jobCreationMachine.ts` | XState v5 job creation state machine (source selection → config → submit) | `jobCreationMachine` |
| `statecharts/jobCreationBehavior.ts` | Maps job-creation steps to behavior-spec IDs (`B-HOME-*`) and appends them to a behavior trace | `JOB_CREATION_BEHAVIOR`, `JobCreationBehaviorId`, `appendBehaviorTrace()` |
| `statecharts/jobCreationTypes.ts` | Shared types for the machine context and events | `RuntimeProfile`, `ChosenSource`, `JobForm`, `JobCreationContext`, `JobCreationEvent` |

### Runtime — `runtime/`

| File | Responsibility | Key exports |
|------|---------------|-------------|
| `runtime/ConfigContext.tsx` | Provides runtime config and fetch status to the app | `ConfigProvider` |
| `runtime/configHooks.ts` | Reads the shared config and status contexts | `useConfig()`, `useConfigStatus()` |
| `runtime/configState.ts` | Owns the shared context identities and status type | `ConfigCtx`, `StatusCtx`, `ConfigStatus` |
| `runtime/ocrEngines.ts` | Engine availability checks against `/api/config`, DocTR fallback, and Tesseract language normalization | `EngineId`, `engineIsAvailable()`, `availableEngineOptions()`, `normalizeEngine()`, `normalizeEngineLanguage()` |

### App root

| File | Responsibility |
|------|---------------|
| `App.tsx` | `BrowserRouter` + `AppShell` + route tree |
| `appSettings.tsx` | Static settings panel descriptors |
| `appSettingsPanels.tsx` | Compute/update panels, shared device/update configs, device warmup, and update badge |
| `appUiPrefsConfig.ts` | Loads and persists app UI preferences; maps `fontScale` to `ui_prefs.font_scale` and reports persistence failures |

### Utilities — `lib/`

| File | Responsibility |
|------|---------------|
| `lib/testids.ts` | Stable test-ID constants for Playwright; defines the driver contract |
