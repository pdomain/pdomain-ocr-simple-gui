---
Status: active
Owner: CT
Created: 2026-11-13
Last verified: 2026-12-29
Kind: runbook
---

# Windows acceptance run

## Agent Index

- **Kind:** runbook
- **Status:** active
- **Read when:** a release changes anything that can behave differently on
  Windows, or you need to check the installed app on a real Windows machine.
- **Search terms:** Windows, acceptance, Edge, Playwright, standard user,
  windows_acceptance.py, PowerShell, uv tool.

## Trigger

Run this before a release that affects Windows. That means changes to path
handling, startup output, engine detection, file writes, or the web pages.
The release helper cannot run it, because it needs a Windows machine.

`just win-test` runs the same script on a GitHub-hosted Windows runner, headless
in Edge. That run is an administrator on an image that already has the Visual
C++ runtime, so it does not replace this standard-user run.

The script is `scripts/windows_acceptance.py`. It is the maintained version of
the driver proven on 2026-11-13 in
[the Windows GUI proof](../research/2026-11-13-windows-gui-proof.md). It
mirrors `tests/e2e/test_real_ocr_acceptance.py`, but it tests the installed
tool in Microsoft Edge and never imports the app package.

## Preconditions

- Windows 10 or 11 with Microsoft Edge.
- [uv](https://docs.astral.sh/uv/) installed.
- A standard user account, not an administrator. The proof used one, and it
  catches permission and path bugs that an administrator hides.
- The Microsoft Visual C++ Redistributable (x64), so DocTR can load.
  See [README Tier 3](../../README.md#tier-3--manual-install-via-uv).
- Git, Node.js 24 and pnpm 11, to build the web pages.
- A checkout of this repo at the release commit, with its tags. The build takes
  the version from git, and the script uses the fixtures under
  `tests/e2e/fixtures`.

## Steps

Install the release candidate. The package index holds only published versions,
so build the wheel from the checkout and install that file. The index still
supplies the dependencies. Run this in the repo checkout:

```powershell
cd frontend
pnpm.cmd install --frozen-lockfile
pnpm.cmd run build
cd ..
Remove-Item -Recurse -Force C:\Users\Public\rc-wheel -ErrorAction SilentlyContinue
uv build --wheel --out-dir C:\Users\Public\rc-wheel
$wheel = (Get-ChildItem C:\Users\Public\rc-wheel\*.whl).FullName
uv tool install $wheel --reinstall --python 3.13 --index-strategy first-index --index pdomain=https://pdomain.github.io/pdomain-index-pip/simple/
uv tool list
```

Stop if a build step fails. Before you start the checks, compare the version
that `uv tool list` shows for `pdomain-ocr-simple-gui` with the version in the
wheel's file name. They must match, and it must not be the published version.
The commands call `pnpm.cmd` because Windows may refuse to run `pnpm.ps1`.

Run the acceptance script from the repo checkout:

```powershell
uv run --no-project --with playwright python scripts\windows_acceptance.py --out-dir C:\Users\Public\acceptance
```

The run opens a visible Edge window and takes several minutes on a CPU. Do not
use the machine's browser during the run.

Options:

| Option | Default | Use |
|--------|---------|-----|
| `--out-dir` | `windows-acceptance-out` | Where results, screenshots and the server log go. |
| `--fixtures` | `tests/e2e/fixtures` | A directory, a `.png`, or a `.gt.txt`. Each page needs a `.png` and a `.gt.txt`. |
| `--browser-channel` | `msedge` | Playwright browser channel. |
| `--headless` | off | Hide the browser window. |
| `--exe` | search `PATH` | Full path to `pdomain-ocr-simple-gui`. |
| `--skip-text-quality` | off | Smoke runs with fake OCR only. See below. |

The script starts the installed app on a free port, then:

1. Times `/api/config` twice, and checks `/api/suite/prefs` and an unknown
   `/api` path.
2. Uploads the fixture page, runs OCR, and waits for the job to succeed.
3. Checks that the OCR text shares at least 60% of its words with the ground
   truth.
4. Edits and saves the text, then downloads the ZIP of text and JSON.
   The edit must be in the page text, the page JSON `edited_text` and the
   combined text. Windows writes CRLF line endings, so the script converts
   them to LF before it compares.
5. Reruns the page with DocTR and downloads the ZIP again. The edit must
   survive, and the engine output must change.
6. Records whether the Tesseract rerun button is enabled. This is information,
   not a pass condition.

### Check job locks by hand

The script does not cover these cases. Windows treats open and locked files
differently from Linux, so run them before the next release.

Preparation:

1. Make a folder with at least 30 page scans, so that a job runs long enough.
   A fast machine reads about one page a second, so be ready for the steps
   during a job.
   Copying the fixture page under 30 names is enough:

   ```powershell
   New-Item -ItemType Directory -Force C:\Users\Public\scans30
   1..30 | ForEach-Object { Copy-Item tests\e2e\fixtures\known_good_page.png ("C:\Users\Public\scans30\p{0:d2}.png" -f $_) }
   ```

2. Open **Settings > Storage** in the app and note the projects folder. Each job
   has a folder there, named after the last part of the job's web address.
3. Start the app from PowerShell with `pdomain-ocr-simple-gui`. When a check
   needs a second copy, run the same command in a second window. It uses the
   next free port.
4. To see that finished pages are not read again, watch the job page after you
   click **Re-run job**. The page count starts above zero, at the number of
   pages already read, for example **8 / 30 pages complete**.

| Check | Steps | Expected result |
|-------|-------|-----------------|
| Normal run | Run a small job to the end. Look in its folder. | The job says **succeeded**. There is no `run.lock`. |
| Kill the app during a job | Start the long job. When a few pages are done, open another PowerShell window, because the app occupies the first. In it, run `Stop-Process -Force -Id (Get-NetTCPConnection -LocalPort 12080 -State Listen).OwningProcess`, with the port from the address bar. Start the app again and open the job. | The job says **failed**, and that the app stopped. Finished pages are still there. **Re-run job** reads only the others, so the page count starts above zero. |
| Two copies on one folder | Start the long job in the first copy. Open the same job address on the port of the second copy. | The second copy shows **running** and no **Cancel job**. The job finishes normally in the first copy. |
| Cancel, then run again | Save an edit on a finished page of a real job while it runs. Click **Cancel job**, wait, then click **Re-run job**. | The job says **cancelled**, then **succeeded**. The edit is still there, and the page count starts above zero on the second run. |
| Ctrl+C once | Start a job of about six pages and press Ctrl+C once in the PowerShell window. | The app finishes the job, then stops. |
| Ctrl+C twice | Start the long job and press Ctrl+C twice. Start the app again and open the job. | The app stops within about 10 seconds. The job says **failed**, and **Re-run job** works. |
| Delete right after a job | Run a one-page job. Delete it as soon as it says **succeeded**. | The row goes away, and so does the job's folder. |
| Replace a scan, then run again | Start the long job. When page 3 is done, save an edit on it, then click **Cancel job** and wait. Replace `p03.png` with a different image of the same name, using the commands below. Click **Re-run job**. | The job says **succeeded**. Page 3 shows the new image's text, not the old text or the edit, and says that the earlier edit is saved as `p03.old-scan-edit.txt`. That file is in the output folder. |
| Save from a page left open | After the row above, open page 4 in a browser tab and leave it. Replace `p04.png` with a different image of the same name, using the commands below with `p04` in place of `p03`. In that tab, change the text and click **Save edits**, without reloading first. That tab says **This edit may belong to an earlier scan. Check it against the picture.** right after the save. Then open the job in a second tab, click **Re-run all** and wait for **succeeded**. Open page 4 in that second tab, because the first tab does not refresh by itself. | The job says **succeeded**. Page 4 shows the new image's text, not the edit, and says that the earlier edit is saved as `p04.old-scan-edit.txt`. |
| Save from a page left open, after the rerun | Open page 5 in a browser tab and leave it. Replace `p05.png` with a different image of the same name, using the commands below with `p05` in place of `p03`. Open the job in a second tab, click **Re-run all** and wait for **succeeded**. In the first tab, without reloading, change the text and click **Save edits**. Press Ctrl+S twice, then click **This text matches the scan**. | The first save shows **This edit may belong to an earlier scan. Check it against the picture.** beside the new image. Ctrl+S leaves that line. The button removes it. |
| Letters outside the Windows code page | Run a one-page job. On its page, paste `Congreſs λόγος café` into the text, click **Save edits**, then click **Re-run DocTR**. Download **text**. | The save and the rerun work. The page and the text in the ZIP show the three words unchanged. |
| Delete a job left by v0.5.7 | Close every copy of the app. Install v0.5.7 with the command below. Start it; it opens on port 8004. Then start the long job, and close the PowerShell window while the job runs. Install the release candidate again, start it and open that job. Click **Delete job** and confirm. | The job says **running** and offers **Delete job**. After you confirm, the row and the job's folder are gone. The scans are still in `scans30`. |
| Delete while another copy lists jobs | Keep the **Jobs** panel open in the second copy. Delete five finished jobs in the first copy, one after the other. | Each delete works, or shows a clear message and works on the second try. No job folder stays behind. |

To replace `p03.png` with a different image:

```powershell
Add-Type -AssemblyName System.Drawing
$image = New-Object System.Drawing.Bitmap 1200, 400
$draw = [System.Drawing.Graphics]::FromImage($image)
$draw.Clear([System.Drawing.Color]::White)
$draw.DrawString("REPLACED SCAN", (New-Object System.Drawing.Font "Arial", 72), [System.Drawing.Brushes]::Black, 50, 100)
$image.Save("C:\Users\Public\scans30\p03.png", [System.Drawing.Imaging.ImageFormat]::Png)
$draw.Dispose(); $image.Dispose()
```

To install v0.5.7 for the old-job check:

```powershell
uv tool install pdomain-ocr-simple-gui==0.5.7 --reinstall --python 3.13 --index-strategy first-index --index pdomain=https://pdomain.github.io/pdomain-index-pip/simple/
```

Afterwards, install the release candidate again. The check closes a PowerShell
window, so set `$wheel` again first:

```powershell
$wheel = (Get-ChildItem C:\Users\Public\rc-wheel\*.whl).FullName
uv tool install $wheel --reinstall --python 3.13 --index-strategy first-index --index pdomain=https://pdomain.github.io/pdomain-index-pip/simple/
```

If this account had no v0.5.7 jobs before this check, expect the jobs from the
earlier checks to leave the list once v0.5.7 makes a job. The new version then
uses the v0.5.7 projects folder. Their files stay on disk, and they return when
no v0.5.7 job is left.

Write down the Windows version, the app version and the result of each check.
Attach the notes with `results.json`. A failed check stops the release.

### Smoke run on Linux

`--skip-text-quality` skips the two checks that need real OCR output: the word
overlap and the changed engine output after the rerun. Use it only to prove the
script works against the fake OCR engine, never for acceptance. On Linux, start
the check with `PDOMAIN_OCR_FAKE_DISPATCHER=1` and Playwright's own chromium:

```bash
PDOMAIN_OCR_FAKE_DISPATCHER=1 uv run python scripts/windows_acceptance.py --headless --browser-channel chromium --skip-text-quality
```

## Verification

The run passes when the last line is `WINDOWS-ACCEPTANCE PASS` and the exit code
is 0. Any failed check prints `WINDOWS-ACCEPTANCE FAIL` with the check names,
and the exit code is 1. A run with `--skip-text-quality` is a smoke run, not an
acceptance result.

Results go to `--out-dir`:

- `results.json`: every step with timings, every check, and any error.
- `server.log`: the app's output.
- `page-view.png` and `after-rerun.png`: screenshots.
- `zip-after-edit.json`: the text and JSON files from the first export.

Attach `results.json` to the release notes or the issue that asked for the run.

## Rollback

The script changes nothing outside `--out-dir` and the app's own job store. If
a check fails, do not release. Fix the defect and run again. To remove the
install, run `uv tool uninstall pdomain-ocr-simple-gui`.

## Last run

On 2026-12-29 all 12 script checks and all 13 checks by hand passed for commit
`7a8332f`, on Windows 11 build 26200 as a standard user, with Edge and DocTR on
the CPU. A replaced scan of another size was sometimes drawn too small, partly
under the zoom buttons, and an open page drew the old scan's word boxes over
the new picture. Neither changes the saved text.

## Known gaps

- No GPU. The run covers CPU DocTR only.
- No Tesseract. The proof machine had none, so the script records the button
  state and does not test a Tesseract rerun.
- One page, one fixture. The script does not cover multi-page jobs or folder
  sources. The checks by hand do.
- Edge only by default. Other browsers need `--browser-channel`.
- The flow was first proven on 2026-11-13, as recorded in
  [the proof](../research/2026-11-13-windows-gui-proof.md). The script itself
  then passed all 12 checks on Windows 11 as a standard user with Edge and
  real DocTR on the CPU, in 32.7 s, with the pdomain-ops fix branch
  installed. That fix shipped in pdomain-ops 0.12.5, which the app now
  requires. With pdomain-ops 0.12.4 the `suite-prefs-route` check fails,
  because the settings routes do not mount on Windows.
