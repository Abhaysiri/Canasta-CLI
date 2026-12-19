"""Upgrade re-applies the backup schedule persisted in
config/backup-schedule.yml, so a crontab entry lost while the file was kept
(a 4.x gitops pull of a repo a 5.x host already moved) comes back."""

import os

import yaml

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def test_the_move_reapplies_a_persisted_backup_schedule():
    tasks = yaml.safe_load(open(os.path.join(
        REPO_ROOT, "roles", "upgrade", "tasks", "main.yml")))
    task = next(t for t in tasks
                if t.get("name") == "Re-apply the backup schedule from instance state")
    assert task["ansible.builtin.include_tasks"].endswith(
        "backup_schedule_rematerialize.yml")
    assert task["when"] == "_upgrade_backup_schedule.stat.exists"
