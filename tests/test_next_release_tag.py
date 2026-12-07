import contextlib
import io
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from next_release_tag import latest_revision, main, next_tag, read_args  # noqa: E402

DOCKERFILE = """\
ARG PYTHON_VERSION=3.13
ARG DEBIAN_VERSION=trixie
ARG MAPPROXY_VERSION=7.0.0
ARG MAPPROXY_COMMIT=49de7e7f5ab804da2b90c813e78c602931cad9a5
"""

# The pattern swi-production-deployment uses to order MapProxy images
# (.github/version-updater.yml); the generated tags must keep matching it.
DEPLOYMENT_PATTERN = re.compile(
    r"^trixie-p\d+\.\d+-mp\d+\.\d+\.\d+-(?P<version>\d+\.\d+\.\d+)$"
)


class NextTagTest(unittest.TestCase):
    def test_continues_the_revision_after_the_last_release(self):
        tags = ["trixie-p3.13-mp6.0.1-0.0.12", "0.0.11", "0.0.0"]
        self.assertEqual(next_tag(DOCKERFILE, tags), "trixie-p3.13-mp7.0.0-0.0.13")

    def test_orders_revisions_numerically_not_as_text(self):
        tags = ["0.0.9", "0.0.10", "trixie-p3.13-mp6.0.1-0.0.2"]
        self.assertEqual(latest_revision(tags), (0, 0, 10))

    def test_counts_plain_and_scheme_tags_together(self):
        tags = ["0.0.30", "trixie-p3.13-mp6.0.1-0.0.12"]
        self.assertEqual(next_tag(DOCKERFILE, tags), "trixie-p3.13-mp7.0.0-0.0.31")

    def test_ignores_unrelated_tags(self):
        tags = ["latest", "v1", "trixie-p3.13-mp6.0.1-0.0.12-DEV", "0.0.5", " "]
        self.assertEqual(latest_revision(tags), (0, 0, 5))

    def test_first_release_starts_at_one(self):
        self.assertEqual(next_tag(DOCKERFILE, []), "trixie-p3.13-mp7.0.0-0.0.1")

    def test_new_mapproxy_version_keeps_the_counter_going(self):
        bumped = DOCKERFILE.replace("MAPPROXY_VERSION=7.0.0", "MAPPROXY_VERSION=7.1.0")
        tags = ["trixie-p3.13-mp7.0.0-0.0.13"]
        self.assertEqual(next_tag(bumped, tags), "trixie-p3.13-mp7.1.0-0.0.14")

    def test_generated_tag_matches_the_deployment_pattern(self):
        tag = next_tag(DOCKERFILE, ["0.0.12"])
        match = DEPLOYMENT_PATTERN.match(tag)
        self.assertIsNotNone(match)
        self.assertEqual(match["version"], "0.0.13")

    def test_missing_arg_is_an_error_not_a_guess(self):
        broken = DOCKERFILE.replace("ARG MAPPROXY_VERSION=7.0.0\n", "")
        with self.assertRaises(ValueError):
            next_tag(broken, [])

    def test_unexpected_arg_format_is_an_error(self):
        broken = DOCKERFILE.replace("trixie", "13.1 ")
        with self.assertRaises(ValueError):
            next_tag(broken, [])

    def test_error_names_the_missing_arg(self):
        broken = DOCKERFILE.replace("ARG PYTHON_VERSION=3.13\n", "")
        with self.assertRaisesRegex(ValueError, "no usable 'ARG PYTHON_VERSION=' line"):
            read_args(broken)


class CommandLineTest(unittest.TestCase):
    """The script as release.yml runs it: Dockerfile path as argument, tags on stdin."""

    def run_main(self, argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            unittest.mock.patch("sys.stdin", io.StringIO(stdin)),
        ):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def dockerfile(self, text):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "Dockerfile"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_prints_the_next_tag(self):
        code, out, err = self.run_main(
            ["next_release_tag.py", self.dockerfile(DOCKERFILE)], "0.0.4\nlatest\n"
        )
        self.assertEqual((code, out, err), (0, "trixie-p3.13-mp7.0.0-0.0.5\n", ""))

    def test_wrong_arguments_print_the_usage(self):
        for argv in (["next_release_tag.py"], ["next_release_tag.py", "a", "b"]):
            code, out, err = self.run_main(argv)
            self.assertEqual((code, out), (2, ""))
            self.assertIn(
                "Usage: next_release_tag.py Dockerfile < existing-tags.txt", err
            )

    def test_unusable_dockerfile_is_exit_1(self):
        path = self.dockerfile("FROM debian:trixie\n")
        code, out, err = self.run_main(["next_release_tag.py", path])
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(
            err, "error: Dockerfile has no usable 'ARG DEBIAN_VERSION=' line\n"
        )

    def test_the_repository_dockerfile_gives_a_deployable_tag(self):
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "next_release_tag.py"),
                str(ROOT / "Dockerfile"),
            ],
            input="trixie-p3.13-mp7.0.0-0.0.13\n0.0.12\n",
            capture_output=True,
            text=True,
            check=True,
        )
        match = DEPLOYMENT_PATTERN.match(result.stdout.strip())
        self.assertIsNotNone(match, result.stdout)
        self.assertEqual(match["version"], "0.0.14")


if __name__ == "__main__":
    unittest.main()
