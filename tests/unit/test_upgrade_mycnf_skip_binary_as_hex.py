"""The upgrade's skip-binary-as-hex migration leaves a rendered my.cnf alone.

A gitops pull renders my.cnf from my.cnf.template and fingerprints its
bytes; a pull that sees different bytes reports that a restart is needed.
The render ends the file in two newlines, and the migration's cleaned
content ends in one, so a migration that rewrote my.cnf over that
difference alone left every upgraded gitops host with a false "Restart
needed (my.cnf changed)" on its next pull.
"""

import base64
import os

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
MIGRATION = os.path.join(REPO_ROOT, "roles", "upgrade", "tasks",
                         "migrations", "remove_skip_binary_as_hex.yml")
RENDER_MYCNF = os.path.join(REPO_ROOT, "roles", "gitops", "tasks",
                            "_render_mycnf.yml")

TEMPLATE = (
    "[client]\n\n[mysql]\nskip-binary-as-hex = true\n\n"
    "[mysqld]\ninnodb_buffer_pool_size = {{innodb_buffer_pool_size}}\n"
)


def _tasks(path):
    def walk(tasks):
        for t in tasks or []:
            yield t
            yield from walk(t.get("block"))
    with open(path) as f:
        return list(walk(yaml.safe_load(f)))


def _task(path, name):
    return next(t for t in _tasks(path) if t.get("name") == name)


def _templar(**variables):
    return Templar(loader=DataLoader(), variables=variables)


def _b64(text):
    return base64.b64encode(text.encode()).decode()


def _render_from_template(template):
    task = _task(RENDER_MYCNF, "Render my.cnf content from template")
    expr = task["ansible.builtin.set_fact"]["_mycnf_content"]
    return _templar(
        _mycnf_template_raw={"content": _b64(template)},
        mycnf_vars={"innodb_buffer_pool_size": "2G"},
    ).template(trust_as_template(expr))


def _migration_writes(mycnf):
    facts = _task(MIGRATION, "Compute cleaned my.cnf content")[
        "ansible.builtin.set_fact"]
    variables = {"_mycnf_content": {"content": _b64(mycnf)}}
    for key in ("_mycnf_original", "_mycnf_cleaned"):
        variables[key] = _templar(**variables).template(
            trust_as_template(facts[key]))
    write = next(t for t in _tasks(MIGRATION)
                 if t.get("name", "").startswith("Write cleaned my.cnf"))
    return _templar(**variables).evaluate_conditional(
        trust_as_template(write["when"]))


def test_a_rendered_my_cnf_is_not_rewritten():
    rendered = _render_from_template(TEMPLATE)
    assert rendered.endswith("\n\n")
    assert not _migration_writes(rendered)


def test_a_file_without_a_trailing_newline_is_not_rewritten():
    assert not _migration_writes("[mysql]\nskip-binary-as-hex = true")


def test_skip_binary_as_hex_outside_mysql_is_still_removed():
    assert _migration_writes(
        "[client]\nskip-binary-as-hex = true\n[mysql]\n"
        "skip-binary-as-hex = true\n")
