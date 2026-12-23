"""Nothing in this repository may reach a hosted Minecraft server.

Sickos 0.74.0 needs a new world, so it must never land on a server that still
runs an older Sickos. Every job that could deploy to, restart, reconfigure or
reset a server was removed, and this test keeps them out. It works from short
lists of what IS allowed, so anything new fails here until someone reviews it.

GitHub only runs a manual or chained workflow that exists on the default
branch, so a workflow that is absent here cannot be started from the Actions
page, by a release, or from an old branch or tag either.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"

# The one job that still opens a connection to the former server. It lists
# backup names and sizes so old saves can be found, and it writes nothing.
READ_ONLY_WORKFLOW = "inspect-backups.yml"
READ_ONLY_SCRIPT = "inspect-backups.py"

AUTO_BUMP = {"MODRINTH_TOKEN", "SICKOS_DISPATCH_APP_PRIVATE_KEY", "SICKOS_DISPATCH_TOKEN"}
ALLOWED_SECRETS = {
    "da-auto-bump.yml": AUTO_BUMP | {"GITHUB_TOKEN"},
    "mod-auto-bump-poll.yml": AUTO_BUMP,
    "rinth-dogfood.yml": {"MODRINTH_TOKEN"},
    "rinth-icon.yml": {"MODRINTH_TOKEN"},
    "rinth-listing.yml": {"MODRINTH_TOKEN"},
    READ_ONLY_WORKFLOW: {
        "SERVER_SFTP_USERNAME", "SERVER_SFTP_PASSWORD",
        "SERVER_SFTP_PRIVATE_KEY", "SERVER_SFTP_KNOWN_HOSTS",
    },
}
ALLOWED_SHARED_WORKFLOWS = {
    "reusable-ci.yml", "reusable-dependency-check.yml",
    "reusable-release.yml", "reusable-modrinth-sync.yml",
}
# The shared Modrinth listing workflow declares no secrets, so it can only be
# given all of them. That is allowed for this one reviewed commit, which reads
# MODRINTH_TOKEN alone, and for nothing else.
INHERIT_ALLOWED = {
    "modrinth-sync.yml": "brooswit-minecraft/schematic/.github/workflows/"
                         "reusable-modrinth-sync.yml@e9f415720c06dfbd0ef4c790f5b1ccaa5ac41ce9",
}
REMOVED = (
    ".github/workflows/server-update.yml", ".github/workflows/server-tuning.yml",
    ".github/workflows/reset-world.yml", ".github/workflows/save-on.yml",
    ".github/workflows/place-demo-car.yml", ".github/workflows/inspect-reset-target.yml",
    "scripts/sync-server-config.py", "scripts/reset-server-world.py",
    "scripts/reset-world.py", "scripts/save-on.py", "scripts/place-demo-car.py",
    "scripts/inspect-reset-target.py", "scripts/generate-default-servers.py",
    "server-config.json", "config/defaultoptions/servers.dat",
)
SERVER_ACCESS = re.compile(
    r"SERVER_(?:SFTP|RCON|HOST|PORT|PATH)|MODRINTH_SERVER_ID|reusable-server-update"
    r"|(?<!no_)server_deploy|paramiko|\bsftp\b|\brcon\b|\blftp\b|pterodactyl", re.IGNORECASE)
SERVER_COMMAND = re.compile(r"\bservers\s+(?!list\b|get\b)(?:upstream|power|exec|\")")
SFTP_WRITES = re.compile(
    r"\.(?:put|putfo|remove|unlink|rename|posix_rename|mkdir|rmdir|truncate|chmod|chown|"
    r"symlink|utime|exec_command|invoke_shell)\s*\(|\.open\([^)]*[\"'][^\"')]*[wax+]b?[\"']\s*\)")


def code(text):
    """The file without whole-line comments, which may explain history."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def workflow_problems(name, text):
    """Why this workflow could reach a hosted server; empty when it can't."""
    text = code(text)
    problems = []
    if re.search(r"^\s*workflow_run\s*:", text, re.MULTILINE) or re.search(
            r"^on:.*\bworkflow_run\b", text, re.MULTILINE):
        problems.append("runs after another workflow (workflow_run)")
    callers = re.findall(r"uses:\s*(\S+/\.github/workflows/\S+)", text)
    if re.search(r"secrets:\s*[\"']?inherit", text) and callers != [INHERIT_ALLOWED.get(name)]:
        problems.append("passes every repository secret on (secrets: inherit)")
    if re.search(r"secrets\s*\[|toJSON\(\s*secrets", text, re.IGNORECASE):
        problems.append("reads secrets by a computed name")
    used = set(re.findall(r"secrets\.([A-Za-z_][A-Za-z0-9_]*)", text))
    extra = used - ALLOWED_SECRETS.get(name, {"GITHUB_TOKEN"})
    if extra:
        problems.append("uses secrets that are not on its list: " + ", ".join(sorted(extra)))
    shared = set(re.findall(r"/\.github/workflows/([\w.-]+\.ya?ml)@", text))
    if shared - ALLOWED_SHARED_WORKFLOWS:
        problems.append("calls a shared workflow that is not on the list: "
                        + ", ".join(sorted(shared - ALLOWED_SHARED_WORKFLOWS)))
    if SERVER_COMMAND.search(text):
        problems.append("changes a hosted server through rinth")
    if name != READ_ONLY_WORKFLOW and SERVER_ACCESS.search(text):
        problems.append("names server access: " + SERVER_ACCESS.search(text).group(0))
    return problems


class NoServerDeployTest(unittest.TestCase):
    def test_no_workflow_can_reach_a_server(self):
        files = sorted(p for p in WORKFLOWS.iterdir() if p.is_file())
        self.assertTrue(files)
        for path in files:
            with self.subTest(workflow=path.name):
                self.assertEqual([], workflow_problems(path.name, path.read_text(encoding="utf-8")))

    def test_no_script_can_reach_a_server(self):
        for path in sorted((ROOT / "scripts").rglob("*")):
            if path.suffix not in {".py", ".sh", ".js", ".ts"} or path.name == READ_ONLY_SCRIPT:
                continue
            with self.subTest(script=path.name):
                match = SERVER_ACCESS.search(code(path.read_text(encoding="utf-8")))
                self.assertIsNone(match, match and match.group(0))

    def test_the_backup_listing_stays_manual_and_read_only(self):
        workflow = code((WORKFLOWS / READ_ONLY_WORKFLOW).read_text(encoding="utf-8"))
        triggers = workflow.split("\non:\n", 1)[1].split("\npermissions:", 1)[0].split()
        self.assertEqual(["workflow_dispatch:"], triggers)
        scripts = re.findall(r"scripts/[\w./-]+", workflow)
        self.assertEqual(["scripts/" + READ_ONLY_SCRIPT], scripts)
        source = (ROOT / "scripts" / READ_ONLY_SCRIPT).read_text(encoding="utf-8")
        self.assertIsNone(SFTP_WRITES.search(source))
        self.assertNotIn("SERVER_RCON", workflow + source)

    def test_a_release_carries_no_secrets(self):
        release = code((WORKFLOWS / "release.yml").read_text(encoding="utf-8"))
        self.assertNotRegex(release, r"(?m)^\s*secrets:")
        self.assertNotIn("secrets.", release)

    def test_removed_files_stay_removed(self):
        for name in REMOVED:
            with self.subTest(file=name):
                self.assertFalse((ROOT / name).exists())


class GuardCatchesTest(unittest.TestCase):
    """The guard itself: each former way to the server must be reported."""

    def assert_caught(self, text, name="anything-new.yml"):
        self.assertTrue(workflow_problems(name, text), text)

    def test_a_harmless_workflow_passes(self):
        self.assertEqual([], workflow_problems(
            "new.yml", "on:\n  push:\njobs:\n  a:\n    steps:\n      - run: make check\n"))

    def test_release_chain(self):
        self.assert_caught("on:\n  workflow_run:\n    workflows: [Release]\n")
        self.assert_caught("on: [push, workflow_run]\n")

    def test_shared_server_workflow(self):
        self.assert_caught("jobs:\n  a:\n    uses: brooswit-minecraft/schematic/"
                           ".github/workflows/reusable-server-update.yml@v1\n")

    def test_server_credentials(self):
        self.assert_caught("env:\n  P: ${{ secrets.SERVER_SFTP_PASSWORD }}\n")
        self.assert_caught("env:\n  P: ${{ secrets.SERVER_RCON_PASSWORD }}\n", READ_ONLY_WORKFLOW)
        self.assert_caught("env:\n  P: ${{ secrets.SOMETHING_NEW }}\n")
        self.assert_caught("env:\n  H: ${{ vars.SERVER_SFTP_HOST }}\n")

    def test_all_secrets_at_once(self):
        self.assert_caught("jobs:\n  a:\n    secrets: inherit\n")
        self.assert_caught("jobs:\n  a:\n    uses: brooswit-minecraft/schematic/.github/workflows/"
                           "reusable-modrinth-sync.yml@v1\n    secrets: inherit\n", "modrinth-sync.yml")
        self.assert_caught("env:\n  ALL: ${{ toJSON(secrets) }}\n")
        self.assert_caught("env:\n  P: ${{ secrets[matrix.name] }}\n")

    def test_repointing_through_modrinth(self):
        self.assert_caught('run: rinth servers upstream "$ID" --version 1\n', "rinth-dogfood.yml")

    def test_a_write_in_the_backup_listing(self):
        for line in ("sftp.put(a, b)", "sftp.remove(a)", 'sftp.open(p, "wb")', "sftp.rename(a, b)"):
            with self.subTest(line=line):
                self.assertIsNotNone(SFTP_WRITES.search(line))
        self.assertIsNone(SFTP_WRITES.search('sftp.open(root + "/server.properties", "rb")'))


if __name__ == "__main__":
    unittest.main()
