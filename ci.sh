#!/bin/sh
# The adapter's one check, the same locally and in CI (.github/workflows/ci.yml on Python 3.8 and a current Python 3,
# release.yml before a package is built): the version is the same in VERSION, example_push/__init__.py, adapter.yaml
# and CHANGELOG.md (its heading dated or `unreleased`), the protocol's schemas still validate as their recorded
# authoritative versions, the tests pass (the mock vendor and the mock School OS: loopback only, no real server, host
# or credential; the package manifest and its units), and the committed host fixture is what the adapter sends.
#
#   ./ci.sh            the check
#   ./ci.sh dist DIR   the check, then the release package: DIR/example-push-<version>.tar.gz (adapter.yaml and the
#                      files it lists, nothing else) and DIR/SHA256SUMS
#
# UPDATE_HOST_FIXTURE=1 ./ci.sh rewrites tests/fixtures/host-fixture.json.
set -eu
cd "$(dirname "$0")"
name=example-push
python3 --version
version=$(cat VERSION)
printf '%s' "$version" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$' || { echo "VERSION: not X.Y.Z: $version" >&2; exit 1; }
grep -qx "VERSION = \"$version\"" example_push/__init__.py || { echo "example_push/__init__.py: VERSION is not $version" >&2; exit 1; }
[ "$(grep -m1 '^## ' CHANGELOG.md | cut -d' ' -f2)" = "$version" ] || { echo "CHANGELOG.md: the first entry is not $version" >&2; exit 1; }
# Its heading: dated, released by release.yml once merged; or unreleased, waiting for the change that dates it.
grep -m1 '^## ' CHANGELOG.md | grep -Eqx "## $version — ([0-9]{4}-[0-9]{2}-[0-9]{2}|unreleased)" \
    || { echo "CHANGELOG.md: the first heading is neither '## $version — YYYY-MM-DD' nor '## $version — unreleased'" >&2; exit 1; }
grep -qx "version: $version" adapter.yaml || { echo "adapter.yaml: version is not $version" >&2; exit 1; }
grep -qx "  expect: $name $version" adapter.yaml || { echo "adapter.yaml: check.expect is not $name $version" >&2; exit 1; }
python3 -B tools/contracts.py check
python3 -B -m unittest discover -s tests
if [ "${1:-}" = dist ]; then
    out=${2:?usage: ./ci.sh dist DIR}
    mkdir -p "$out"
    # A reproducible archive: fixed order, owner, mode and time, so the same commit gives the same bytes (whatever the
    # checkout's umask). The files adapter.yaml lists (tests/test_package.py checks this reading against the manifest).
    # shellcheck disable=SC2046
    tar --sort=name --owner=0 --group=0 --numeric-owner --mode='u+rwX,go+rX,go-w' --mtime='2000-01-01 00:00:00Z' \
        --transform "s,^,$name-$version/," -cf - \
        adapter.yaml $(sed -n 's/^  - path: //p' adapter.yaml) \
        | gzip -n > "$out/$name-$version.tar.gz"
    (cd "$out" && sha256sum "$name-$version.tar.gz" > SHA256SUMS && cat SHA256SUMS)
fi
