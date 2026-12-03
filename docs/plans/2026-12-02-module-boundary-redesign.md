---
Status: active
Owner: CT
Created: 2026-12-02
Last verified: 2026-12-02
Kind: plan
---

# Module boundary redesign plan

## Agent Index

- **Kind:** plan
- **Status:** active
- **Read when:** retiring the Sprawl `[[exception]]` entries, writing module charters, or
  moving shared Python code into lower modules.
- **Search terms:** Sprawl, exceptions, may_import, public entry point, core, compat, barrel.

## Goal

Retire all 85 Sprawl `[[exception]]` entries in `agent-practice-sprawl.toml`. Each one names an
existing import that crossed a module line when the modules were split on 2026-12-02. After this
plan, every import between modules runs in one declared direction, and the charters say so with
`may_import` and `public`.

The plan moves no OCR, job or desktop behavior. Two small Python helpers move to lower modules,
and the frontend gains two index files. Everything else is a change to Sprawl's module map.

## Architecture

### Where the 85 exceptions come from

The exceptions fall into two groups. Most are imports that already run downward and only need a
charter that allows them. Eleven run upward, from a subpackage into shared code that sits in the
package's top-level module.

| Group | Exceptions | Why it exists | How it retires |
| --- | --- | --- | --- |
| Frontend, all downward | 42 | The six new frontend modules had no `may_import` | Declare the order; route `api` and `components` through index files |
| Python root to `jobs`, `desktop_shell`, `uninstall` | 14 | The old-path alias files and `app.py`, `desktop.py`, `__main__.py` import the moved code | New `compat` module for the alias files; the rest is allowed downward |
| Python `routes` to `jobs`, `desktop_shell` | 8 | Route handlers call job and desktop code | Allowed downward |
| Python `jobs` to `sources`, `runtime`, `output`, `statecharts` | 8 | The job pipeline reads inputs and writes outputs | Allowed downward |
| Python root to `testing`, `uninstall` to `desktop_shell` | 2 | `app.py` wires the fake dispatcher; uninstall reads instance records | Allowed by charter |
| Python subpackage to root, upward | 11 | `models`, `constants`, `locations`, `storage` and others sit in the root module | New `core`, `storage` and `model_files` modules below the subpackages |

The eleven upward imports are `jobs` to root (5: `locations`, `model_catalog`, `model_download`,
`models`, `storage`), `uninstall` to root (3: `cache_configuration`, `locations`, `models`),
`desktop_shell` to root (`constants`), `statecharts` to root (`models`) and the package
`scripts` module to root (`_testjobs`).

### Python module map

Modules are listed from top to bottom. A module may import only modules below it. Line counts are
Sprawl source lines on commit `1078b7f`.

| Module | Files | Lines | May import |
| --- | --- | --- | --- |
| `pdomain_ocr_simple_gui` (app) | `app.py`, `__main__.py`, `desktop.py`, `__init__.py` | 953 | everything below |
| `pdomain_ocr_simple_gui.compat` (new) | the 14 old-path alias files, such as `pipeline.py` | 74 | `jobs`, `desktop_shell`, `uninstall` |
| `pdomain_ocr_simple_gui.routes` | `routes/` | 1680 | everything below |
| `jobs`, `desktop_shell`, `uninstall`, `scripts` | their subpackages; `_testjobs.py` joins `scripts` | 1429, 1304, 885, 399 | the modules below; `uninstall` also `desktop_shell` |
| `pdomain_ocr_simple_gui.output` | `output/` | 133 | `storage`, `runtime`, `core` |
| `model_files` (new), `storage` (new), `sources`, `runtime`, `statecharts`, `testing` | `model_download.py` and new `model_cache_status.py`; `storage.py`, `activity_gate.py`, `migration.py`, `recent_projects.py`; the other four subpackages | 507 (about 620 after step 1), 822, 169, 201, 131, 194 | `core` |
| `pdomain_ocr_simple_gui.core` (new) | `models.py`, `constants.py`, `locations.py`, `pathsafety.py`, `model_catalog.py`, `cache_configuration.py`, `app_preferences.py`, `auth.py` | 560, about 580 after step 1 | nothing in the package |

The new Python modules are Sprawl entries that list files by path. No file moves, so every dotted
path that installers, released copies and `pdomain-ops` use keeps working. The alias files must
stay where they are for the same reason, so they get a module of their own instead of moving.
`_testjobs.py` joins the `scripts` module the same way, by file path.

`output` sits above `storage` and `runtime` because `output/artifacts.py` writes with
`storage.write_text_atomic` and `output/config.py` reads `runtime.mode.Mode`. `auth.py` joins
`core` because eight route files import `require_token` from it.

Two imports point upward today and would break the order, so step 1 changes the code they need:

- `storage.py` and four route files, `routes/jobs.py`, `lifecycle.py`, `locations.py` and
  `prefs.py`, import `get_prefs_adapter` from `app.py`. The adapter itself is the global
  `_prefs_adapter` in `app.py`, set by the app's lifespan. About 40 test patches in
  `conftest.py` and eight other test files replace `app._prefs_adapter`. So the global stays in
  `app.py`.

  `app_preferences.py` gains a small provider hook. `get_prefs_adapter()` there calls
  a function that `app.py` registers at import, and that function reads `app._prefs_adapter` at
  call time. Existing patches keep reaching the code. When nothing is registered yet, the hook
  returns `None`, the same answer an unset `_prefs_adapter` gives today; callers already handle
  it. `storage.py` and the four route files call the `app_preferences` function. `app.get_prefs_adapter`
  stays for the tests that import it: `test_cache_prefs.py`, `test_jobs_location_pref.py` and
  `test_prefs_lock_timeout.py`.
- `model_download.py` imports `get_model_cache_status`, `get_layout_cache_files` and
  `incomplete_download_bytes` from `routes/model_cache.py`. Those helpers and their private
  helpers, about 110 lines, move to a new `model_cache_status.py` in `model_files`.
  `routes/model_cache.py` imports them back, so its names stay.

### Frontend module map

The frontend imports in one direction except for one type. `api/pageEditorApi.ts` and
`api/usePageEditor.ts` import the `EngineId` type from `runtime/ocrEngines.ts`, while
`runtime` imports `api/config.ts`. Sprawl does not count these type-only imports, but they form
a cycle that the step 4 rule tools would report. Step 3 moves `EngineId` into `api`, and
`runtime/ocrEngines.ts` re-exports it so its importers do not change. The plan then writes the
order into the charters and adds an index file to the two modules that many others import.

| Module | Lines | May import | Public entry point |
| --- | --- | --- | --- |
| `frontend` (app shell) | 1379 | all frontend modules | none needed |
| `frontend.pages` | 812 | `components`, `statecharts`, `runtime`, `api`, `lib` | the page files |
| `frontend.components` | 2439 | `statecharts`, `runtime`, `api`, `lib` | new `components/index.ts` |
| `frontend.statecharts` | 544 | `runtime`, `api` | the machine files |
| `frontend.runtime` | 109 | `api` | the runtime files |
| `frontend.api` | 753 | nothing in the frontend | new `api/index.ts` |
| `frontend.lib` | 135 | nothing in the frontend | the two helper files |

Sprawl names an import by its target file. Routing `api` and `components` through one index
file each turns 25 file-level exceptions into 7 edges. The other 17 frontend edges stay
file-level and become allowed edges.

### Exceptions after each step

| Step | Change | Exceptions left | Allowed edges added to the baseline |
| --- | --- | --- | --- |
| Start | Commit `1078b7f` | 85 | 0 |
| 1 | Move the prefs adapter and cache-status helpers down | 85 | 0 |
| 2 | Python charters: `core`, `storage`, `model_files`, `compat`, `may_import`, `public` | 42 | at least 42 |
| 3 | Frontend index files and charters | 0 | 24 |
| 4 | Optional: `agent-practice-sprawl rules generate` | 0 | 0 |

In step 2 the 11 upward exceptions disappear because their targets join modules below the
importer. Those imports become about 10 downward edges into `core`, `storage` and `model_files`.
The other 32 Python exceptions become allowed edges that the charters declare. Existing baseline
edges whose target joins a new module also change name, so the step 2 count is a lower bound.

## Tech Stack

- Python 3.11+ package `pdomain_ocr_simple_gui`; tests with pytest.
- React, Vite and TypeScript frontend; tests with vitest; knip checks unused exports.
- Agent Practice Sprawl 0.2.0 in observe mode: `agent-practice-sprawl.toml` and
  `.agent-practice-sprawl/baseline.json`.

## Global Constraints

- No behavior change. `just ci` starts at pytest 1276, vitest 280, e2e-fast 134, smoke 1 and
  packaging 5. A count may grow only by the tests a step adds, and never falls.
- Every existing dotted Python path keeps working: imports, monkeypatch targets and
  `python -m`. Installers, released installs and `pdomain-ops` use them.
- Add no `[[exception]]` entries. The count may only fall.
- The owner approves each charter's `may_import` and `public` before it is committed. This plan
  is that proposal.
- Step 4 adds import-linter and dependency-cruiser as tools. Ask the owner before that step.

## Migration steps

1. **Remove the two upward imports.** Add the provider hook to `app_preferences.py` and
   register it from `app.py`; `_prefs_adapter` stays in `app.py`. Move the three cache-status
   helpers to `model_cache_status.py`. Point `storage.py`, the four route files and
   `model_download.py` at the new homes. Keep the old names importable from `app.py` and
   `routes/model_cache.py`. Before changing code, search the tests for patches of
   `_prefs_adapter`, `get_prefs_adapter` and the `routes.model_cache` helpers, and move any patch
   whose target moves. Commit, then run `just ci`.
2. **Write the Python charters.** Add the `core`, `storage`, `model_files` and `compat` modules
   with file lists, and add `_testjobs.py` to the `scripts` module's paths. Sprawl gives a file
   to the first module that matches, so these entries go before the root module, whose
   `src/**` glob would otherwise claim them. Lower the root module's `budget_lines`, 3418 today,
   to its new size plus 15%. Give every Python module
   `may_import`, `public`, `external` and `exceptions` keys. Set new budgets with init's
   current-size-plus-15% rule. Run `agent-practice-sprawl check`, remove the 43 Python
   `[[exception]]` entries that it reports stale or that the charters now allow, and accept the
   allowed edges with one `accept edges` reason each. Commit, then run `just ci`.
3. **Add the frontend index files and charters.** Move `EngineId` into `api` and re-export it
   from `runtime/ocrEngines.ts`. Create `api/index.ts` and `components/index.ts`. Each one
   re-exports only the names that other modules import today, so knip finds no unused export
   and needs no new ignore rule. Change imports in other modules to the index files. Imports
   inside a module stay direct. Write the frontend charters, remove the 42 frontend exceptions,
   and accept the 24 allowed edges. Commit, then run `just ci`; knip must pass.
4. **Optional, with owner approval: generate the boundary rules.** Run
   `agent-practice-sprawl rules generate` to write the import-linter and dependency-cruiser
   files. Boundary findings start as warnings.

## Test evidence

- `just ci` after each step exits 0. pytest reaches 1277 or more after step 1, and the other
  counts stay as listed.
- `tests/test_moved_module_paths.py` keeps passing; it checks the 14 old paths, their log names
  and `python -m`.
- Step 1 adds a pytest: after patching `app._prefs_adapter`, both `app.get_prefs_adapter()`
  and `app_preferences.get_prefs_adapter()` return the patched adapter. With no provider
  registered, `app_preferences.get_prefs_adapter()` returns `None`. It also checks that
  `routes.model_cache` still exposes the three cache-status helpers as the
  `model_cache_status` functions.
- Step 3 adds no runtime behavior. vitest, the e2e-fast browser tests and knip cover the import
  changes.
- `agent-practice-sprawl check --no-update` after each step reports the exception count in the
  table above, no `edges` or `exceptions` failure, no `charter-mismatch` and no `boundary`
  warning.

## Complexity budget

| Item | Budget | Planned | Over by | Reason |
|---|---|---|---|---|
| New modules or packages | 4 | 4 | 0 | |
| New external services or daemons | 0 | 0 | 0 | |
| New protocols or wire formats | 0 | 0 | 0 | |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | |
| New lines, estimated | 100 | 90 | 0 | |

The four new modules are Sprawl entries, not new packages: `core`, `storage`, `model_files` and
`compat`.

The new lines are the two index files (about 40 lines), the prefs provider hook (about 20
lines), the compatibility imports, the new pytest and the `model_cache_status.py` module
header. The moved cache-status helpers, about 110 lines, leave their old file, so they
add no net lines.

## Library search

not needed: the plan moves existing code and edits Sprawl configuration only.

## Rejected options

- **Move `core` files into a `core/` subpackage.** Installers run `locations`, `constants`,
  `cache_configuration` and `model_download` by dotted path, so each move needs another alias
  file. A file-list module gives the same boundary without them.
- **Sign off the remaining crossings with `ceiling_signoff` or permanent exceptions.** The
  imports already run one way, so declaring that order costs less than keeping 85 entries.
- **Index files for every frontend module.** `pages`, `statecharts`, `runtime` and `lib` have
  few importers; an index there adds files without removing many edges.
