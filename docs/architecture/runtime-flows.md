---
Status: active
Owner: CT
Created: 2026-06-14
Last verified: 2026-11-22
Kind: architecture
---

# pdomain-ocr-simple-gui — Runtime Flows

**Last updated:** 2026-11-22

Step-by-step reference for the major request flows. Each flow shows the
actors involved, the state transitions from `job_lifecycle.py`, and the
on-disk side effects.

---

## State machine reference

`statecharts/job_lifecycle.py` defines all valid job states and transitions.

| State | Meaning |
|-------|---------|
| `new` | Initial state (never persisted; exists only in the machine) |
| `queued` | Job accepted; background task queued |
| `running` | Pipeline is processing pages |
| `succeeded` | All pages processed successfully |
| `failed` | At least one page failed, or the whole job errored |
| `cancelled` | The user cancelled the job, or a desktop quit stopped it |

| Event | Transition |
|-------|-----------|
| `queue` | `new → queued` |
| `start` | `queued → running` |
| `succeed` | `running → succeeded` |
| `fail` | `queued → failed` or `running → failed` |
| `cancel` | `queued/running → cancelled` |
| `rerun_requested` | `succeeded/failed/cancelled → queued` |
| `page_rerun` | `succeeded/failed/cancelled → running` (single-page rerun, via `aggregate_pages_state`) |

`POST /api/jobs/{id}/cancel` requests a stop for one job and leaves the app
running. The quit command's `stop_jobs` option does the same for every active
job; the web page no longer has a button for it. In both cases the pipeline
finishes its current batch, saves completed results, and marks unstarted
pages `cancelled`. A cancelled job or page can be rerun. The server waits
for active writes and other operations before it exits.

With the default desktop settings, the server also exits one minute after
the last window or tab disconnects, once active work finishes. Reconnecting
within that minute cancels the automatic exit.

### Who owns an unfinished job

Copies of the app can share one data folder. The copy that runs a job holds an
operating-system lock on `<projects_root>/<id>/run.lock`. The system frees the
lock when that process ends, even after a crash. After a normal run the app
removes the file.

Every status that this version stores also carries `"run_lock": true` in
`project.json`. v0.5.7 and earlier take no lock, and they drop that mark when
they rewrite the file. The mark therefore tells whether the lock means anything.

When a copy reads a queued or running job that it does not run itself, it checks
the mark, then the lock (`jobs/job_ownership.py`):

- **Mark, lock held:** another live copy owns the job. Nothing changes. Rerun, cancel
  and delete return **409**.
- **Mark, lock free:** the owner is gone. The job and its unread pages become `failed`,
  with an error that says the app stopped. The job can then be rerun or deleted.
- **No mark:** v0.5.7 or earlier wrote the job, and an old copy could still be
  running it. Nothing changes, and rerun, cancel and delete return **409**. If
  no copy holds a lock, the job reply has `left_by_old_version`. The job page
  then offers to delete the job after a warning, and sends
  `DELETE /api/jobs/{id}?old_version_closed=true`.

A request checks the job before it takes the lock, so a refused request leaves
no file behind. It reads the job again once it holds the lock. If the lock cannot
be taken because of a disk error, or because the drive has no file locks, the
request returns **503** with the reason.

---

## 1. Job creation

**Actors:** frontend `jobCreationMachine`, `POST /api/jobs`, `routes/jobs.py`,
`job_service.py`, `job_creation.py`, `sources/`, `storage.py`.

### Frontend state machine

Before the request reaches the backend, the XState `jobCreationMachine`
in `frontend/src/statecharts/jobCreationMachine.ts` drives the home-page
flow:

1. **`loadingConfig`** — fetches `GET /api/config`; branches to
   `choosingSource.managedServer`, `choosingSource.localContainer`, or
   `choosingSource.localHost` depending on the response. A failed fetch goes
   to `configFailed`, which `CONFIG_RETRY` sends back to `loadingConfig`.
2. **`choosingSource`** — user picks a local path or drops/selects files.
   - PATH_CHOSEN event → `configuringJob`
   - FILES_SELECTED event → `uploading`
3. **`uploading`** (upload path) — calls `POST /api/uploads`; on success,
   stores `upload_id` and moves to `configuringJob`.
4. **`configuringJob`** — user adjusts engine, language, output dir.
   SUBMIT_JOB event → `submittingJob`.
5. **`submittingJob`** — calls `POST /api/jobs`; on success, stores
   `project_id` and moves to `submitted` (final state).
   The React Router then navigates to `/jobs/:id`.

### Backend: `POST /api/jobs`

1. `JobService` reserves a batch slot. If all slots are busy, return 429.
2. Call `prepare_job()` after reserving the slot.
3. Detect `Mode` and validate the engine and language.
4. Resolve the source:
   - `upload_id` path: `UploadedFilesSource` materializes the staged upload
     directory. `source_is_folder = False`.
   - `source_path` path (local mode only): `LocalPathSource` validates the
     path against the allowlist. `source_is_folder = path.is_dir()`.
5. Resolve the output directory via `OutputConfig` / `resolve_output_dir()`.
   Write `output_mode.json` sidecar in the jobs-meta dir.
   Steps 4 and 5 run only when the request carries an `output` field. Without
   it, the legacy path uses `source_path` as given and checks that any
   `output_dir` is outside the installed application.
6. Build a `ProjectSpec` (UUID project_id, engine, language, source_path,
   output_dir, normalizations, timestamps).
7. Transition `new → queued` via `assert_job_transition("new", "queue")`.
8. Write `project.json` (spec + status) atomically via `write_project()`.
   - **On-disk:** `<projects_root>/{project_id}/project.json` created.
9. Call `add_recent_project()` to record the queued project in preferences.
   Preference write failures do not stop scheduling.
10. Schedule the service's batch worker as a FastAPI background task.
11. Return 202 `{"project_id": "<uuid>"}`.

### Source-ingestion trust boundary

Local paths and uploaded files enter through different authority boundaries.
`LocalPathSource` is available only in local mode. It resolves a requested path
against `SOURCE_ROOT_ALLOWLIST` (colon-separated allowed roots) before reading a
file or directory. When the allowlist is set, the path must resolve to a strict
child of one root (symlink targets included via `resolve()`). When unset or
empty, any host path is accepted and lifespan logs a warning. Managed mode
accepts an upload identifier instead of granting arbitrary host-path access.

Both ZIP paths validate every member before extraction. A member must remain
inside its temporary or upload root after resolution. Local ZIP materialization
sums declared member sizes before extract and hard-caps total uncompressed size
at **2 GiB** (`SourceTooLarge`). Upload extraction caps at
`PD_OCR_SIMPLE_GUI_UPLOAD_MAX_EXTRACTED_BYTES` (default matches the compressed
upload max), returns **413** when over the cap, and runs extraction in
`asyncio.to_thread`. Uploaded filenames are reduced to their basename, upload
identifiers reject traversal characters, and extracted data stays under the
upload root.

`PDOMAIN_MAX_CONCURRENT_JOBS` caps full-project runs in the app process
(default **3**). Creation and full-job rerun return **429** when all slots are
busy. The service releases the slot when the worker exits or when setup fails.
Single-page reruns use only the per-project reservation.

These controls preserve the local-first convenience without treating browser
input as filesystem authority. Current evidence is in
`sources/local_path.py`, `routes/uploads.py`, `routes/jobs.py`,
`tests/test_sources_local_path.py`, `tests/test_uploads.py`, and
`tests/test_security_auth_token.py`.

---

## 2. OCR pipeline execution

**Actors:** `JobService` (background), `pipeline.run_project`, `job_status`,
`pdomain-ops LocalStageDispatcher`, `pdomain-book-tools`.

This flow runs in the background after job creation returns 202.

1. `collect_images(spec.source_path)` — scans the source directory for
   `.png`, `.jpg`, `.jpeg`, `.tiff`, `.jp2` and related extensions; returns
   a sorted list of `Path` objects. Returns `[]` if the path is missing.

2. Seed initial page list:
   - If no images found: transition `queued → failed` via
     `assert_job_transition(state, "fail")`. Write `project.json` with
     `state=failed` and an error message. Stop.
   - Otherwise: write `project.json` with one `PageResult(state="queued")`
     per image. **On-disk:** `project.json` updated.

3. Call `run_project(spec, dispatcher, _status_callback)`:
   a. Read `project.json`. Transition `queued → running` (event `start`).
      Write updated `project.json`. **On-disk:** `project.json` updated.
   b. Write warm-up progress message: "Loading OCR engine — first run may
      download ~200 MB to ~/.cache/huggingface".
   c. Divide images into chunks of `spec.batch_pages` (default 8).
   d. For each chunk:
      - Mark each page in the chunk `running`. Write `project.json`.
      - Read image bytes from disk.
      - Build `OcrBatchRequest(images, source_identifiers, engine, language, device)`.
      - Call `dispatcher.run_ocr_batch(req)`. This calls
        `LocalStageDispatcher` from `pdomain-ops`, which handles VRAM
        sizing, OOM backoff, and CPU fallback internally.
      - For each returned page dict:
        1. `reorganize_ocr_page(raw, img_path, session=...)` in
           `layout_pass.py`, run off the event loop with
           `asyncio.to_thread`. It runs the PP-DocLayout-Plus-L detector
           (`pp-doclayout-plus-l`, confidence 0.5) on the upright page
           image, then calls `Page.from_dict(raw).reorganize_page(layout=...,
           drop_layout_words=False)` (`pdomain-book-tools`) to group the
           words into lines, paragraphs, and blocks using the detected
           regions. Words are never dropped for falling in a layout
           region. If the image cannot be read or the detector
           cannot load or run, the layout is `None` and reorganize still
           clusters the words. If `Page.from_dict` or `reorganize_page`
           raises, the step falls back to the raw OCR dict.
        2. `apply_text_normalizations(text, ...)` — curly-quote and
           em-dash cleanup (`pdomain-book-tools`).
        3. `build_sidecar_payload(page_dict, text)` — augments the page
           dict with top-level `text`, `width`, `height`, and flat
           `words` array.
        4. `write_page_artifacts(spec, idx, payload, text)` writes the
           page JSON atomically and writes its text. Both are under
           `<project_dir>/pages/`.
        5. `write_output_page_files(spec, idx, ...)` — mirrors `.txt`
           and `.json` into `spec.output_dir`.
           **On-disk:** `<output_dir>/<stem>.txt`, `<output_dir>/<stem>.json`.
        6. Mark page `succeeded`. Write `project.json`.
      - On chunk exception: mark all chunk pages `failed`. Write
        `project.json`. Continue to next chunk.
      - Fire the progress callback after each chunk.

4. After all chunks:
   - Write progress message: "Writing outputs".
   - `write_combined_outputs(spec, status)` reads each page's text once and
     writes the same combined text to `<project_dir>/combined.txt` and the
     export mirror at `<output_dir>/<name>.txt`.
   - Compute terminal event: `succeed` if all pages succeeded, `fail`
     otherwise.
   - Transition `running → succeeded` or `running → failed`. Write final
     `project.json`. **On-disk:** `project.json` updated with terminal state.

5. The service releases the project reservation and batch slot.

### Layout pass

`run_project` creates one `LayoutSession(spec.device)` per job. The session
loads the PP-DocLayout-Plus-L detector on the first page that needs it and
remembers a failed load for the rest of the job, so a missing checkpoint is
not fetched again on every page. A process-wide lock makes `detect` calls run
one at a time, because the `pdomain-book-tools` registry returns one shared
model. The device follows the job choice: `cpu` stays on CPU, and `auto` or
`gpu` use CUDA, then MPS, then CPU.

The dispatcher returns `Page.to_dict()` without the upright pixels, so the
layout pass rebuilds the upright frame. It tries the quarter-turns whose size
matches the OCR page width and height. When more than one matches, it keeps
the turn whose word boxes cover more ink; a tie keeps the earlier turn.

Evidence:

- Code: `src/pdomain_ocr_simple_gui/layout_pass.py`
  (`reorganize_ocr_page`, `LayoutSession`, `load_layout_detector`,
  `_upright_image`), `src/pdomain_ocr_simple_gui/pipeline.py`
  (`run_project`), `src/pdomain_ocr_simple_gui/routes/pages.py`
  (`rerun_page`). Shipped in commit `b6806a2` (v0.5.0).
- Tests: `tests/test_layout_reorg.py`
  (`test_run_project_passes_layout_and_saves_reorganized_text`,
  `test_rotated_90_page_detects_layout_on_the_upright_image`,
  `test_rotated_180_page_detects_layout_on_the_upright_image`,
  `test_small_dark_box_does_not_outvote_the_large_text_box`,
  `test_layout_detect_runs_off_the_event_loop`,
  `test_failed_layout_load_is_not_retried`,
  `test_layout_sessions_detect_one_at_a_time`,
  `test_load_layout_detector_uses_pp_doclayout_plus_l`).
- Verified: 2026-11-07, source and test inspection.

---

## 3. Single-page rerun

**Actors:** `POST /api/pages/{id}/{idx}/rerun`, `JobService`, `job_status`,
and `LocalStageDispatcher`.

A single-page rerun runs inline. A full-job rerun schedules the batch pipeline
and keeps saved edits. For a succeeded job it reads every page again. For a
cancelled or interrupted job it reads only the pages without a result, and finds
the finished ones by file name. Both routes accept succeeded, failed, or
cancelled jobs. Both return **409** while the project has a live OCR reservation.
A queued or running project that another copy owns also returns **409**.

1. Validate the project ID. Load the project and find the page and source
   image. The source can be an image file or a directory.
2. Reserve the project before checking the engine and language. Mark the
   page running in `project.json` after validation succeeds.
3. Call `dispatcher.run_stage("ocr", ...)` for the page. The wait uses
   `PDOMAIN_OCR_BATCH_TIMEOUT_S`.
4. Use `process_ocr_page()` to build OCR text and a sidecar with dimensions
   and word boxes. Keep any `edited_text` from the prior sidecar, including
   an intentionally empty edit.
5. Write the page JSON and text under `<project_dir>/pages/`. The saved edit
   takes precedence in the text file. Refresh the mirrored page JSON and text
   and both combined text files.
6. Record success after the outputs are written. Return a failed `PageResult`
   if OCR or a page write fails. If refreshing the export fails, record the
   failure and return HTTP 500. Recalculate the project state and release the
   reservation. Other queued pages keep the project failed. Other cancelled
   pages keep the project cancelled unless a page has failed.

---

## 4. Page save (ground-truth / text edits)

**Actors:** `PUT /api/pages/{id}/{idx}/text`, `routes/pages.py`,
`storage.py`.

1. Validate `project_id`.
2. Read `project.json`. Confirm the page index exists.
3. Read the page sidecar (best-effort). If absent, seed it with
   `{"page_idx": <idx>}`.
4. Set `sidecar["edited_text"] = body.text`. Set `sidecar["edit_scan"]` to
   `body.scan_sha256`, the hash that came with the page the browser showed.
   Without a value, keep the record that is there. The save does not read the
   scan. `GET /api/pages/{id}/{idx}` sets `unverified_edit` when
   `edit_scan` differs from the scan on disk, and the browser fetches the page
   again after each save. The notice also goes when a save sends the current
   scan's hash, which the browser does not do while the notice shows. The
   line kept for an edit from an earlier version, `unverified_edit`, goes
   only with `confirm: true` and a hash, or when a rerun sets the edit aside.
5. `write_page_artifacts(spec, idx, sidecar, body.text)` writes the page
   JSON atomically and writes its text under `<project_dir>/pages/`.
6. `refresh_page_outputs(spec, idx)` copies the page's canonical `.txt`
   and sidecar into the output mirror and rewrites both combined texts.
   **On-disk:** `<output_dir>/<stem>.txt`, `<output_dir>/<stem>.json`,
   `<output_dir>/<name>.txt`, and `<project_dir>/combined.txt` updated.
7. Return `{"status": "saved"}`.

Save and single-page rerun keep the output mirror in step with the
canonical pages tree, so the ZIP carries the current text. The mirrored
page JSON holds the engine `text` and word boxes, plus `edited_text` once a
user saves an edit. The `GET /api/pages/{id}/{idx}` route surfaces
`edited_text` over `text` when both are present. Separate original and
edited downloads remain deferred. See the intent map and
`docs/specs/2026-05-29-download-model.md`.

---

## 5. Job download

**Actors:** `GET /api/jobs/{id}/download`, `routes/downloads.py`, Results and
Page view download buttons.

1. Parse the `include` query param (default `text,json`). Valid tokens:
   `text`, `json`. Unknown tokens → 400.
2. `_job_output_files(job_id)`:
   - Validate `job_id`.
   - Read `spec.output_dir` from `project.json`.
   - Return `Path(spec.output_dir)` when it is an existing directory.
   - Fall back to `get_locations().outputs_root / job_id` for older jobs
     without an available stored output directory.
   - Return None if nothing found → 404.
3. Build a zip in memory from the **output mirror**. Save and rerun
   refresh the mirror, so it matches the canonical pages tree:
   - Take only files that the job wrote: a page's `.txt` or `.json`, or the
     combined text, when the project directory has its own copy of it. A folder
     that the user chose can hold other files. The `<output_root>/{job_id}`
     fallback belongs to the app, so all of its files are taken.
   - Filter: `.txt` included when `"text" in tokens`; `.json` included
     when `"json" in tokens`.
   - Archive each file with a path relative to the output dir root.
4. Stream the zip as `application/zip` with
   `Content-Disposition: attachment; filename="<job_id>.zip"`.

**Known limits:** a page that fails during a full-job rerun keeps its previous `.txt` and `.json` in the mirror and in both combined
texts. Jobs with no `output_dir` download from `<output_root>/{job_id}`,
which save and rerun do not refresh.

**UI contract:** Results exposes the actions after success in managed mode.
Page view exposes them when loaded, without an output-mode gate. Both offer
two fixed download actions — text (`?include=text`) and
text + JSON (`?include=text,json`) — not include-filter checkboxes.
Both still call this job-level endpoint (whole-job ZIP).

---

## 6. Job deletion

**Actors:** `DELETE /api/jobs/{id}`, `routes/jobs.py`, `storage.py`, `output/artifacts.py`.

1. Validate `project_id`. Return **404** if the project folder does not exist.
2. Check the job, take its lock, and check it again. A job that is running
   returns **409**.
3. Remove the job files while the lock is held. `project.json` goes last, so a
   job that could not be removed fully is still listed. On Windows, wait up to
   half a second for another reader to close a file. If a file still cannot be
   removed, return **503** with the reason.
4. Release the lock, and remove `run.lock` and the empty folder. This comes
   last because Windows cannot remove an open file.
   **On-disk:** `<projects_root>/{project_id}/` removed.
5. `remove_job_outputs(project_id, output_dir, output_mode)` removes the
   mirror only when it matches the verified managed directory for that job.
   It then removes `<jobs_meta_root>/{project_id}/`. This step is best-effort.
6. Call `remove_recent_project()` to remove the entry from preferences.
   Preference write failures do not stop deletion.
7. Return 200 `{"status": "deleted"}`.

After removal of the project and its managed mirror, the download endpoint
returns 404.

---

## Storage paths summary

| Path | Written by |
|------|-----------|
| `<projects_root>/{id}/project.json` | `write_project()` — every state change |
| `<projects_root>/{id}/pages/<name>.json` | `write_page_artifacts()` — per-page OCR and edits |
| `<projects_root>/{id}/pages/<name>.txt` | `write_page_artifacts()` — per-page text |
| `<projects_root>/{id}/run.lock` | `claim_job()` — held while a copy of the app runs or deletes the job, then removed |
| `<projects_root>/{id}/combined.txt` | `write_combined_outputs()` — canonical combined text |
| `<output_dir>/<stem>.txt` | `write_output_page_files()` — per-page mirror |
| `<output_dir>/<stem>.json` | `write_output_page_files()` — per-page mirror |
| `<output_dir>/<name>.txt` | `write_combined_outputs()` — combined mirror |
| `<jobs_meta_root>/{id}/output_mode.json` | `write_job_output_mode()` — job creation |
| `<projects_root>/{id}/<hash>.viewer.webp` | `read_viewer_image()` when the viewer needs a WebP transcode |
| `<projects_root>/{id}/<hash>.viewer.png` | `read_viewer_image()` when the viewer needs a PNG transcode |

`<projects_root>` defaults to `~/.local/share/pdomain-ocr-simple-gui/projects/`.
If `~/.local/share/pdomain-suite/simple-gui/projects/` already holds jobs from
v0.5.7 or earlier, the app keeps using that folder.
Override with `PD_OCR_SIMPLE_GUI_PROJECTS_ROOT` or the `jobs_location` pref.

`<output_dir>` is resolved from `spec.output_dir` (set at job creation).

`<jobs_meta_root>` defaults to `~/.local/share/pdomain-ocr-simple-gui/jobs/`.
Override with `PD_OCR_SIMPLE_GUI_JOBS_META_ROOT`.

`collect_images` keeps `.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`, and the
JPEG 2000 suffixes `.jp2`, `.j2k`, `.jpf`, `.jpx`, and `.jpm`. It skips
`.webp`. It also skips a `<name>.viewer.png` whose name before
`.viewer.png` has an image suffix, so an old copy next to a scan is not a
page. A real scan such as `notes.viewer.png` stays a page. A PNG source is
served unchanged and gets no cache file. WebP quality is lossy q=80. The
original scan is left in place and is what the output ZIP copies. Older
`.viewer.png` and `.viewer.webp` copies can still sit in the source folder.
Deleting them is an owner decision on the [roadmap](../roadmap.md).

---

## See also

- Module reference: `docs/architecture/module-map.md`
- Architecture overview: `docs/architecture/00-overview.md`
- Backend statechart: `src/pdomain_ocr_simple_gui/statecharts/job_lifecycle.py`
- Frontend statechart: `frontend/src/statecharts/jobCreationMachine.ts`

## Storage publication boundaries

Project metadata, page sidecar JSON, and output-mirror JSON publish through
`storage.write_text_atomic`. The writer creates a UUID-named staging file beside
the destination with `O_CREAT | O_EXCL | O_WRONLY` and mode `0666`. The kernel
applies the process umask. A same-directory replacement publishes complete
content without crossing filesystems, and failed publication removes the
staging file. Exclusive creation prevents opening an existing file or following
a staging-path symlink; a name collision retries.

This guarantee does not cover all text output. Per-page TXT and combined TXT
writers still use direct `Path.write_text` calls. Atomic replacement does not
provide a project-wide transaction or serialize every concurrent update.

The [jobs-location decision](../decisions/2026-06-04-jobs-location-setting.md)
records root precedence and switching roots without migrating existing jobs.
The [quality-gate reference](quality-gates.md) records the separate source,
browser, and distribution checks.

### Evidence

- Code: `src/pdomain_ocr_simple_gui/storage.py` (`_open_staged`,
  `write_text_atomic`, `write_project`, `write_page_sidecar`,
  `write_output_page_files`, `write_txt`, `write_combined_txt`).
- Tests: `tests/test_storage.py` (`test_write_text_atomic_replaces_complete_content_onto_final_path`,
  `test_write_text_atomic_cleans_tmp_when_replace_fails`,
  `test_write_project_publishes_via_replace`,
  `test_write_page_sidecar_publishes_via_replace`,
  `test_write_output_page_files_json_publishes_via_replace`).
- Artifacts: project, page, and output-mirror JSON files.
- Verified: 2026-11-13 by source/test inspection; implementation commit
  `79e0892` is an ancestor of migration base `996bc7e`.
