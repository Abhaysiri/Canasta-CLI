"""The gitops push path warns when a committed Settings.php looks like it holds
an inline secret, steering the operator to `config set --secret`. It must be
warn-only by default (fail only in strict mode) and never print the value."""
import os
import shlex
import subprocess

import yaml

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
DET = os.path.join(REPO_ROOT, "roles", "gitops", "tasks",
                   "_detect_settings_secrets.yml")
PUSH = os.path.join(REPO_ROOT, "roles", "gitops", "tasks", "push.yml")


def _read(p):
    with open(p) as f:
        return f.read()


def _walk(tasks):
    for t in tasks:
        yield t
        if isinstance(t, dict) and "block" in t:
            yield from _walk(t["block"])


def test_push_runs_detection():
    assert "_detect_settings_secrets.yml" in _read(PUSH)


def test_detection_reports_files_only_not_values():
    # -l lists matching files without emitting the matched line/value.
    assert "git grep --cached -lEi" in _read(DET)


def _scan_cmd():
    tasks = yaml.safe_load(_read(DET))
    scan = next(t for t in tasks if "ansible.builtin.command" in t)
    # The command module splits cmd the way shlex does, without a shell.
    return shlex.split(scan["ansible.builtin.command"]["cmd"])


def _git(repo, *args):
    subprocess.run(["git", "-C", repo, *args], check=True,
                   capture_output=True)


def test_detection_scans_what_the_push_commits(tmp_path):
    repo = str(tmp_path)
    _git(repo, "init", "-q")
    wiki = tmp_path / "config" / "settings" / "wikis" / "main"
    wiki.mkdir(parents=True)
    staged = wiki / "Staged.php"
    unstaged = wiki / "Unstaged.php"
    staged.write_text("<?php\n$wgExampleApiKey = 'abc123def';\n")
    unstaged.write_text("<?php\n$wgSitename = 'Example';\n")
    _git(repo, "add", "config")
    # On disk the staged secret is gone and a new one is unstaged; the
    # index still holds the secret the push would commit.
    staged.write_text("<?php\n$wgExampleApiKey = getenv( 'KEY' );\n")
    unstaged.write_text("<?php\n$wgOtherToken = 'xyz789uvw';\n")

    out = subprocess.run(_scan_cmd(), cwd=repo, capture_output=True,
                         text=True)
    assert out.stdout.split() == ["config/settings/wikis/main/Staged.php"]
    assert "abc123def" not in out.stdout


def test_detection_warns_and_only_fails_when_strict():
    tasks = list(_walk(yaml.safe_load(_read(DET))))
    fails = [t for t in tasks if "ansible.builtin.fail" in t]
    assert fails, "must have a strict-mode fail"
    for f in fails:
        assert "gitops_strict_secrets" in str(f.get("when", "")), (
            "the fail must be gated on strict mode; default is warn-only"
        )
    assert [t for t in tasks if "ansible.builtin.debug" in t], "must warn"
