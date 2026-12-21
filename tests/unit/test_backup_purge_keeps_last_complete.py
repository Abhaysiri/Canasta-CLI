"""`backup purge` never deletes the newest complete snapshot.

restic's retention policy looks only at snapshot times. When every
recent backup is INCOMPLETE (a database failed to dump), a policy like
`--keep-within 30d` keeps those and deletes the last snapshot that has
all the databases, leaving nothing that can restore them. Purge finds
that snapshot first and, when the policy would remove it, forgets the
policy's other choices by ID instead.

The expressions are rendered from purge.yml itself with sample restic
JSON, so the tests follow the task file rather than a copy of it.
"""

import json
import os

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
PURGE = os.path.join(REPO_ROOT, "roles", "backup", "tasks", "purge.yml")


def _tasks():
    with open(PURGE) as f:
        return yaml.safe_load(f)


def _task(name):
    return next(t for t in _tasks() if t.get("name") == name)


def _render(template, **variables):
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(trust_as_template(template))


def _snap(short, time, tags=None):
    s = {"id": short * 8, "short_id": short, "time": time}
    if tags is not None:
        s["tags"] = tags
    return s


GOOD_OLD = _snap("aaaa0001", "2026-10-05T03:46:31Z", ["scheduled__on__GEM"])
BAD_1 = _snap("bbbb0002", "2026-11-22T03:40:02Z",
              ["scheduled__on__GEM", "INCOMPLETE", "missing-db:main"])
BAD_2 = _snap("bbbb0003", "2026-12-17T03:39:52Z",
              ["scheduled__on__GEM", "INCOMPLETE", "missing-db:main"])
SAFETY = _snap("cccc0004", "2026-12-18T10:00:00Z", ["safety-before-restore"])
UNTAGGED = _snap("dddd0005", "2026-09-01T00:00:00Z")


def _last_complete(snapshots):
    task = _task("Find the newest complete snapshot")
    return _render(
        task["ansible.builtin.set_fact"]["_purge_last_complete"],
        _purge_all=snapshots)


def _newer_incomplete(snapshots, last_complete):
    task = _task("Find INCOMPLETE snapshots newer than the newest complete one")
    return _render(
        task["ansible.builtin.set_fact"]["_purge_newer_incomplete"],
        _purge_snapshots=snapshots, _purge_last_complete=last_complete)


def _decide(last_complete, removes):
    task = _task("Decide what to remove")
    out = json.dumps([{"keep": [], "remove": removes}])
    facts = task["ansible.builtin.set_fact"]
    variables = {
        "_purge_last_complete": last_complete,
        "_restic_result": {"stdout": out},
    }
    variables["_purge_removes"] = _render(
        task["vars"]["_purge_removes"], **variables)
    return (_render(facts["_purge_protect"], **variables),
            variables["_purge_removes"])


class TestNewestComplete:
    def test_skips_incomplete_and_safety_snapshots(self):
        snaps = [UNTAGGED, GOOD_OLD, BAD_1, BAD_2, SAFETY]
        assert _last_complete(snaps)["short_id"] == "aaaa0001"

    def test_counts_untagged_snapshots_as_complete(self):
        assert _last_complete([UNTAGGED, BAD_1])["short_id"] == "dddd0005"

    def test_is_empty_when_nothing_is_complete(self):
        assert _last_complete([BAD_1, BAD_2]) == {}

    def test_lists_the_incomplete_snapshots_since_it(self):
        snaps = [GOOD_OLD, BAD_1, BAD_2]
        newer = _newer_incomplete(snaps, _last_complete(snaps))
        assert newer == ["bbbb0002", "bbbb0003"]

    def test_no_warning_when_the_newest_is_complete(self):
        good_new = _snap("eeee0006", "2026-12-20T03:00:00Z", ["scheduled"])
        snaps = [GOOD_OLD, BAD_1, good_new]
        assert _newer_incomplete(snaps, _last_complete(snaps)) == []


class TestProtection:
    def test_protects_it_when_the_policy_removes_it(self):
        protect, removes = _decide(GOOD_OLD, [GOOD_OLD, BAD_1])
        assert protect is True
        assert [r["short_id"] for r in removes] == ["aaaa0001", "bbbb0002"]

    def test_leaves_the_policy_alone_when_it_keeps_it(self):
        protect, _ = _decide(GOOD_OLD, [BAD_1])
        assert protect is False

    def test_nothing_to_protect_without_a_complete_snapshot(self):
        protect, removes = _decide({}, [])
        assert protect is False
        assert removes == []

    def test_forgets_the_others_by_id(self):
        task = _task("Remove the policy's other snapshots by ID")
        args = _render(
            task["ansible.builtin.set_fact"]["_purge_list"],
            _purge_policy_removes=[GOOD_OLD, BAD_1, BAD_2],
            _purge_last_complete=GOOD_OLD)
        assert args == ["forget", "--prune", "bbbb0002", "bbbb0003"]
        assert "protect" in str(task["when"])


class TestPolicyQuery:
    def test_asks_restic_with_the_policy_in_order_and_without_prune(self):
        """The preview keeps the policy's argument order (a set-like
        filter scrambles `--keep-last 1` into a bare `1`) and drops
        --prune so restic's answer is plain JSON."""
        task = _task("Ask restic what the retention policy removes")
        args = _render(
            task["vars"]["backup_args"],
            _purge_list=["forget", "--prune", "--keep-last", "1",
                         "--keep-within", "30d"])
        assert args == ["forget", "--keep-last", "1", "--keep-within",
                        "30d", "--dry-run", "--json"]

    def test_the_real_run_is_skipped_when_nothing_is_left(self):
        task = _task("Purge old backups")
        assert "_purge_nothing_left" in str(task["when"])
