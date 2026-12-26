"""run.sh: the configuration version the deployment pins, uwsgi.ini from the image only, and
envsubst limited to the variables mapproxy.yaml uses.

Each test runs the real script with bash against a local configuration repository, in a
temporary folder standing in for /mapproxy, with a stub uwsgi that records its arguments.
"""

import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(
    os.name == "nt" or not all(shutil.which(tool) for tool in ("bash", "git", "envsubst")),
    reason="needs a POSIX shell with git and envsubst (run in CI or the image)",
)


def git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.org", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def commit(repo, files, tag=None):
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "change")
    if tag:
        git(repo, "tag", tag)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    """The configuration repository: v1 (tagged), then v2 on main."""
    path = tmp_path / "config-repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    v1 = commit(
        path,
        {
            "mapproxy.yaml": """\
                version: v1
                host: $MAPPROXY_REDIS_HOST
                port: ${MAPPROXY_REDIS_PORT}
                secret: $SWI_SECRET_TOKEN
            """,
            "metadata/layer/legend.json": '{"v": 1}\n',
            "uwsgi.ini": "[uwsgi]\nfrom = repository\n",
        },
        tag="v1",
    )
    v2 = commit(path, {"mapproxy.yaml": "version: v2\n"})
    return {"path": path, "v1": v1, "v2": v2}


@pytest.fixture
def home(tmp_path):
    """/mapproxy as the image builds it, and a stub uwsgi on the PATH."""
    path = tmp_path / "mapproxy"
    (path / "user_config").mkdir(parents=True)
    (path / "uwsgi.ini.default").write_text("[uwsgi]\nfrom = image\n", encoding="utf-8")
    (path / "user_config" / "mapproxy.yaml.default").write_text("version: default\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uwsgi = bin_dir / "uwsgi"
    uwsgi.write_text(
        "#!/bin/bash\n"
        'echo "$@" > "$SWI_TEST_OUT/uwsgi.args"\n'
        'echo "$SWI_MAPPROXY_CONFIG_FILE" > "$SWI_TEST_OUT/config.file"\n'
    )
    uwsgi.chmod(0o755)
    return path


def run(home, repo, ref=None, **env):
    environment = {
        "PATH": f"{home.parent / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(home.parent),
        "SWI_MAPPROXY_HOME": str(home),
        "SWI_TEST_OUT": str(home.parent),
        "SWI_MAPPROXY_CONFIG_REPO": str(repo["path"]),
        "MAPPROXY_REDIS_HOST": "redis",
        "MAPPROXY_REDIS_PORT": "6379",
        "SWI_SECRET_TOKEN": "do-not-leak",
        **env,
    }
    if ref is not None:
        environment["SWI_MAPPROXY_CONFIG_REF"] = ref
    return subprocess.run(
        ["bash", str(ROOT / "run.sh")],
        check=False,
        env=environment,
        capture_output=True,
        text=True,
    )


def generated(home):
    return (home / "config" / "mapproxy.yaml").read_text()


def uwsgi_ini(home):
    """The file uwsgi was started with."""
    option, path = (home.parent / "uwsgi.args").read_text().split()
    assert option == "--ini"
    return Path(path)


def tree(path):
    return {str(item.relative_to(path)) for item in path.rglob("*")}


def test_a_pinned_tag_is_checked_out(home, repo):
    result = run(home, repo, "v1")
    assert result.returncode == 0, result.stderr
    assert generated(home).startswith("version: v1\n")
    assert f"Configuration at {repo['v1']}" in result.stdout
    assert (home / "metadata" / "layer" / "legend.json").read_text() == '{"v": 1}\n'
    assert uwsgi_ini(home) == home / "uwsgi.ini.default"


def test_a_pinned_commit_is_checked_out_behind_the_default_branch(home, repo):
    result = run(home, repo, repo["v1"])
    assert result.returncode == 0, result.stderr
    assert generated(home).startswith("version: v1\n")


def test_a_ref_that_cannot_be_checked_out_stops_the_start(home, repo):
    result = run(home, repo, "no-such-tag")
    assert result.returncode == 1
    assert "cannot check out SWI_MAPPROXY_CONFIG_REF=no-such-tag" in result.stderr
    assert not (home.parent / "uwsgi.args").exists()
    assert not (home / "config" / "mapproxy.yaml").exists()


def test_an_unreachable_repository_with_a_ref_stops_the_start(home, repo, tmp_path):
    result = run(home, repo, "v1", SWI_MAPPROXY_CONFIG_REPO=str(tmp_path / "missing"))
    assert result.returncode == 1
    assert not (home.parent / "uwsgi.args").exists()


def test_without_a_ref_the_default_branch_is_followed_with_a_warning(home, repo):
    result = run(home, repo)
    assert result.returncode == 0, result.stderr
    assert generated(home) == "version: v2\n"
    assert "SWI_MAPPROXY_CONFIG_REF is not set" in result.stdout


def test_a_restart_fetches_new_tags(home, repo):
    assert run(home, repo, "v1").returncode == 0
    v3 = commit(repo["path"], {"mapproxy.yaml": "version: v3\n"}, tag="v3")
    result = run(home, repo, "v3")
    assert result.returncode == 0, result.stderr
    assert generated(home) == "version: v3\n"
    assert f"Configuration at {v3}" in result.stdout


def test_a_restart_without_the_network_keeps_a_ref_it_already_has(home, repo, tmp_path):
    assert run(home, repo, repo["v2"]).returncode == 0
    git(home / "swi-mapproxy-configuration", "remote", "set-url", "origin", str(tmp_path / "gone"))
    result = run(home, repo, "v1")
    assert result.returncode == 0, result.stderr
    assert "could not fetch" in result.stdout
    assert generated(home).startswith("version: v1\n")


def test_only_the_mapproxy_variables_are_substituted(home, repo):
    assert run(home, repo, "v1").returncode == 0
    text = generated(home)
    assert "host: redis\n" in text
    assert "port: 6379\n" in text
    assert "do-not-leak" not in text
    assert "secret: $SWI_SECRET_TOKEN\n" in text


def test_the_variable_list_can_be_replaced(home, repo):
    result = run(home, repo, "v1", SWI_MAPPROXY_CONFIG_VARS="$SWI_SECRET_TOKEN")
    assert result.returncode == 0, result.stderr
    text = generated(home)
    assert "secret: do-not-leak\n" in text
    assert "host: $MAPPROXY_REDIS_HOST\n" in text


def test_uwsgi_ini_never_comes_from_the_configuration_repository(home, repo):
    assert run(home, repo, "v1").returncode == 0
    assert uwsgi_ini(home).read_text() == "[uwsgi]\nfrom = image\n"


def test_a_user_config_uwsgi_ini_is_used(home, repo):
    (home / "user_config" / "uwsgi.ini").write_text("[uwsgi]\nfrom = user\n")
    assert run(home, repo, "v1").returncode == 0
    assert uwsgi_ini(home).read_text() == "[uwsgi]\nfrom = user\n"


def test_a_user_config_mapproxy_yaml_wins_over_the_repository(home, repo):
    (home / "user_config" / "mapproxy.yaml").write_text("version: user\nhost: $MAPPROXY_REDIS_HOST\n")
    assert run(home, repo, "v1").returncode == 0
    assert generated(home) == "version: user\nhost: redis\n"


def test_without_any_repository_the_image_default_is_used(home, repo, tmp_path):
    result = run(home, repo, SWI_MAPPROXY_CONFIG_REPO=str(tmp_path / "missing"))
    assert result.returncode == 0, result.stderr
    assert generated(home) == "version: default\n"


def test_with_a_run_dir_nothing_else_is_written(home, repo, tmp_path):
    """For a read-only root filesystem: only the run dir and the two volumes are writable."""
    run_dir = tmp_path / "run" / "mapproxy"
    (home / "data").mkdir()
    (home / "metadata").mkdir()
    before = tree(home)
    result = run(home, repo, "v1", SWI_MAPPROXY_RUN_DIR=str(run_dir))
    assert result.returncode == 0, result.stderr
    config = run_dir / "config" / "mapproxy.yaml"
    assert config.read_text().startswith("version: v1\n")
    assert (tmp_path / "config.file").read_text().strip() == str(config)
    new = tree(home) - before
    assert new and all(name.split(os.sep)[0] in ("data", "metadata") for name in new), new


def test_without_a_run_dir_the_configuration_stays_in_the_home(home, repo, tmp_path):
    assert run(home, repo, "v1").returncode == 0
    config = home / "config" / "mapproxy.yaml"
    assert (tmp_path / "config.file").read_text().strip() == str(config)
