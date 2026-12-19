# Releasing

Publishing uses PyPI Trusted Publishing (no API token is stored). The workflow
[`release.yml`](../.github/workflows/release.yml) runs only when a GitHub Release is published.

## One-time setup (maintainer)

1. On PyPI, add a *pending publisher* for the project `pipeline-init`:
   owner `nokgc333`, repository `pipeline-init`, workflow `release.yml`, environment `pypi`.
2. On GitHub, create the repository environment `pypi` (optionally require a reviewer).

## Each release

1. Open a `chore: release vX.Y.Z` pull request that sets `version` in `pyproject.toml` and updates
   the install instructions in the README files. Merge it after CI is green.
2. Confirm CI on `main` is green for the merge commit.
3. Create the release from that commit:

   ```bash
   gh release create vX.Y.Z --target <SHA> --title vX.Y.Z --generate-notes --latest
   ```

4. The workflow checks that the tag equals `v` plus the `pyproject.toml` version, builds the sdist
   and wheel with `uv build`, and publishes them. A mismatch fails before anything is published.
5. After the first release, replace the Git install prefix in the README files with `uvx pipeline-init`.

A published version cannot be replaced on PyPI; fix mistakes with a new version.
