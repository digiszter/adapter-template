"""The release package: adapter.yaml (the package manifest sos-adapter installs from) lists the files the package
holds, its version is the adapter's, and its units follow sos-adapter's unit rules: a dynamic user, the instance's
own settings file and state directory, the program from the active release. With SOS_ADAPTER=<path of the sos-adapter
script> the manifest and the rendered units are also checked by sos-adapter itself (CI downloads the pinned release
for this, tests/trial/sos-adapter.lock)."""

import importlib.machinery
import importlib.util
import os
import re
import shutil
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "tools"))
import package  # noqa: E402

PLACEHOLDERS = {"@INSTANCE@", "@RELEASE@", "@CONFIG@", "@STATE@", "@BINDING@"}


def read(name):
    with open(os.path.join(REPO, name)) as handle:
        return handle.read()


def manifest():
    return read("adapter.yaml")


def listed():
    # The same reading as ci.sh's (`sed -n 's/^  - path: //p'`): the package holds these files and adapter.yaml.
    return re.findall(r"^  - path: (.*)$", manifest(), re.M)


def unit_lines(name):
    out = {}
    section = None
    for line in read(name).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            section = line.strip("[]")
            continue
        key, _, value = line.partition("=")
        out.setdefault((section, key), []).append(value)
    return out


class PackageTest(unittest.TestCase):
    def test_the_package_carries_its_version(self):
        # A checkout carries none: the placeholder, which the package build replaces in its three places.
        self.assertIn("\nversion: 0.0.0\n", manifest())
        self.assertIn("\n  expect: example-push 0.0.0\n", manifest())
        self.assertIn('\nVERSION = "0.0.0"\n', read("example_push/__init__.py"))
        self.assertFalse(os.path.exists(os.path.join(REPO, "VERSION")))
        out = tempfile.mkdtemp(prefix="package-")
        self.addCleanup(shutil.rmtree, out, True)
        archive = package.build(out, "1.2.3")
        self.assertEqual("example-push-1.2.3.tar.gz", os.path.basename(archive))
        with tarfile.open(archive) as tar:
            members = {m.name: tar.extractfile(m).read().decode() for m in tar}
        self.assertEqual(sorted("example-push-1.2.3/" + n for n in set(["adapter.yaml"] + listed())), sorted(members))
        for name, text in members.items():
            rel = name.split("/", 1)[1]
            expected = read(rel)
            if rel == "adapter.yaml":
                expected = expected.replace("version: 0.0.0", "version: 1.2.3").replace("push 0.0.0", "push 1.2.3")
            elif rel == "example_push/__init__.py":
                expected = expected.replace('VERSION = "0.0.0"', 'VERSION = "1.2.3"')
            self.assertEqual(expected, text, rel)
        with open(os.path.join(out, "SHA256SUMS")) as handle:
            self.assertEqual("%s  example-push-1.2.3.tar.gz\n" % package.sha256_file(archive), handle.read())

    def test_the_listed_files_are_the_package(self):
        files = listed()
        modules = sorted("example_push/" + n for n in os.listdir(os.path.join(REPO, "example_push")) if n.endswith(".py"))
        # Every licence file and the notice go with the package: the template's Apache License 2.0 and NOTICE stay with
        # its code also when an adapter made from it has its own licence (LICENSE-APACHE-2.0 then).
        licences = [n for n in os.listdir(REPO) if re.match(r"^(LICENSE(-[A-Za-z0-9.-]+)?|NOTICE)$", n)]
        for name in ("LICENSE", "NOTICE"):
            self.assertIn(name, licences)
        self.assertTrue([n for n in licences if "Version 2.0, January 2004" in read(n)], "the Apache License 2.0 is gone")
        self.assertEqual(sorted(files), sorted(["example-push.py", "units/example-push.service", "units/example-push.timer",
                                                "example-push.env.example", "README.md", "CHANGELOG.md"]
                                               + licences + modules), "every module of the program is in the package")
        for name in files:
            self.assertTrue(os.path.isfile(os.path.join(REPO, name)), name)
        self.assertIn('  - path: example-push.py\n    mode: "0755"\n', manifest())
        for name in re.findall(r"^    file: (.*)$", manifest(), re.M):
            self.assertIn(name, files)
        self.assertIn("  example: example-push.env.example\n", manifest())

    def test_the_function_is_the_programs(self):
        from example_push import FUNCTION, FUNCTION_VERSION
        self.assertIn('\n    - function: %s\n      version: "%s"\n' % (FUNCTION, FUNCTION_VERSION), manifest())

    def test_the_settings_example_has_every_named_key(self):
        keys = set(re.findall(r"^#?([A-Z][A-Z0-9_]*)=", read("example-push.env.example"), re.M))
        for line in ("required", "secrets"):
            names = re.search(r"^  %s: \[(.*)\]$" % line, manifest(), re.M).group(1)
            for name in names.split(", "):
                self.assertIn(name, keys)
        used = set(re.findall(r'"((?:EXAMPLE|SOS)_[A-Z0-9_]+)"', "".join(
            read("example_push/" + n) for n in os.listdir(os.path.join(REPO, "example_push")) if n.endswith(".py"))))
        self.assertEqual(set(), used - keys - {"EXAMPLE_STATE_DIR"}, "every setting the program reads is in the example")

    def test_the_service_follows_the_unit_rules(self):
        unit = unit_lines("units/example-push.service")
        self.assertEqual(["yes"], unit[("Service", "DynamicUser")])
        self.assertEqual(["sos-@INSTANCE@"], unit[("Service", "User")])
        self.assertEqual(["@CONFIG@"], unit[("Service", "EnvironmentFile")])
        self.assertEqual(["@STATE@"], unit[("Service", "StateDirectory")])
        self.assertEqual(["/usr/bin/python3 @RELEASE@/example-push.py"], unit[("Service", "ExecStart")])
        self.assertNotIn(("Service", "ReadWritePaths"), unit)
        self.assertEqual(["strict"], unit[("Service", "ProtectSystem")])
        self.assertNotIn(("Install", "WantedBy"), unit, "the timer starts the service")

    def test_the_timer_keeps_the_schedule(self):
        unit = unit_lines("units/example-push.timer")
        self.assertEqual((["2min"], ["15min"]), (unit[("Timer", "OnBootSec")], unit[("Timer", "OnUnitActiveSec")]))
        self.assertEqual(["timers.target"], unit[("Install", "WantedBy")])

    def test_only_known_placeholders(self):
        for name in ("units/example-push.service", "units/example-push.timer"):
            self.assertLessEqual(set(re.findall(r"@[A-Z_]+@", read(name))), PLACEHOLDERS, name)

    @unittest.skipUnless(os.environ.get("SOS_ADAPTER"), "SOS_ADAPTER is not set")
    def test_sos_adapter_accepts_the_package(self):
        loader = importlib.machinery.SourceFileLoader("sos_adapter_cli", os.environ["SOS_ADAPTER"])
        spec = importlib.util.spec_from_loader(loader.name, loader)
        cli = importlib.util.module_from_spec(spec)
        loader.exec_module(cli)
        data = cli.check_adapter_semantics(cli.load_manifest(manifest(), cli.ADAPTER_SCHEMA, "adapter.yaml"),
                                           "adapter.yaml")
        self.assertTrue(cli.cli_compatible(data), "sos-adapter %s is outside compatibility.cli" % cli.VERSION)
        package = cli.Package(REPO, data)
        paths = cli.Paths("")
        own = cli.own_units(package, "printers")
        for name, rel, _ in package.units():
            text = cli.render_unit(package, rel, "printers", paths, "core.printers/printers")
            self.assertEqual([], cli.unit_problems(cli.unit_name("printers", name), text, own))


if __name__ == "__main__":
    unittest.main()
