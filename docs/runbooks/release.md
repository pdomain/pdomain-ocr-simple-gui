---
Status: active
Owner: CT
Created: 2026-05-17
Last verified: 2026-12-29
Kind: runbook
---

# Release runbook

## Agent Index

- **Kind:** runbook
- **Status:** active
- **Read when:** cutting a local release from `master`.
- **Search terms:** release, tag, master, GitHub artifacts, index publish.

## Trigger

Use this runbook only when an owner has authorized a release.

## Preconditions

Start from a clean, up-to-date `master` checkout with release credentials.
The local release helper runs `just ci-slow` before creating a tag. That
preflight includes the real-OCR acceptance test, so the release machine needs
Playwright chromium, the DocTR and layout model weights, and the `tesseract`
binary. It runs on the CPU. If any of them is missing, the preflight fails and
no tag is created.

## Steps

Run exactly one local recipe:

```bash
just release-patch
just release-minor
just release-major
```

The helper works in this order:

1. It records the current commit, then runs the preflight.
2. It builds one wheel, one source archive, and the Linux x86_64 AppImage
   with its `.sha256` checksum.
3. It checks that each file exists, is not empty, and has the new version. It
   stops if a file is missing or if a new commit was made in the meantime.
4. It tags the recorded commit, and pushes that commit and the tag together.
5. It publishes the four files as a GitHub Release.

It does all of this locally: the workflows were removed on 2026-09-13.

The helper does not clear `dist/`. Older builds and proof files from Windows
tests stay. The AppImage name has no version, so each release puts its AppImage
and checksum in `dist/release-<tag>/`. `just clean` and `just build-appimage`
remove only files that this repo builds.

`FORCE=1` skips the clean-tree and branch checks. It still refuses a commit
that is not on `master`.

Publishing to the index is a separate, manual step, with no dispatch and no
scheduled fallback:

```bash
(cd ../pdomain-index-pip && ./scripts/publish-index.sh)
```

## Verification

Confirm the tag, the GitHub Release artifacts, and that the package appears on
the index after running the publish script. The implementation sources are
`scripts/do-release.sh` and `scripts/release-common.sh`.
Before a release that affects Windows, also do the manual
[Windows acceptance run](windows-acceptance.md).

## Rollback

Do not rewrite a published tag. What to do depends on where the helper stopped.
Its last message says which case applies:

- **Preflight or build failed.** Nothing was tagged or pushed. Fix the cause and
  run the same recipe again.
- **Push failed or was interrupted.** The helper asks GitHub whether the tag
  arrived.
  - If the tag is there after a failed push, the helper carries on. After an
    interrupted push, it prints the command that finishes the release.
  - If the tag is not there, the helper removes the local tag. Fix the cause and
    run the same recipe again.
  - If GitHub cannot be reached, the helper keeps the local tag and prints the
    commands to check it. Do not run the recipe again before you have checked.
- **Only the GitHub Release failed.** Run the `gh release create` command that
  the helper prints. Do not run the recipe again: it would make another version.

If a published artifact or the index publish is wrong, correct the defect and
cut a new patch release.
