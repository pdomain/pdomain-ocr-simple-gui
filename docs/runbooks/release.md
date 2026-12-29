---
Status: active
Owner: CT
Created: 2026-05-17
Last verified: 2026-12-16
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

1. It builds one wheel, one source distribution, and the Linux x86_64 AppImage
   with its `.sha256` checksum.
2. It checks that each file exists, is not empty, and has the new version.
3. It creates an annotated tag, and pushes `master` and the tag together.
4. It publishes the four files as a GitHub Release.

It does all of this locally: the workflows were removed on 2026-09-13.

In `dist/`, the helper replaces only the files for the version it builds.
Older builds and proof files from Windows tests stay. `just clean` and
`just build-appimage` still delete the whole `dist/` folder.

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

Do not rewrite a published tag. If preflight or the build fails, the helper
stops before it tags or pushes. If the push fails, the helper removes the local
tag. Fix the cause and run the same recipe again. If only the GitHub Release
fails, run the `gh release create` command the helper prints. If a published
artifact or the index publish is wrong, correct the defect and cut a new patch
release.
