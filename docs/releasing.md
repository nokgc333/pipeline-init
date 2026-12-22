# Releasing

Publishing uses PyPI Trusted Publishing (no API token is stored). The workflow
[`release.yml`](../.github/workflows/release.yml) runs only when a GitHub Release is published.

## One-time setup (maintainer)

1. On PyPI (with a 2FA-protected account), check that the name `pipeline-init` is still free, then add a
   *pending publisher*: owner `nokgc333`, repository `pipeline-init`, workflow `release.yml`,
   environment `pypi`. The name is reserved only when the first publish succeeds, which also turns
   the pending publisher into a normal one.
2. On GitHub, create the repository environment `pypi` with a required reviewer and a deployment
   restriction to tags matching `v*`, because an upload cannot be undone.

## Each release

1. Open a `chore: release vX.Y.Z` pull request that sets `version` in `pyproject.toml`, runs `uv lock`
   and commits `uv.lock` (CI uses `uv sync --locked`), and updates the version pins that the docs and
   tests carry (`rev: vX.Y.Z` in the pre-commit examples and `uvx pipeline-init@X.Y.Z`, found with
   `grep -rn "<old version>"`). Keep statements that record what was tested or published under an
   older version (for example the tables in `dcc-check.md`). `README.md` is the PyPI project
   description, so its links must stay absolute (a test enforces it). Merge it after CI is green.
   When CLI output changes, regenerate the quickstart image with `uv run python scripts/make_demo_svg.py`;
   otherwise `--check` and the demo image test fail.
2. Confirm CI on `main` is green for the merge commit.
3. Create the release from that commit:

   ```bash
   gh release create vX.Y.Z --target <SHA> --title vX.Y.Z --generate-notes --latest
   ```

   For a pre-release tag such as `vX.Y.ZrcN`, `pyproject.toml` must contain the same string without `v`,
   and `--latest` must not be used.
4. The workflow checks that the commit is on `main` and that the tag equals `v` plus the
   `pyproject.toml` version, builds the sdist and wheel with `uv build`, and publishes them after the
   `pypi` environment is approved.
5. Check the published version: install it from PyPI in a clean directory and run `--version`,
   `init`, `check` and `doctor`.

## When something fails

The Release and its tag already exist before the workflow runs, so a failed check publishes nothing
to PyPI but leaves the Release behind. A transient upload failure can be retried with "Re-run failed
jobs". A tag or version mismatch cannot be fixed by re-running: release again with the next patch
version. Deleting a Release or tag is a maintainer decision, and a published PyPI version cannot be
replaced.
