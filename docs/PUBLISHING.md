# Publishing the License SDKs

Maintainer guide for releasing `syftnex-sle` (PyPI) and `syftnex/sle`
(Packagist) from this monorepo. Both packages share one semantic
version and are released together by pushing a stable tag such as
`v1.0.3`.

How a release flows:

1. The tag triggers `.github/workflows/release.yml`.
2. The full CI suite runs (Python 3.10–3.14, PHP 8.1–8.5, package
   validation and install smoke tests). Publishing cannot start unless
   every test passes.
3. The Python wheel and source distribution are built, validated with
   `twine check`, and published to PyPI through Trusted Publishing
   (OIDC). No PyPI API token is stored anywhere.
4. Packagist picks up the new tag through its GitHub integration and
   serves `syftnex/sle` from the root `composer.json`. No upload step
   runs in the workflow.
5. A GitHub Release is created with the wheel, source distribution,
   standalone PHP artifact ZIP and `SHA256SUMS.txt`, with notes taken
   from `CHANGELOG.md`.

## One-time setup

### A. PyPI Trusted Publishing

The project does not need to exist on PyPI first; a *pending* Trusted
Publisher creates it on the first successful publish.

1. Create a PyPI account (or sign in) at <https://pypi.org> and enable
   two-factor authentication. Use an account Syftnex controls.
2. Open <https://pypi.org/manage/account/publishing/> and add a pending
   publisher with exactly these values:

   | Field | Value |
   | --- | --- |
   | PyPI project name | `syftnex-sle` |
   | Owner | `Syftnex` |
   | Repository name | `license-sdk` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

3. In the GitHub repository, open **Settings → Environments** and
   create an environment named `pypi`.
   - Restrict deployment branches and tags to tags matching `v*.*.*`
     (selected branches and tags → add a tag rule `v*.*.*`).
   - Optionally add required reviewers. Reviewers must approve each
     release before the publish job runs; this is a useful final gate
     but will pause the workflow until someone approves.
   - Do not add any secrets to the environment. Trusted Publishing
     uses the short-lived OIDC token GitHub issues to the job, which
     is why the publish job is the only job with `id-token: write`.
4. After the first release, confirm on
   <https://pypi.org/project/syftnex-sle/> that the project exists, the
   version matches the tag, and the publishing page lists the Trusted
   Publisher as used. Add a second Syftnex maintainer as project owner
   so the project does not depend on one account.

If the project already exists on PyPI, add the same Trusted Publisher
under the project's **Settings → Publishing** instead of the pending
publisher form.

### B. Packagist

1. Create a Packagist account at <https://packagist.org> (signing in
   with the Syftnex GitHub account is simplest) and enable
   two-factor authentication.
2. Open <https://packagist.org/packages/submit> and submit the
   repository URL:

   ```text
   https://github.com/Syftnex/license-sdk
   ```

   Packagist reads the root `composer.json`, so the package is
   registered as `syftnex/sle`. Versions come from Git tags; the
   checked-in `composer.json` intentionally has no `version` field.
3. Enable automatic updates. Either:
   - Install the **Packagist** GitHub App / connect the account under
     Packagist **Profile → GitHub** and grant it access to
     `Syftnex/license-sdk`, or
   - Add the webhook Packagist shows on the package page under
     GitHub **Settings → Webhooks** (push events only).

   With the GitHub integration connected, every pushed tag appears on
   Packagist without a manual update.
4. On the package page, confirm:
   - Maintainers include the Syftnex account (add a second maintainer).
   - The latest stable version matches the newest `vX.Y.Z` tag.
   - `composer require syftnex/sle` resolves in a clean project.
5. If a version does not appear, use **Update** on the package page,
   then check the webhook deliveries in GitHub settings. Packagist
   never needs a token in this repository.

Note on distribution contents: `.gitattributes` marks development
files (`python/`, `.github/`, `docs/`, `scripts/`, `examples/`,
`php/tests/`) as `export-ignore`, so the archive Packagist serves
contains the PHP SDK, license and documentation only. Python releases
are built from `python/` by the workflow and are unaffected.

## Release procedure

### 1. Prepare the version

Both SDKs move together, even if only one changed.

1. Set the new version in `python/pyproject.toml` (`version = "X.Y.Z"`)
   and in `python/src/syftnex_sle/__init__.py` (`__version__`).
2. Add a `## [X.Y.Z]` section at the top of `CHANGELOG.md`. These
   notes become the GitHub Release notes, so write them for users.
3. Do not add a `version` field to either `composer.json`. The
   standalone PHP artifact gets its version injected at build time.
4. Verify consistency and run the tests locally:

   ```bash
   python3 scripts/check_versions.py
   cd python/tests && python3 -m unittest discover -v && cd ../..
   php php/tests/run.php
   composer validate --strict
   composer validate --strict --working-dir=php
   ```

5. Commit and push to `main`, and wait for CI to pass.

### 2. Dry run

In GitHub, open **Actions → Release → Run workflow** and keep
**dry_run** enabled. The workflow runs the full test suite, builds and
validates every package, and uploads the artifacts to the run for
inspection. Nothing is published. A manual run with dry run disabled
is rejected on purpose: publishing only happens from a tag.

Download the run artifact and confirm it contains:

```text
pypi/syftnex_sle-X.Y.Z-py3-none-any.whl
pypi/syftnex_sle-X.Y.Z.tar.gz
release/syftnex_sle-X.Y.Z-py3-none-any.whl
release/syftnex_sle-X.Y.Z.tar.gz
release/syftnex-sle-php-X.Y.Z.zip
release/SHA256SUMS.txt
```

### 3. Tag and publish

```bash
git checkout main
git pull
git tag v1.0.3
git push origin v1.0.3
```

Replace `1.0.3` with the version being released. The workflow
validates that the tag matches the package version, runs all tests,
publishes to PyPI, and creates the GitHub Release. Packagist updates
from the tag through its GitHub integration. If the `pypi`
environment has required reviewers, approve the deployment when
prompted.

### 4. Verify the published packages

```bash
python3 -m venv /tmp/sle-check
/tmp/sle-check/bin/pip install syftnex-sle==1.0.3
/tmp/sle-check/bin/python -c "import syftnex_sle; print(syftnex_sle.__version__)"
```

```bash
mkdir /tmp/sle-php-check && cd /tmp/sle-php-check
composer require syftnex/sle:^1.0.3
php -r 'require "vendor/autoload.php";
  var_dump(class_exists("Syftnex\\Sle\\Client"));'
```

Also check the GitHub Release assets and `SHA256SUMS.txt`, and that
the Packagist package page lists the new version.

## Partial failures and retries

Published versions are immutable: PyPI and Packagist never accept the
same version twice, and this workflow never overwrites a published
package or an existing release asset.

- **Tests or build fail before publishing.** Nothing was published.
  Fix the problem, and if the tag was already pushed, delete it
  locally and remotely, then re-tag the fixed commit:

  ```bash
  git tag -d v1.0.3
  git push origin :refs/tags/v1.0.3
  ```

  Only do this while nothing has been published under that version.
- **PyPI publish succeeds, GitHub Release creation fails.** Re-run the
  workflow from the same tag (**Actions → Release → Re-run jobs**).
  The publish job detects that the version is already on PyPI, reports
  it, and skips the upload; the release job then creates or completes
  the GitHub Release, uploading only missing assets.
- **Packagist does not show the new version.** The tag is the source
  of truth. Trigger **Update** on the Packagist package page and check
  the GitHub webhook deliveries. No workflow re-run is needed.
- **A published package is broken.** Do not try to replace it. Fix the
  problem and release a corrective patch version (for example
  `v1.0.4`) through the normal procedure, noting the issue in the
  changelog. On PyPI you may additionally yank the broken version so
  new installs skip it while existing pins keep working.

## Security rules

- Never commit credentials, API tokens or private signing keys. The
  SDKs verify signatures with public keys only; production signing
  keys stay on the SLE server.
- The only test key in this repository is the clearly labelled RFC
  8032 test fixture used by the shared example grant. It must never be
  trusted in production configuration.
- Workflow actions are pinned to immutable commit SHAs. When updating
  an action, update the SHA and its version comment together.
- Publishing runs only from stable `vX.Y.Z` tags in this repository,
  never from pull requests or forks.
