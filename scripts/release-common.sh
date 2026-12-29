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
#   RELEASE_BUILD             command that writes one wheel and one source archive
#                             to dist/, defaults to just build; ":" for a repo
#                             that ships none
#
# The artifacts are built and checked before anything is tagged or pushed.
# The commit is recorded before preflight; only that commit is tagged and pushed.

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
        if ! pd_is_on_branch "$RELEASE_BRANCH" && ! pd_is_on_branch "origin/$RELEASE_BRANCH"; then
            echo "ERROR: HEAD is not on $RELEASE_BRANCH. FORCE=1 does not release other branches." >&2
            exit 1
        fi
    fi
    release_commit=$(git rev-parse HEAD)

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
    pd_check_release_commit

    if [ "$RELEASE_VERSION_SOURCE" = "uv" ]; then
        git add $RELEASE_VERSION_FILES
        if git diff --cached --quiet; then
            echo "ERROR: uv version did not change release files: $RELEASE_VERSION_FILES" >&2
            exit 1
        fi
        git commit -m "chore: release $VERSION"
        release_commit=$(git rev-parse HEAD)
    fi

    pd_build_release_artifacts

    echo ""
    echo "Creating annotated tag $VERSION..."
    release_stage=tagged
    trap pd_on_exit EXIT
    trap 'exit 129' HUP
    trap 'exit 130' INT
    trap 'exit 143' TERM
    git tag -a "$VERSION" -m "Release $VERSION" "$release_commit"

    push_refs="refs/tags/$VERSION"
    if ! pd_is_on_branch "origin/$RELEASE_BRANCH"; then
        push_refs="$release_commit:refs/heads/$RELEASE_BRANCH $push_refs"
    fi
    create_release="gh release create $VERSION$release_files --generate-notes --verify-tag"

    if [ "$SKIP_PUSH" = "1" ]; then
        release_stage=finished
        echo "INFO: SKIP_PUSH=1; local commit/tag created but not pushed."
        echo "      To publish later:"
        echo "        git push --atomic origin $push_refs"
        echo "        $create_release"
        return 0
    fi

    echo "Pushing $release_commit and exact tag $VERSION to origin..."
    # shellcheck disable=SC2086  # deliberate word splitting over the ref list
    if ! git push --atomic origin $push_refs; then
        # The push can land even when its reply is lost.
        [ "$(pd_remote_tag)" = same ] || exit 1
        echo "WARNING: The push reported a failure, but $VERSION is on origin. Continuing." >&2
    fi
    release_stage=pushed

    # The self-hosted indexes are generated from the release assets, so a
    # release with no assets publishes nothing installable.
    echo "Creating the GitHub Release for $VERSION..."
    # shellcheck disable=SC2086  # deliberate word splitting over the asset list
    gh release create "$VERSION" $release_files --generate-notes --verify-tag || exit 1
    release_stage=finished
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

pd_is_on_branch() {
    git merge-base --is-ancestor "${release_commit:-HEAD}" "$1" 2>/dev/null
}

# Another process can commit here while preflight or the build runs.
pd_check_release_commit() {
    [ "$(git rev-parse HEAD)" = "$release_commit" ] \
        || pd_build_failed "HEAD moved from $release_commit during the release."
}

# Print whether origin has this release's tag: same, different, absent or unknown.
pd_remote_tag() {
    if ! remote_tag=$(git ls-remote origin "refs/tags/$VERSION" 2>/dev/null); then
        echo unknown
    elif [ -z "$remote_tag" ]; then
        echo absent
    elif [ "${remote_tag%%[!0-9a-f]*}" = "$(git rev-parse "refs/tags/$VERSION")" ]; then
        echo same
    else
        echo different
    fi
}

# Tell the user how to continue when the release stops after the tag was made.
pd_on_exit() {
    status=$?
    trap '' HUP INT TERM
    [ "$release_stage" != finished ] || return 0
    git rev-parse -q --verify "refs/tags/$VERSION" >/dev/null || return 0

    remote=same
    [ "$release_stage" = pushed ] || remote=$(pd_remote_tag)
    case "$remote" in
    same)
        echo "ERROR: $VERSION is pushed, but its GitHub Release was not created." >&2
        echo "       Do not run the release again: that would make another version. To finish, run:" >&2
        echo "         $create_release" >&2
        ;;
    unknown)
        echo "ERROR: The push failed, and origin could not be checked. The local tag $VERSION was kept." >&2
        echo "       Do not run the release again yet. First run:" >&2
        echo "         git ls-remote origin refs/tags/$VERSION" >&2
        echo "       If it prints a line, finish with:" >&2
        echo "         $create_release" >&2
        echo "       If it prints nothing, run git tag -d $VERSION and then the release again." >&2
        ;;
    *)
        # A leftover local tag would make the next run skip this version.
        git tag -d "$VERSION" >/dev/null
        if [ "$remote" = different ]; then
            echo "ERROR: origin already has a different $VERSION. The local tag was removed." >&2
        else
            echo "ERROR: Push failed. The local tag $VERSION was removed; fix the cause and run the release again." >&2
        fi
        ;;
    esac
    [ "$status" -ne 0 ] || exit 1
}

pd_build_failed() {
    echo "ERROR: $1" >&2
    echo "       Nothing was tagged or pushed. Fix the cause and run the release again." >&2
    exit 1
}

# Print the one file matching a dist/ pattern that this build wrote.
pd_built_file() {
    found=""
    for f in dist/$1; do
        # An older file with the same version is not from this build.
        if [ ! -e "$f" ] || [ "$build_started" -nt "$f" ]; then continue; fi
        [ -s "$f" ] || pd_build_failed "$f is empty."
        [ -z "$found" ] || pd_build_failed "Expected one $VERSION file like $1, found $found and $f."
        found=$f
    done
    [ -n "$found" ] || pd_build_failed "The build wrote no $VERSION file like $1 to dist/."
    echo "$found"
}

# Build $VERSION and list the files to attach in release_files. Nothing else in
# dist/ is removed: it can also hold older builds and proof files from native
# installer tests. The AppImage name has no version, so it goes in a folder of
# its own and a later release cannot replace it.
pd_build_release_artifacts() {
    release_files=""
    RELEASE_BUILD=${RELEASE_BUILD:-just build}
    if [ "$RELEASE_BUILD" = ":" ]; then
        return 0
    fi

    number=${VERSION#v}
    mkdir -p dist
    build_started=$(mktemp)

    # No tag exists yet, so hatch-vcs is told the version.
    echo "Building release artifacts: $RELEASE_BUILD"
    SETUPTOOLS_SCM_PRETEND_VERSION="$number" sh -c "$RELEASE_BUILD" \
        || pd_build_failed "Release build failed for $VERSION."

    wheel=$(pd_built_file "*-$number-*.whl")
    sdist=$(pd_built_file "*-$number.tar.gz")
    rm -f "$build_started"
    release_files=" $wheel $sdist"

    if [ -x "./installer/build_appimage.sh" ]; then
        staged="dist/release-$VERSION"
        appimage="pdomain-ocr-simple-gui-installer-x86_64.AppImage"
        rm -rf "$staged"
        mkdir "$staged"
        echo "Building AppImage installer with bundled wheel: $wheel"
        ./installer/build_appimage.sh --out "$staged" --wheel "$wheel" || pd_build_failed "AppImage build failed."
        [ -s "$staged/$appimage" ] || pd_build_failed "The AppImage build did not produce $staged/$appimage."
        if command -v sha256sum >/dev/null 2>&1; then
            (cd "$staged" && sha256sum "$appimage" >"$appimage.sha256")
        else
            (cd "$staged" && shasum -a 256 "$appimage" >"$appimage.sha256")
        fi
        release_files="$release_files $staged/$appimage $staged/$appimage.sha256"
    fi

    # The tag must name the source the artifacts came from.
    pd_check_release_commit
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
