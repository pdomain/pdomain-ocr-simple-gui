---
Status: active
Owner: CT
Created: 2026-07-17
Last verified: 2026-11-24
Kind: plan
---

# pdomain-ocr-simple-gui Roadmap

## Agent Index

- **Kind:** plan
- **Status:** active
- **Read when:** deciding what to work on next in `pdomain-ocr-simple-gui`,
  including work that belongs in another repo.
- **Search terms:** roadmap, remaining work, backlog, open priorities, needs
  owner decision, other repos, sibling repos

## Goal

This is the only list of work still open for this app.

- Shipped behavior is in the [architecture overview](architecture/00-overview.md).
- The reason a deferred bet stays deferred is in the [intent map](context/intent-map.md).
- Each open bug file is linked from the [issues index](issues/README.md).

## Architecture

The [overview](architecture/00-overview.md), the
[module map](architecture/module-map.md), and
[runtime flows](architecture/runtime-flows.md) describe the running app.
This roadmap does not restate that design.

## Tech Stack

- Python, FastAPI, and Pydantic run on the server.
- React and TypeScript run on Vite in the browser.
- Tests use Vitest and pytest.
- The tool gate is `uv`, Ruff, and basedpyright.
- The layer table is in the [overview](architecture/00-overview.md).

## Global Constraints

- Keep reusable OCR and dispatch logic upstream.
- Backend and frontend contracts must stay aligned.
- Treat caller-controlled paths and IDs as untrusted.
- Run `AI=1 just ci` before committing.
- Work that belongs in another repo is listed below, and it is not a task for this app.

## Desktop release acceptance

Graphical Windows and Linux installers have native acceptance evidence.
The macOS installer bundle and its acceptance workflow are implemented.
The remaining checks are native macOS install and uninstall and actual
Windows and macOS upgrade and rollback runs. Repeat the Linux installed-wheel
upgrade and rollback on the release candidate and retain the run log.
See the [desktop installation plan](plans/2026-11-15-one-click-desktop.md)
and [desktop update plan](plans/2026-11-20-desktop-updates.md).

The updater uses a local manifest and platform dependency locks. A public
update feed still needs a signing and distribution process.

## Remaining style maintenance

Indented `# ---` step labels remain in `tests/e2e/test_flows.py` and
`tests/e2e/test_click_paths_local_path.py`. Remove that narrow comment-style
residue without changing assertions or test behavior. The earlier statement
that all banners were gone was too broad; the historical #13 ledger row remains
evidence rather than a newly opened issue.

## Owner decision still open

Close or keep the `dep-refresh` issue, and clean up the pull requests it left behind.

Commit `0bb3a4a` on 2026-09-13, at the owner's request, deleted every GitHub workflow, including `.github/workflows/dep-refresh.yml`. No new refresh run can open.

Checked on 2026-11-07, PRs #51 through #55 were still open. Auto-merge was still armed. Their five `dep-refresh/` branches still existed. `delete_branch_on_merge` was still false.

What is left is to close or delete those five pull requests and branches, and to decide whether to close the issue as obsolete.

The issue's earlier fix steps described the deleted workflow and no longer apply. That includes copying the `pdomain-ui` auto-land design.

That design is a historical proposal in `pdomain-ui`. Its owner still has to decide whether to abandon or replace it before anyone implements it.

Do not treat it as the design for this repo.
[Issue](issues/2026-08-08-dep-refresh-cannot-auto-land.md).

Old `.viewer.png` and `.viewer.webp` files can remain in source folders.
`37f3ab9` stores new caches in the project directory and skips old
`.viewer.png` copies during collection. Deleting the leftover files is
still an owner decision.

A full-job rerun drops saved edits and leaves the previous export for pages
that fail. A single-page rerun preserves the edit. Decide what to retain
after a full rerun and whether to refresh download-only mirrors from older
jobs without a saved output directory.
See [runtime flows](architecture/runtime-flows.md#5-job-download).

## Work that belongs in another repo

This app stays a small local OCR consumer. Shared OCR, suite plumbing, and
shared UI stay upstream. That boundary is
[preserved runtime boundaries](decisions/2026-07-13-preserved-runtime-boundaries.md).

These already have a home:

- The predictor-cache lock belongs in `pdomain-ops`. A batch timeout cancels
  the waiting task and does not stop the executor thread. A timed-out batch
  can still race `_predictor_cache`.
  [ocr-container-meta#397](https://github.com/ConcaveTrillion/ocr-container-meta/issues/397).
  Do not patch that cache in this app.

  The desktop Quit dialog can stop OCR jobs between batches. Interrupting a
  batch already running would still require an executor change and a product
  decision. See [decisions](context/decisions.md).
- A richer job catalogue belongs in `@pdomain/pdomain-ui` if the shared jobs
  dock is not enough. The dock already lists, opens, and deletes jobs. This
  app records page count, engine, and a last-opened timestamp when it creates
  a job. It shows that snapshot in the home page's recent projects table.
- Language profiles and engine capability belong in `pdomain-book-tools`
  and `pdomain-ops`. This app only maps `en` to Tesseract `eng`.

  A future profile should separate language, script, engine, model, and
  capability data. Design the capability states upstream: unresolved,
  checking, available, unavailable, and error.

  Still open: who owns the profile, mixed-script policy, who may download a
  model, what managed mode reports, and whether a broader engine such as
  PaddleOCR is justified.

  Tests have to cover missing traineddata, mixed scripts, an engine that
  does not match the profile, managed-mode limits, and fallback.

  The PP-DocLayout-Plus-L pass already ships in this app, in `layout_pass.py`.
  It calls `pdomain_book_tools.layout.get_detector` for
  `pp-doclayout-plus-l`, then `Page.reorganize_page`. The detector stays in
  `pdomain-book-tools`. Do not rebuild it here.
- Ground truth, labeling, training, and synthetic pages belong in the repos
  that already do that work: `pdomain-ocr-labeler-spa`,
  `pdomain-ocr-trainer-spa`, `pdomain-ocr-training`, `pdomain-ocr-synth`,
  and `pdomain-source-data`. Do not add a labeler or a trainer to this app.

  Start with historical-document ground truth, then modern layout. Add
  scene text and handwriting only when those products exist. Evaluate a
  PAGE-XML import before a new annotation format.

  Dataset work has to record license, redistribution, script coverage,
  layout labels, and the train/test split.

Do not start a new repo for any of these until its own condition is true:

- **A hosted service.** This app ships local mode, managed mode, a capability
  token through `PDOMAIN_API_TOKEN`, and managed-mode limits on source and
  output paths. It does not ship hosted persistence, accounts, or a
  production deployment contract. A new service repo waits for an approved
  consumer and an approved threat model.
- **A shared installer repo.** The app's Windows, macOS, and Linux installer
  sources and tests live here. A shared installer repo waits until a second
  app needs the same native installer.
- **A shared behavior-coverage package.** This repo and
  `pdomain-ocr-labeler-spa` each carry `scripts/behavior_coverage.py`.
  Leave the two copies until a third app needs the same gate. If the
  checker is extracted, put it in an existing shared library. Do not make
  a new product repo for it.

## Deferred, and not active work

These stay deferred. None of them are active work.

The constraints are in the [intent map](context/intent-map.md).

- Separate original engine output from the user's edited text. This stays
  in this repo, and it is not a current task. The design stub says it is
  not scheduled. Today the ZIP is built from the output mirror, and saving
  text or rerunning one page refreshes that mirror. Each exported page JSON
  carries the engine text, the word boxes, and any saved edit side by side.
  [Design stub](specs/2026-05-29-download-model.md). The steps that ship
  today are in [runtime flows](architecture/runtime-flows.md).
- Multilingual OCR profiles, the richer catalogue, and hosted deployment.
  Their prospective owners are listed above.

## Where shipped work is recorded

Most former GitHub issues #1 through #34 and #36 through #38 are implemented.
The narrow #13 style residue is listed above. The
[migration ledger](context/github-issue-migration-ledger.md) preserves one row
per issue. Do not reopen completed reports. Shipped test and distribution
constraints are in [architecture](architecture/quality-gates.md).

Retired plans and issues are tombstoned in [decisions](context/decisions.md). There is no `docs/archive/` folder. Retired files stay in git history.
