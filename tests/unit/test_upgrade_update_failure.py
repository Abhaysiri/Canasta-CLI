"""A failed update.php during an upgrade's restart makes the upgrade fail.

The web container starts Apache after update.php fails, so the restart
itself succeeds. The start names the wikis update.php failed for, and the
upgrade records the instance as failed instead of reporting success.
"""

import os

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
START = os.path.join(REPO_ROOT, "roles", "compose", "tasks", "start.yml")
UPGRADE_MAIN = os.path.join(REPO_ROOT, "roles", "upgrade", "tasks", "main.yml")


def _walk(items):
    for item in items:
        if not isinstance(item, dict):
            continue
        yield item
        for key in ("block", "rescue", "always"):
            if key in item:
                yield from _walk(item[key])


def _task(path, name):
    with open(path) as f:
        return next(t for t in _walk(yaml.safe_load(f)) if t.get("name") == name)


def _template(expr, variables):
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(trust_as_template(expr))


def _note(health, podman):
    facts = _task(START, "Note whether update.php failed during the start")
    facts = facts["ansible.builtin.set_fact"]
    variables = {"_start_web_health": health,
                 "_start_web_podman_ready": podman}
    return (_template(facts["_start_update_failed"], variables),
            _template(facts["_start_update_failed_wikis"], variables))


SKIPPED = {"skipped": True}


class TestTheStartNotesTheFailure:
    def test_the_note_is_unconditional(self):
        assert "when" not in _task(
            START, "Note whether update.php failed during the start")

    def test_a_failed_wiki_on_docker(self):
        health = {"ready": True, "update_failed": True,
                  "update_failed_wikis": ["main", "docs"]}
        assert _note(health, SKIPPED) == (True, ["main", "docs"])

    def test_a_failed_wiki_on_podman(self):
        podman = {"ready": True, "update_failed": True,
                  "update_failed_wikis": ["main"]}
        assert _note(SKIPPED, podman) == (True, ["main"])

    def test_a_clean_start(self):
        health = {"ready": True, "update_failed": False,
                  "update_failed_wikis": []}
        assert _note(health, SKIPPED) == (False, [])

    def test_the_warning_names_the_wikis(self):
        msg = _task(START, "Warn that update.php failed")
        msg = msg["ansible.builtin.debug"]["msg"]
        text = _template(msg, {"instance_id": "farm",
                               "_start_update_failed_wikis": ["main", "docs"]})
        assert text.startswith("Warning: update.php failed for wikis main, "
                               "docs of instance 'farm' ")
        assert "canasta maintenance update -i farm" in text
        one = _template(msg, {"instance_id": "farm",
                              "_start_update_failed_wikis": []})
        assert one.startswith("Warning: update.php failed for instance 'farm' ")


class TestTheUpgradeRecordsIt:
    def test_success_is_not_claimed(self):
        report = _task(UPGRADE_MAIN, "Report instance upgraded")
        assert report["when"] == (
            "not (_start_update_failed | default(false) | bool)")

    def test_the_failure_names_the_wikis(self):
        record = _task(UPGRADE_MAIN, "Record the failed update.php")
        expr = record["ansible.builtin.set_fact"]["_upgrade_failures"]
        failures = _template(expr, {"instance_id": "farm",
                                    "_start_update_failed_wikis": ["main"]})
        assert failures == ["'farm': update.php failed for main"]
        failures = _template(expr, {"instance_id": "solo",
                                    "_upgrade_failures": ["'x': other"],
                                    "_start_update_failed_wikis": []})
        assert failures == ["'x': other", "'solo': update.php failed"]
