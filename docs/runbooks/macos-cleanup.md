---
Status: active
Owner: CT
Created: 2026-11-22
Last verified: 2026-11-22
Kind: runbook
---

# Restore a Mac to its pre-OCR install state

Remove each OCR product from the same macOS account that installed it. Keep scans, exported
OCR, and shared dependencies unless you confirm that the install created them and you want
them gone.

## Agent Index

- **Kind:** runbook
- **Status:** active
- **Read when:** recovering a failed macOS OCR install or preparing a clean Mac test.
- **Search terms:** cleanup, uninstall, Mac, Finder, uv, receipt, OCR CLI, OCR Simple GUI.

## Trigger

Use this runbook when uninstall fails or when a test needs a pre-install baseline.

## Preconditions

Use the account and environment that performed the install. Check where that installation
saved scans and output before removing data.

## Steps

### Inventory the installation

1. Choose **Quit OCR Simple GUI** in the app and wait for it to stop. Let any OCR CLI jobs
   finish or cancel them in their terminal. Keep the Mac powered on.
2. In OCR Simple GUI, use **Settings → Storage** to record the effective app, project, output,
   and model paths. Copy scans, projects, and outputs you want to retain somewhere outside those
   roots.
3. Identify the uv installation and every installed tool. Repeat this inventory with any custom
   uv environment variables you used at install time.

   ```sh
   command -v uv
   uv tool list
   uv tool dir
   uv tool dir --bin
   uv python dir
   uv cache dir
   ```

4. Read the GUI receipt before removing the GUI product. It records the launcher paths and dependency
   ownership. Use the original `XDG_DATA_HOME` if setup ran with an override.

   ```sh
   receipt="${XDG_DATA_HOME:-$HOME/.local/share}/pdomain-ocr-simple-gui/installation-manifest.json"
   if [ -f "$receipt" ]; then cat "$receipt"; fi
   ```

### Remove the products

1. Open **Uninstall OCR Simple GUI** from the Applications location recorded in the receipt.
   Review the removal choices. Keep projects and models unless you explicitly want to remove
   those files. If the launcher fails, run the matching release's `uninstall.sh` in Terminal
   and review its prompts.
2. For OCR CLI, open **Install OCR CLI** and choose **Uninstall…** to review its paths and
   remove the CLI. Select the update-settings option if you want to reset it. Shared models
   stay on disk for other OCR tools. If the setup app is unavailable or the CLI executable
   no longer starts, remove the CLI through uv.

   ```sh
   uv tool uninstall pdomain-ocr-cli
   ```

3. If GUI removal fails, retry the native removal before using uv directly. Keep the
   receipt and its `native` directory, which may hold state needed to finish an interrupted
   removal. If native removal still cannot finish and the executable remains, try the terminal command
   `"$(uv tool dir --bin)/pdomain-ocr-simple-gui" --unregister-suite` while the tool
   environment still exists.
   Check its output for registry errors. If unregister fails, keep the receipt for recovery
   and leave the shared registry alone. Once unregister succeeds, remove the environment
   with `uv tool uninstall pdomain-ocr-simple-gui`. Check both
   `/Applications` and `~/Applications` for **OCR Simple GUI.app** and **Uninstall OCR Simple
   GUI.app**. Move only the copies you verified belong to this installation to Trash. A
   relocated or custom install may have different paths in its receipt.
4. Check the uv bin directory for stale `pdomain-ocr`, `pdomain-ocr-simple-gui`, or
   `pdomain-ocr-simple-gui-desktop` entries. Remove a leftover only after confirming that it
   points into the removed environment. Keep the GUI receipt until you have checked its paths
   and dependency records. If manual cleanup is complete, move the receipt and its
   app-owned `native` wrapper directory to Trash.

### Reset app data and shared downloads only when intended

1. To reset GUI data for a clean test, move the app-owned roots recorded in **Storage** to
   Trash after verifying what each directory contains. Check custom locations and any
   `PD_OCR_SIMPLE_GUI_*_ROOT` overrides. Keep external scan folders and exported files.

   If the browser cannot open, print the paths from the installed Python environment before
   removing it.

   ```sh
   "$(uv tool dir)/pdomain-ocr-simple-gui/bin/python" -c \
     'from pdomain_ocr_simple_gui.locations import get_locations; print(get_locations())'
   ```

   For an unmodified install, start by inspecting
   `~/Library/Application Support/pdomain-ocr-simple-gui` and
   `~/Library/Caches/pdomain-ocr-simple-gui`. The configured data root can have
   `projects`, `uploads`, `outputs`, and `jobs` directories. Older installs and
   overrides can put these directories elsewhere. Use the effective path output or a
   pre-install inventory before moving any folder.
   After removing the last OCR Simple GUI copy, check for native window data under
   `~/Library/WebKit/org.pdomain.ocr-simple-gui`,
   `~/Library/Caches/org.pdomain.ocr-simple-gui`, and
   `~/Library/Preferences/org.pdomain.ocr-simple-gui.plist`. Move these to Trash only
   if you also want to reset window settings and cached web data. Keep them if another
   copy of OCR Simple GUI is installed.
2. Remove only OCR model entries that you can identify and that no remaining app uses. Both OCR
   tools can use the same model files. A Hugging Face, DocTR, or Torch cache root can also
   contain other projects' files.
3. Keep uv, its Python runtimes, and its package cache while any remaining tool or project
   uses them. Remove only a component that the receipt or a pre-install inventory proves the
   OCR install added. If the evidence is missing, keep the component. Leave other pdomain
   registrations and settings in place.

   The GUI uninstaller offers **Also remove uv installed by this setup** and
   **Also remove the Python runtime installed by this setup** when it can verify ownership
   and there are no other tools in that uv tool directory. Compare the paths with your
   inventory before selecting them. For manual cleanup, run
   `uv tool list` and `uv python list --only-installed` under the original environment.
   Remove only the exact Python key in the receipt, using
   `uv python uninstall --install-dir "$python_root" -- "$python_key"` with the root and
   key from that receipt. Run `uv cache prune` to clear unused packages while uv still runs.
   To reset a test profile, move its dedicated cache to Trash if it was empty before
   installation. Move the recorded uv and uvx binaries to Trash last, if the receipt shows
   OCR installed them. Leave other uv copies and package-managed installations in place.

## Verification

Open a new terminal and check `uv tool list` if uv remains. The products you removed should
be absent. Check that the corresponding `command -v` calls return no path and the selected
launcher copies are gone. If one OCR product remains, launch it and run OCR on a known page
before removing any more dependencies.

For a fresh-install test, record any preexisting uv, Python, and model cache that you kept.
Use separate empty tool, data, and model directories when the test requires none of those
components to be preinstalled.

## Rollback

Restore anything you moved to Trash before emptying it. Reinstall the original version if a
tool is needed again. Restore project data from the backup you made before cleanup.
