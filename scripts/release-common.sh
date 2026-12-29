#!/usr/bin/env bash
# Shared release driver for pdomain Python repos.
#
# Repo-local scripts/do-release.sh files configure these variables, then call
# pd_release_main:
#   RELEASE_REPO              owner/repo, used only for final release URL text
#   RELEASE_BRANCH            release branch, defaults to master
#   RELEASE_PREFLIGHT         command run before tagging, defaults to just ci-slow
#   RELEASE_VERSION_SOURCE    tags or uv, defaults to tags
#   RELEASE_VERSION_FILES     files committed for RELEASE_VERSION_SOURCE=uv
#   RELEASE_BUILD             command that writes the artifacts to dist/, defaults
#                             to just build; ":" for a repo that ships none
#
# The artifacts are built and checked before anything is tagged or pushed.

set -eu

pd_release_main() {
    BUMP=${BUMP:-minor}
    FORCE=${FORCE:-0}
    SKIP_PUSH=${SKIP_PUSH:-0}
    RELEASE_BRANCH=${RELEASE_BRANCH:-master}
    RELEASE_PREFLIGHT=${RELEASE_PREFLIGHT:-just ci-slow}
    RELEASE_VERSION_SOURCE=${RELEASE_VERSION_SOURCE:-tags}
    RELEASE_VERSION_FILES=${RELEASE_VERSION_FILES:-pyproject.toml uv.lock}

    if [ "$BUMP" != "major" ] && [ "$BUMP" != "minor" ] && [ "$BUMP" != "patch" ]; then
        echo "ERROR: BUMP must be one of: major, minor, patch (got: $BUMP)" >&2
        exit 2
    fi

    if [ "$RELEASE_VERSION_SOURCE" != "tags" ] && [ "$RELEASE_VERSION_SOURCE" != "uv" ]; then
        echo "ERROR: RELEASE_VERSION_SOURCE must be one of: tags, uv" >&2
        exit 2
    fi

    git fetch origin "$RELEASE_BRANCH" --tags --quiet

    if [ "$FORCE" != "1" ]; then
        if [ -n "$(git status --porcelain)" ]; then
            echo "ERROR: Working tree is dirty. Commit or stash changes first." >&2
            echo "       Set FORCE=1 to skip repo-state guards; preflight still runs." >&2
            exit 1
        fi

        CURRENT_BRANCH=$(git rev-parse --abbrev-ref HEAD)
        if [ "$CURRENT_BRANCH" != "$RELEASE_BRANCH" ]; then
            echo "ERROR: Not on $RELEASE_BRANCH (current branch: $CURRENT_BRANCH)." >&2
            echo "       Set FORCE=1 to skip this guard." >&2
            exit 1
        fi

        LOCAL=$(git rev-parse "$RELEASE_BRANCH")
        REMOTE=$(git rev-parse "origin/$RELEASE_BRANCH")
        BASE=$(git merge-base "$RELEASE_BRANCH" "origin/$RELEASE_BRANCH")
        if [ "$LOCAL" != "$REMOTE" ]; then
            if [ "$LOCAL" = "$BASE" ]; then
                echo "ERROR: Local $RELEASE_BRANCH is behind origin/$RELEASE_BRANCH. Pull first." >&2
                exit 1
            elif [ "$REMOTE" = "$BASE" ]; then
                echo "INFO: Local $RELEASE_BRANCH is ahead of origin/$RELEASE_BRANCH and will be pushed."
            else
                echo "ERROR: $RELEASE_BRANCH and origin/$RELEASE_BRANCH have diverged." >&2
                exit 1
            fi
        fi
    else
        echo "WARNING: FORCE=1; skipping repo-state guards. Preflight still runs."
    fi

    if [ "$RELEASE_VERSION_SOURCE" = "uv" ]; then
        echo "Bumping project version with uv: $BUMP"
        uv version --bump "$BUMP"
        VERSION="v$(uv version --short)"
    else
        VERSION=$(pd_next_tag_from_git_tags "$BUMP")
    fi

    if git rev-parse -q --verify "refs/tags/$VERSION" >/dev/null; then
        echo "ERROR: Tag $VERSION already exists. Aborting." >&2
        exit 1
    fi

    echo "Next tag: $VERSION (bump=$BUMP)"
    echo ""
    echo "Running preflight: $RELEASE_PREFLIGHT"
    echo ""
    if [ "${VALIDATE_AGAINST_MASTER:-0}" = "1" ]; then
        if [ -x ./scripts/ci-against-master.sh ]; then
            echo ""
            echo "VALIDATE_AGAINST_MASTER=1: validating against sibling master first..."
            ./scripts/ci-against-master.sh
        else
            echo "WARNING: VALIDATE_AGAINST_MASTER=1 set but scripts/ci-against-master.sh not found; skipping." >&2
        fi
    fi
    if ! sh -c "$RELEASE_PREFLIGHT"; then
        echo "" >&2
        echo "ERROR: Preflight failed. No tag created." >&2
        exit 1
    fi

    if [ "$RELEASE_VERSION_SOURCE" = "uv" ]; then
        git add $RELEASE_VERSION_FILES
        if git diff --cached --quiet; then
            echo "ERROR: uv version did not change release files: $RELEASE_VERSION_FILES" >&2
            exit 1
        fi
        git commit -m "chore: release $VERSION"
    fi

    pd_build_release_artifacts

    echo ""
    echo "Creating annotated tag $VERSION..."
    git tag -a "$VERSION" -m "Release $VERSION"

    create_release="gh release create $VERSION$release_files --generate-notes --verify-tag"

    if [ "$SKIP_PUSH" = "1" ]; then
        echo "INFO: SKIP_PUSH=1; local commit/tag created but not pushed."
        echo "      To publish later:"
        echo "        git push --atomic origin $RELEASE_BRANCH $VERSION"
        echo "        $create_release"
        return 0
    fi

    echo "Pushing $RELEASE_BRANCH and exact tag $VERSION to origin..."
    if ! git push --atomic origin "$RELEASE_BRANCH" "refs/tags/$VERSION"; then
        # A leftover local tag would make the next run skip this version.
        git tag -d "$VERSION" >/dev/null
        echo "ERROR: Push failed. The local tag $VERSION was removed; fix the cause and run the release again." >&2
        exit 1
    fi

    # The self-hosted indexes are generated from the release assets, so a
    # release with no assets publishes nothing installable.
    echo "Creating the GitHub Release for $VERSION..."
    # shellcheck disable=SC2086  # deliberate word splitting over the asset list
    if ! gh release create "$VERSION" $release_files --generate-notes --verify-tag; then
        echo "ERROR: $VERSION is pushed, but its GitHub Release was not created. To finish, run:" >&2
        echo "         $create_release" >&2
        exit 1
    fi
    if [ -z "$release_files" ]; then
        echo "No build artifacts to attach; released the tag alone."
    fi

    # Trigger installer workflow if present.
    # Guard: -f check makes this a no-op in repos that don't have installer.yml.
    # release.yml uses GITHUB_TOKEN to create the Release, which causes GitHub
    # to suppress the `release: published` event; explicit dispatch is the
    # reliable trigger path.
    if [ -f ".github/workflows/installer.yml" ]; then
        echo "Triggering installer (AppImage) workflow for $VERSION..."
        gh workflow run installer.yml --ref "$RELEASE_BRANCH" -f "tag=$VERSION"
    fi

    echo ""
    echo "Released $VERSION."
    if [ -n "${RELEASE_REPO:-}" ]; then
        echo "Release page: https://github.com/$RELEASE_REPO/releases/tag/$VERSION"
    fi
}

pd_build_failed() {
    echo "ERROR: $1" >&2
    echo "       Nothing was tagged or pushed. Fix the build and run the release again." >&2
    exit 1
}

# Build $VERSION into dist/ and list the files to attach in release_files.
# Only this version's files are replaced; dist/ can also hold older builds and
# proof files from native installer tests.
pd_build_release_artifacts() {
    release_files=""
    RELEASE_BUILD=${RELEASE_BUILD:-just build}
    if [ "$RELEASE_BUILD" = ":" ]; then
        return 0
    fi

    number=${VERSION#v}
    appimage="dist/pdomain-ocr-simple-gui-installer-x86_64.AppImage"
    rm -f dist/*-"$number"-*.whl dist/*-"$number".tar.gz dist/*-"$number".tgz \
        "$appimage" "$appimage.sha256" dist/OCR-Simple-GUI-Installer.AppImage

    # No tag exists yet, so hatch-vcs is told the version.
    echo "Building release artifacts: $RELEASE_BUILD"
    SETUPTOOLS_SCM_PRETEND_VERSION="$number" sh -c "$RELEASE_BUILD" \
        || pd_build_failed "Release build failed for $VERSION."

    wheel=""
    for f in dist/*-"$number"-*.whl dist/*-"$number".tar.gz dist/*-"$number".tgz; do
        [ -e "$f" ] || continue
        [ -s "$f" ] || pd_build_failed "$f is empty."
        case "$f" in
        *.whl)
            [ -z "$wheel" ] || pd_build_failed "Expected one $VERSION wheel in dist/, found more."
            wheel=$f
            ;;
        esac
        release_files="$release_files $f"
    done
    [ -n "$release_files" ] || pd_build_failed "The build wrote no $VERSION artifacts to dist/."

    if [ -x "./installer/build_appimage.sh" ]; then
        [ -n "$wheel" ] || pd_build_failed "No $VERSION wheel in dist/ for the AppImage build."
        echo "Building AppImage installer with bundled wheel: $wheel"
        ./installer/build_appimage.sh --out dist --wheel "$wheel" || pd_build_failed "AppImage build failed."
        [ -s "$appimage" ] || pd_build_failed "The AppImage build did not produce $appimage."
        if command -v sha256sum >/dev/null 2>&1; then
            (cd dist && sha256sum "${appimage#dist/}" >"${appimage#dist/}.sha256")
        else
            (cd dist && shasum -a 256 "${appimage#dist/}" >"${appimage#dist/}.sha256")
        fi
        release_files="$release_files $appimage $appimage.sha256"
    fi

    # The tag must name the source the artifacts came from.
    if [ "$FORCE" != "1" ] && [ -n "$(git status --porcelain)" ]; then
        git status --short >&2
        pd_build_failed "The build changed files in the working tree."
    fi
}

pd_next_tag_from_git_tags() {
    bump=$1
    latest=$(git tag --list 'v[0-9]*' --sort=-version:refname \
        | grep -E '^v[0-9]+(\.[0-9]+){0,2}$' \
        | head -1 || true)
    if [ -z "$latest" ]; then
        latest="v0.0.0"
    fi

    echo "Latest stable tag: $latest" >&2

    ver_no_v=${latest#v}
    major=$(echo "$ver_no_v" | awk -F. '{print ($1 == "" ? 0 : $1)}')
    minor=$(echo "$ver_no_v" | awk -F. '{print ($2 == "" ? 0 : $2)}')
    patch=$(echo "$ver_no_v" | awk -F. '{print ($3 == "" ? 0 : $3)}')

    if [ "$bump" = "major" ]; then
        major=$((major + 1)); minor=0; patch=0
    elif [ "$bump" = "minor" ]; then
        minor=$((minor + 1)); patch=0
    else
        patch=$((patch + 1))
    fi

    echo "v$major.$minor.$patch"
}
