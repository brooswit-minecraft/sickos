"""Only the explicitly authorized provider-neutral server receiver may deploy.

Sickos 0.74.0 needs a new world, so it must never land on a server that still
runs an older Sickos. The retired Modrinth-era write paths stay removed. John later authorized
separate staging and production hosting through the fixed SSH receiver only.
This guard keeps every other legacy/implicit server access path denied.

GitHub only runs a manual or chained workflow that exists on the default
branch, so a workflow that is absent here cannot be started from the Actions
page, by a release, or from an old branch or tag either.
"""
import os
import re
import subprocess
import tempfile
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
    "rinth-listing.yml": {"MODRINTH_TOKEN"},
    "verified-server-deploy.yml": {"SICKOS_DEPLOY_SSH_KEY", "SICKOS_DEPLOY_KNOWN_HOSTS"},
    READ_ONLY_WORKFLOW: {
        "SERVER_SFTP_USERNAME", "SERVER_SFTP_PASSWORD",
        "SERVER_SFTP_PRIVATE_KEY", "SERVER_SFTP_KNOWN_HOSTS",
    },
}
ALLOWED_SHARED_WORKFLOWS = {
    "reusable-ci.yml", "reusable-dependency-check.yml", "reusable-release.yml",
}
REMOVED = (
    ".github/workflows/server-update.yml", ".github/workflows/server-tuning.yml",
    ".github/workflows/reset-world.yml", ".github/workflows/save-on.yml",
    ".github/workflows/place-demo-car.yml", ".github/workflows/inspect-reset-target.yml",
    ".github/workflows/modrinth-sync.yml", ".github/workflows/rinth-icon.yml",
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
    if name != "verified-server-deploy.yml" and (re.search(r"^\s*workflow_run\s*:", text, re.MULTILINE) or re.search(
            r"^on:.*\bworkflow_run\b", text, re.MULTILINE)):
        problems.append("runs after another workflow (workflow_run)")
    if re.search(r"secrets:\s*[\"']?inherit", text):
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
    if name != "verified-server-deploy.yml" and re.search(r"(?m)^\s*(?:run:\s*)?(?:ssh|scp|rsync)\s", text):
        problems.append("unapproved SSH transfer")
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

    def test_new_deploy_contract_is_narrow(self):
        deploy = code((WORKFLOWS / "verified-server-deploy.yml").read_text())
        for fragment in ("workflows: [CI]", "types: [completed]", "branches: [main]",
                         "workflow_run.conclusion == 'success'", "workflow_run.event == 'push'",
                         "workflow_run.head_branch == 'main'", "workflow_dispatch:",
                         "github.ref == 'refs/heads/main'",
                         "workflow_run.head_repository.full_name == github.repository",
                         "environment: sickos-${{ needs.preflight.outputs.target }}", "cancel-in-progress: false",
                         "needs: preflight", "needs.preflight.outputs.decision == 'eligible'",
                         "vars.SICKOS_DEPLOY_ENABLED == 'true'", "StrictHostKeyChecking=yes",
                         "GlobalKnownHostsFile=/dev/null", "UserKnownHostsFile=", "ClearAllForwardings=yes",
                         "steps.recheck.outputs.asset_digest == steps.gate.outputs.asset_digest",
                         '"$USER@$HOST" sickos-receive < "$RUNNER_TEMP/sickos-runtime.tar.gz"'):
            self.assertIn(fragment, deploy)
        preflight, protected = deploy.split("\n  deploy:\n", 1)
        self.assertNotIn("secrets.", preflight)
        self.assertNotIn("environment: sickos-", preflight)
        self.assertNotIn("workflow_call:", deploy)
        self.assertNotIn("secrets: inherit", deploy)
        self.assertNotIn("upload-artifact", deploy)
        self.assertLess(protected.index("Check protected deployment credentials before building"),
                        protected.index("Materialize private exact server bundle"))
        release = code((WORKFLOWS / "release.yml").read_text())
        self.assertIn("needs.verify-release.outputs.outcome == 'published'", release)
        self.assertIn("needs.check-existing.outputs.prerelease == 'false'", release)
        self.assertIn("github.event.action == 'published'", release)
        self.assertIn("!github.event.release.prerelease", release)
        self.assertEqual(2, release.count("gh workflow run verified-server-deploy.yml"))
        self.assertFalse((WORKFLOWS / "staging-server-deploy.yml").exists())
        self.assertFalse((WORKFLOWS / "production-server-deploy.yml").exists())
        self.assertEqual({"server_host.py", "server_gate.py", "build_bundle.py", "server_console.py"},
                         {p.name for p in (ROOT / "deploy").glob("*.py")})

    def test_credential_diagnostics_are_early_and_do_not_print_contents(self):
        good = {"HOST": "staging.example.invalid", "PORT": "22", "USER": "receiver",
                "SSH_KEY": "fake-key-never-print", "KNOWN_HOSTS": "fake-host-key-never-print"}
        def check(**changes):
            env = {**os.environ, **good, **changes}
            result = subprocess.run(["bash", str(ROOT / "deploy/check_credentials.sh")],
                                    env=env, capture_output=True, text=True)
            self.assertNotIn(good["SSH_KEY"], result.stdout + result.stderr)
            self.assertNotIn(good["KNOWN_HOSTS"], result.stdout + result.stderr)
            return result
        self.assertEqual(0, check().returncode)
        for key, name, value in (("SSH_KEY", "SICKOS_DEPLOY_SSH_KEY", ""),
                                 ("KNOWN_HOSTS", "SICKOS_DEPLOY_KNOWN_HOSTS", ""),
                                 ("HOST", "SICKOS_DEPLOY_HOST", ""),
                                 ("USER", "SICKOS_DEPLOY_USER", ""),
                                 ("PORT", "SICKOS_DEPLOY_PORT", "70000"),
                                 ("PORT", "SICKOS_DEPLOY_PORT", "0")):
            with self.subTest(key=key, value=value):
                result = check(**{key: value})
                self.assertNotEqual(0, result.returncode)
                self.assertIn(name, result.stderr)

    def test_direct_event_identity_rejects_malformed_inputs(self):
        # Execute the actual workflow's no-credentials identity gate with fake inputs.
        workflow = (WORKFLOWS / "verified-server-deploy.yml").read_text()
        block = workflow.split("id: identify", 1)[1].split("        run: |\n", 1)[1].split("      - uses:", 1)[0]
        script = "\n".join(line[10:] for line in block.splitlines())
        good = {"TARGET": "production", "SOURCE_SHA": "a" * 40, "SEQUENCE": "41", "RELEASE_TAG": "v0.74.1"}
        with tempfile.TemporaryDirectory() as d:
            output = Path(d) / "output"
            def check(**changes):
                output.write_text("")
                env = {**os.environ, **good, **changes, "GITHUB_OUTPUT": str(output)}
                result = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True)
                return result, output.read_text()
            result, body = check()
            self.assertEqual(0, result.returncode)
            self.assertEqual(f"target=production\nsha={'a'*40}\nsequence=41\ntag=v0.74.1\n", body)
            result, body = check(TARGET="staging", RELEASE_TAG="")
            self.assertEqual(0, result.returncode)
            self.assertIn("target=staging\n", body)
            for changes in ({"SEQUENCE": "1.5"}, {"SEQUENCE": "0"}, {"SOURCE_SHA": "abc"},
                            {"RELEASE_TAG": "v0.75.0-beta.1"}, {"TARGET": "staging"}):
                with self.subTest(changes=changes):
                    result, body = check(**changes)
                    self.assertNotEqual(0, result.returncode)
                    self.assertEqual("", body)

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
