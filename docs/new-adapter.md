# Making a new adapter from the School OS adapter template

1. **The repository.** On GitHub, "Use this template" (or `gh repo create <owner>/<name> --template
   digiszter/adapter-template`). A repository made from a template gets the files only: not the release key, not the
   rulesets, not the settings below.

2. **The names.** On a fresh clone:

   ```sh
   tools/new_adapter.py --name acme-push --adapter acme.printers --prefix ACME --repository <owner>/<name> \
       [--license-file <the adapter's own licence>]
   git add -A && ./ci.sh
   ```

   It renames the program, its package, units and settings' example, the adapter type (`<vendor>.<function>`), the
   settings' prefix, the repository and its release principal (`release@<name>`), makes the README and `AGENTS.md`
   speak of the new adapter, starts a new `CHANGELOG.md` (no entry: the release writes them), empties
   `allowed_signers`, and removes itself and its test (`tools/new_adapter.py`, `tests/test_new_adapter.py`): they belong
   to the template. It leaves the template's name where it means the template (this guide) and `.github/` as it is:
   the workflows name no adapter (the release takes its principal from `allowed_signers` and its package from
   `./ci.sh dist`), so pushing the renamed copy needs no token with the `workflow` scope.

   **The licence.** The adapter's own code may be under any licence, open or proprietary, but the code it takes from
   the template stays under the template's Apache License 2.0, with the template's copyright notice and attributions.
   Without `--license-file`, the whole adapter keeps the Apache License 2.0 (`LICENSE`). With `--license-file FILE`,
   that file (the adapter's own licence, proprietary terms for example) becomes `LICENSE`, the template's Apache License
   2.0 moves to `LICENSE-APACHE-2.0`, and the README's "Licence" says which covers what. Either way `NOTICE`, the
   template's copyright notice, stays as it is (the adapter's own notice may follow it), `adapter.yaml` lists every
   licence file and `NOTICE`, so every package carries them, and the copy's `tests/test_package.py` fails when one of
   them is missing from the package. The School OS Development License, under which the developer host runs (9), does
   not restrict the adapter's own licence.

3. **The release key.** One ed25519 SSH key per repository, its private half only in the repository's
   `RELEASE_SIGNING_KEY` secret. Make it in memory and pipe it straight into the secret, so no copy stays:

   ```sh
   dir=$(mktemp -d /dev/shm/release-key.XXXXXX) && chmod 700 "$dir"
   ssh-keygen -q -t ed25519 -N '' -C release@<name> -f "$dir/key"
   gh secret set RELEASE_SIGNING_KEY -R <owner>/<name> < "$dir/key"
   printf 'release@<name> namespaces="file" %s\n' "$(cut -d' ' -f1,2 "$dir/key.pub")" > allowed_signers
   shred -u "$dir/key" && rm -rf "$dir"
   ```

   Commit `allowed_signers`. Never reuse another repository's key. An installation's host gets a copy of
   `allowed_signers` as its trust anchor (`/etc/sos-adapter/trust/<owner>__<name>.allowed_signers`).

4. **The repository's settings** (once, by an owner): a ruleset on `main` (pull requests, the CI checks required, no
   force push or deletion), a ruleset on all tags (no deletion or update), immutable releases (Settings, General,
   Releases), secret scanning with push protection, Dependabot alerts, private vulnerability reporting, auto-merge for
   Renovate's non-major updates (`renovate.json`).

5. **The vendor.** Replace `<package>/vendor.py` (the vendor's API client) and `<package>/messages.py` (its reading as
   the function's message), and `mock/vendor_mock.py` with `mock/data/` (synthetic data only) and the tests of the
   mapping. Keep the rules of `messages.py`: a stable id per event, the event's own time, a missing value left out.

6. **The function.** The reference adapter speaks `core.printers` 1.0. For another School OS function: its published
   schema into `protocol/schemas/` and `protocol/contracts.json` (`tools/contracts.py fingerprint FILE`), `FUNCTION`
   and `FUNCTION_VERSION` in `<package>/__init__.py`, `compatibility.api` in `adapter.yaml`, the mock's `FUNCTIONS`, the
   binding in the tests and the host trial (`BINDING`).

7. **Another language.** Keep the package contract (`adapter.yaml`, the units, the settings' example, `check`), the
   protocol (`protocol/`) and the behaviour the tests describe; the mocks and the host fixture work for any
   implementation. `./ci.sh` and the release workflow then build the program the language's way, still as a
   reproducible archive of the files `adapter.yaml` lists (`tools/package.py`), its version written into the one
   `VERSION = "0.0.0"` line of a listed file (or into the language's own place, taught to `tools/package.py`).

8. **The releases.** Nothing to write: once the release key is in place (3), the first push to `main` that CI passes
   releases `0.1.0`, and every later merge that changes the package releases the next version, its changelog entry
   written from the commits' Conventional Commits types (README.md, "Releases"). Until the key is there, the release
   run fails and says so: the adapter is not released, and nobody is told it is. Then pin a release in the
   institution's deployment repository and install it with `sos-adapter` (docs/sos-adapter-trial.md).

9. **The School OS host.** The copy keeps the template's `dev/host.lock`, `bin/dev` and the host integration trial
   (`.github/workflows/host-integration.yml`): `bin/dev up` starts the released School OS development image the lock
   pins, pulled anonymously (the image is public: no login, secret or setting) and used under the [School OS
   Development License](https://github.com/digiszter/integration-contract/tree/main/school-os-license) (each release
   tag of that repository keeps the version current at its release; README.md, "Licence"). Move the pin with
   `tools/school_os.py pin` (the newest stable release; `--fast`: the newest fast one) in a pull request. The trial after
   every School OS release tries it (the repository variable `SCHOOL_OS_CHANNEL=stable`: the stable ones only) and, when
   it passes, moves the pin itself (README.md, "Against a School OS developer host"); it needs the repository's Actions
   setting "Allow GitHub Actions to create and approve pull requests".
