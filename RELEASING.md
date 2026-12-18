# CI and releases

## Pull requests

`.tekton/pull-request.yaml` defines the Konflux Pipelines as Code run for PRs
against `main`. It runs `make test` and `make verify`. A separate
`.tekton/sdist-pr.yaml` run builds, install-tests, and uploads the PR candidate.
The unit task fetches dependencies before running tests with
uv offline and without provider credentials. The tests use offline fixtures;
uv offline mode does not enforce network isolation for arbitrary subprocesses.
If network isolation is required, configure and verify tenant egress controls
that still allow loopback tests. No PR task publishes to PyPI.

A Konflux maintainer must register this repository for Pipelines as Code and
verify that a PR triggers the run before making the check required.

The unit task also publishes the coverage report to Codecov from a dedicated
upload step that soft-fails: codecov problems never block CI, and the logs
state clearly whether the upload succeeded, failed, or was skipped. The
upload step alone reads the `ols-codecov-token-lightspeed-agent-base` secret
in the tenant namespace; the test steps run without any Codecov credentials.
A Konflux maintainer must create that secret before the first upload.

## Pushes to main

`.tekton/push.yaml` runs the same unit and verify tasks for every push to
`main`. Its Codecov upload establishes the project coverage baseline for the
repository.

## Test a PR sdist

Konflux builds and install-tests the sdist from the exact PR commit, then
uploads that same archive to Quay as a single-file OCI artifact. For a
pre-merge test in sandbox or OLS, pull it by its immutable OCI digest with
ORAS and install the extracted `.tar.gz`. The OCI reference is not a pip URL.
Use the candidate only for testing; shipped dependencies use the versioned
PyPI sdist URL and SHA-256.

Copy the OCI digest from the `Tested PR sdist` line in the candidate run's
logs. Confirm the SHA in that line matches the PR commit you want to test.
Then run from the sandbox or OLS checkout after setting up its test environment:

```bash
artifact_dir=$(mktemp -d)
oras pull --output "$artifact_dir" \
  'quay.io/openshift-lightspeed/ols-operator-artifacts@sha256:<candidate-digest>'
uv pip install --reinstall "$artifact_dir"/lightspeed_agent_base-*.tar.gz
```

Run the downstream tests in that same environment. If the test harness builds
its own image or syncs dependencies before testing, pass the downloaded tarball
through that harness's dependency override instead; otherwise it may reinstall
the released version.

## Publish a release

Run from a trusted checkout with Python 3.12+, uv, and an authenticated GitHub
CLI. `origin` must be the upstream repository or a writable GitHub fork:

```bash
make publish                 # next patch after the highest stable PyPI release
make publish VERSION=0.2.0   # optional explicit stable version
```

This opens a PR updating `pyproject.toml` and `uv.lock` without changing your
checkout. Wait for Konflux checks and review, then merge the PR. Merging does
not upload to PyPI.

### Preview the release candidate

With `oras` installed, run:

```bash
make publish-pypi-from-quay DRY_RUN=1
```

The target finds the release
PR merged at the tip of upstream `main`, checks that the PR head passed the
Konflux sdist check, and resolves its Quay candidate tag to an immutable digest
before downloading. It shows the PR number, merge date, version, archive
filename and size, OCI reference, and downloaded sdist SHA-256. It also checks
the archive's project name and version against the local `pyproject.toml`, so
update your checkout to the reviewed release first. The dry run never prompts
or uploads. Its checksum describes the downloaded archive; it
is not a separate checksum retrieved from the CI run.

Test the same digest-pinned archive in Service and Sandbox. Record the printed
OCI reference and sdist SHA-256 with both test results.

### Upload the tested archive

Update your trusted local checkout to the reviewed release version. If the
latest candidate still matches both values you tested, run:

```bash
make publish-pypi-from-quay
```

Review the displayed archive, OCI digest, and checksum against your test
records. Type `yes` only if they match. Anything else cancels; non-interactive
runs refuse to upload. To select the exact tested archive explicitly (including
when upstream `main` has moved past the release PR), use:

```bash
make publish-pypi-from-quay \
  OCI_REF='quay.io/<repository>@sha256:<oci-digest>' \
  SDIST_SHA256='<tested-sdist-hash>'
```

The explicit form verifies the supplied SHA-256 before prompting. Before upload,
the target checks the sdist's project name and version against `pyproject.toml`,
requires a newer version than the latest stable PyPI release, and runs Twine's
metadata checks. It uploads the downloaded bytes without rebuilding or creating
a GitHub tag or Release.

Before uploading, sign in to [PyPI account settings](https://pypi.org/manage/account/)
with a Maintainer or Owner account and create an API token scoped to
`lightspeed-agent-base`. Paste the full `pypi-...` token at Twine’s password
prompt; the target already sets the username to `__token__`. Use the token
only from your trusted local terminal. Don’t put it in the command line, CI,
logs, or source control.

If you already have the archive locally, `make publish-pypi SDIST=/path/to/archive.tar.gz`
is an alternative, not a second step. Verify that the local file matches the
tested SHA-256 before using it.

Verify the published PyPI sdist's SHA-256 against the tested archive before
updating consumer pins. PyPI release files cannot be overwritten. Consumers
adopt the release in separate PRs: pin the PyPI version and use the matching
PyPI sdist URL and SHA-256 for hermetic builds. A plain install
includes the SDKs for all supported providers.
