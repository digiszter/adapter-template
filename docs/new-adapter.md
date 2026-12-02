# Making a new adapter from the School OS adapter template

1. **The repository.** On GitHub, "Use this template" (or `gh repo create <owner>/<name> --template
   digiszter/adapter-template`). A repository made from a template gets the files only: not the release key, not the
   rulesets, not the settings below.

2. **The names.** On a fresh clone:

   ```sh
   tools/new_adapter.py --name acme-push --adapter acme.printers --prefix ACME --repository <owner>/<name>
   git add -A && ./ci.sh
   ```

   It renames the program, its package, units and settings' example, the adapter type (`<vendor>.<function>`), the
   settings' prefix, the repository and its release principal (`release@<name>`), makes the README and `AGENTS.md`
   speak of the new adapter, starts `VERSION` at 0.1.0 and a new `CHANGELOG.md` (`## 0.1.0 — unreleased`), empties
   `allowed_signers`, and removes itself and its test (`tools/new_adapter.py`, `tests/test_new_adapter.py`): they belong
   to the template. It leaves the template's name where it means the template: this guide, and the template's example
   runs in `docs/sos-adapter-trial.md`. It leaves `.github/` as it is: the workflows name no adapter (the release takes
   its principal from `allowed_signers` and its package from `./ci.sh dist`), so pushing the renamed copy needs no
   token with the `workflow` scope.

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
   force push or deletion), a ruleset on the tags `v*` (no deletion or update), secret scanning with push protection,
   Dependabot alerts, private vulnerability reporting, auto-merge for Renovate's non-major updates (`renovate.json`).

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
   reproducible archive of the files `adapter.yaml` lists.

8. **The first release.** The release workflow releases a version only when its changelog heading carries a date:
   while it reads `## 0.1.0 — unreleased`, merges release nothing. Date it (`## 0.1.0 — YYYY-MM-DD`, the day of the
   release) with its entry filled in and merge: the release workflow publishes `v0.1.0`. Every later release the same
   way: the version in its four places, its heading dated (README.md, "Releases"). Then pin it in the institution's
   deployment repository and install it with `sos-adapter` (docs/sos-adapter-trial.md).
