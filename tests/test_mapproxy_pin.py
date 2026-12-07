"""The MapProxy built into the image must be the one the dependencies are locked for.

The Dockerfile installs MapProxy from source (MAPPROXY_VERSION, MAPPROXY_COMMIT) and the
rest of the dependencies from uv.lock, which is resolved for the `mapproxy==` pin in
pyproject.toml. Dependabot bumps only the pin and the lock, so this test fails its pull
request until the Dockerfile ARGs follow.
"""

import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def dockerfile_arg(name):
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    match = re.search(rf"^ARG {name}=(\S+)$", text, re.MULTILINE)
    if match is None:
        raise AssertionError(f"ARG {name} not found in the Dockerfile")
    return match.group(1)


def pyproject_pin():
    with (ROOT / "pyproject.toml").open("rb") as handle:
        dependencies = tomllib.load(handle)["project"]["dependencies"]
    pins = [dep.split("==", 1)[1] for dep in dependencies if dep.startswith("mapproxy==")]
    if len(pins) != 1:
        raise AssertionError(f"expected one exact mapproxy== pin, found {dependencies}")
    return pins[0]


def locked_version():
    with (ROOT / "uv.lock").open("rb") as handle:
        packages = tomllib.load(handle)["package"]
    return next(p["version"] for p in packages if p["name"] == "mapproxy")


class MapProxyPinTest(unittest.TestCase):
    def test_dockerfile_builds_the_pinned_version(self):
        self.assertEqual(
            dockerfile_arg("MAPPROXY_VERSION"),
            pyproject_pin(),
            "pyproject.toml pins another MapProxy than the Dockerfile builds: update "
            "MAPPROXY_VERSION and MAPPROXY_COMMIT (the commit of that tag) in the Dockerfile",
        )

    def test_lock_matches_the_pin(self):
        self.assertEqual(locked_version(), pyproject_pin(), "run `uv lock`")

    def test_commit_is_a_full_sha(self):
        self.assertRegex(dockerfile_arg("MAPPROXY_COMMIT"), r"^[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
