import importlib.util
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parent.parent / "scripts" / "release_decisions.py"
_spec = importlib.util.spec_from_file_location("release_decisions", MODULE_PATH)
release_decisions = importlib.util.module_from_spec(_spec)
sys.modules["release_decisions"] = release_decisions
_spec.loader.exec_module(release_decisions)

has_trailer = release_decisions.has_trailer
trailer_value = release_decisions.trailer_value
parse_hold = release_decisions.parse_hold
find_skipped_intermediate_versions = release_decisions.find_skipped_intermediate_versions
resolve_existing_release = release_decisions.resolve_existing_release
conflict_message = release_decisions.conflict_message
resolve_verify_release = release_decisions.resolve_verify_release
release_is_prerelease = release_decisions.release_is_prerelease
outcome_to_status = release_decisions.outcome_to_status
resolve_run_outcome = release_decisions.resolve_run_outcome
resolve_notes_file = release_decisions.resolve_notes_file

# docs/release-policy.md's durable-evidence baseline: sickos's own real,
# already-published v0.23.2 GitHub Release, verified live via
# `gh release view v0.23.2 --json targetCommitish,tagName`.
REAL_V0_23_2_TARGET_COMMITISH = "c8c15c445e920b1ad8c412b7f1b3bb88e0658b33"


class TestHoldTrailer(unittest.TestCase):
    def test_present_trailer_detected(self):
        message = "Batch three accepted merges\n\nReviewed together.\n\nRelease-Hold: true\n"
        result = parse_hold(message)
        self.assertTrue(result["held"])
        self.assertIsNone(result["reason"])

    def test_absent_trailer_not_held(self):
        message = "Add a new recipe\n\nOrdinary pack change.\n"
        result = parse_hold(message)
        self.assertFalse(result["held"])
        self.assertIsNone(result["reason"])

    def test_malformed_trailer_not_detected(self):
        # No blank line separating it from prose -- git's trailer parser
        # requires the trailer block to be its own final paragraph.
        message = "Add a mod\nRelease-Hold: true\n"
        self.assertFalse(has_trailer("Release-Hold", message))

    def test_mention_glued_to_prose_with_no_blank_line_not_detected(self):
        message = (
            "Fix a bug\n"
            "\n"
            "This change should set Release-Hold: true informally but it's just prose\n"
            "in the middle of a paragraph, not its own trailer block.\n"
        )
        self.assertFalse(has_trailer("Release-Hold", message))

    def test_reason_captured_verbatim(self):
        message = (
            "Batch several small merges\n"
            "\n"
            "Holding until the batch is complete.\n"
            "\n"
            "Release-Hold: true\n"
            "Release-Hold-Reason: waiting on two more PRs before cutting a release\n"
        )
        result = parse_hold(message)
        self.assertTrue(result["held"])
        self.assertEqual(result["reason"], "waiting on two more PRs before cutting a release")

    def test_trailer_key_is_case_insensitive(self):
        message = "Subject\n\nBody.\n\nrelease-hold: true\n"
        self.assertTrue(has_trailer("Release-Hold", message))

    def test_only_head_commit_message_is_ever_inspected(self):
        # parse_hold takes exactly one message string -- proving the
        # documented "Rebase and merge" limitation (a trailer on an earlier
        # commit of a multi-commit push is invisible) is a property of this
        # function's own signature, not just asserted in prose: there is no
        # way to hand it more than one commit's message.
        head_commit_message = "Second commit of a rebase-merged push\n\nNo trailer here.\n"
        self.assertFalse(parse_hold(head_commit_message)["held"])

    def test_stranded_trailer_from_squash_composition_fails_closed(self):
        # MINECRAFT-258 incident, verbatim: PR #109's branch head ended in
        # one terminal paragraph (Release-Only: true, then Co-authored-by:),
        # but GitHub's squash-merge composer rebuilt Co-authored-by as a
        # FRESH final paragraph on the merge commit, stranding Release-Only
        # in its own earlier paragraph. git interpret-trailers --parse only
        # reads the last paragraph, so the trailer silently read as absent
        # and should_deploy's existing-trailer-absent default (deploy) fired
        # -- a real unauthorized live server restart, not a hypothetical.
        # Treating "stranded" the same as "absent" is the defect; this must
        # raise instead, the same fail-closed shape as an invalid value.
        message = (
            "MINECRAFT-258: bump Dynamic Battle Axes to 0.2.1 (#109)\n"
            "\n"
            "Pin the arc-sweep-race fix (dynamic-battle-axes v0.2.1) instead of the\n"
            "0.2.0 jar, which still has the client/integrated-server thread race an\n"
            "independent post-merge review found. Patch bump per CONTRIBUTING.md\n"
            "(compatible mod bugfix).\n"
            "\n"
            "\n"
            "Release-Only: true\n"
            "\n"
            "Co-authored-by: brooswit <10604446+brooswit@users.noreply.github.com>\n"
            "Co-authored-by: Claude Sonnet 5 <noreply@anthropic.com>\n"
        )
        with self.assertRaises(ValueError):
            has_trailer("Release-Only", message)
        with self.assertRaises(ValueError):
            trailer_value("Release-Only", message)

    def test_stranded_trailer_with_a_folded_continuation_line_fails_closed(self):
        # Independent review found the first version of this fix used a
        # hand-rolled "every line matches Key: value" regex that rejected
        # a stranded paragraph containing a FOLDED continuation line (no
        # colon at all -- git's own syntax for a wrapped trailer value),
        # so the whole paragraph was silently treated as ordinary prose
        # and the bypass still worked. git itself recognizes this as a
        # valid trailer block; the detector must defer to git, not a regex.
        message = (
            "Subject\n"
            "\n"
            "Release-Only: true\n"
            "Release-Hold: true\n"
            "Release-Hold-Reason: Wait for\n"
            " operator approval\n"
            "\n"
            "Co-authored-by: Example example@example.com (mailto:example@example.com)\n"
        )
        with self.assertRaises(ValueError):
            has_trailer("Release-Only", message)
        with self.assertRaises(ValueError):
            parse_hold(message)

    def test_stranded_trailer_with_an_empty_value_fails_closed(self):
        # Same review finding, other half: an EMPTY trailer value
        # (`Release-Hold-Reason:` with nothing after the colon) is also
        # valid git trailer syntax and was also rejected by the old regex.
        message = (
            "Subject\n"
            "\n"
            "Release-Only: true\n"
            "Release-Hold: true\n"
            "Release-Hold-Reason:\n"
            "\n"
            "Co-authored-by: Example example@example.com (mailto:example@example.com)\n"
        )
        with self.assertRaises(ValueError):
            has_trailer("Release-Only", message)
        with self.assertRaises(ValueError):
            parse_hold(message)

    def test_stranded_release_hold_also_fails_closed(self):
        # Same mechanism, but for the publication-hold trailer parse_hold
        # itself uses -- item 3 of the MINECRAFT-258 review: this was a
        # latent, not-yet-fired failure mode (Release-Hold has not yet been
        # used on a squash merge), covered by the same fix since both
        # callers share has_trailer/trailer_value.
        message = (
            "Batch three accepted merges (#200)\n"
            "\n"
            "Holding until the batch is complete.\n"
            "\n"
            "Release-Hold: true\n"
            "\n"
            "Co-authored-by: someone <someone@example.com>\n"
        )
        with self.assertRaises(ValueError):
            parse_hold(message)

    def test_trailer_recognized_in_final_paragraph_is_not_flagged_as_stranded(self):
        # The normal shape -- Release-Hold genuinely IS in the final
        # paragraph alongside Co-authored-by -- must not raise just because
        # an earlier paragraph also happens to be trailer-shaped.
        message = (
            "Subject\n"
            "\n"
            "Body.\n"
            "\n"
            "Reviewed-by: someone <someone@example.com>\n"
            "\n"
            "Release-Hold: true\n"
            "Co-authored-by: someone <someone@example.com>\n"
        )
        result = parse_hold(message)
        self.assertTrue(result["held"])


class TestSkippedIntermediateVersions(unittest.TestCase):
    def test_all_versions_released_none_skipped(self):
        history = ["0.23.0", "0.23.1", "0.23.2"]
        released = {"0.23.0", "0.23.1", "0.23.2"}
        self.assertEqual(find_skipped_intermediate_versions(history, released), [])

    def test_middle_version_dropped_by_concurrency_is_detected(self):
        history = ["0.23.0", "0.23.1", "0.23.2"]
        released = {"0.23.0", "0.23.2"}
        self.assertEqual(find_skipped_intermediate_versions(history, released), ["0.23.1"])

    def test_duplicates_in_history_reported_once(self):
        history = ["0.23.0", "0.23.1", "0.23.1", "0.23.2"]
        released = {"0.23.0", "0.23.2"}
        self.assertEqual(find_skipped_intermediate_versions(history, released), ["0.23.1"])

    def test_order_follows_first_appearance(self):
        history = ["0.23.2", "0.23.1", "0.23.0"]
        released = {"0.23.2"}
        self.assertEqual(find_skipped_intermediate_versions(history, released), ["0.23.1", "0.23.0"])


class TestResolveExistingRelease(unittest.TestCase):
    def test_no_release_exists(self):
        result = resolve_existing_release(None, "a" * 40)
        self.assertEqual(result["branch"], "no_release")

    def test_same_version_same_sha_is_replay(self):
        sha = "a" * 40
        result = resolve_existing_release(sha, sha)
        self.assertEqual(result["branch"], "replay")

    def test_same_version_different_sha_is_conflict(self):
        result = resolve_existing_release("a" * 40, "b" * 40)
        self.assertEqual(result["branch"], "conflict")
        self.assertEqual(result["existing_sha"], "a" * 40)
        self.assertEqual(result["this_sha"], "b" * 40)

    def test_conflict_message_names_both_shas(self):
        message = conflict_message("0.24.0", "a" * 40, "b" * 40)
        self.assertIn("a" * 40, message)
        self.assertIn("b" * 40, message)
        self.assertIn("0.24.0", message)

    def test_conflict_against_real_published_history_with_fabricated_different_sha(self):
        # docs/release-policy.md's own precedent for exercising this branch
        # safely: run the check function against a real, already-published
        # release with a fabricated *different* sha, never a real publish.
        result = resolve_existing_release(REAL_V0_23_2_TARGET_COMMITISH, "f" * 40)
        self.assertEqual(result["branch"], "conflict")


class TestResolveNotesFile(unittest.TestCase):
    """MINECRAFT-49: notes-file passthrough to reusable-release.yml@v1."""

    def test_existing_notes_file_returns_repo_relative_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_root = Path(tmp)
            releases_dir = repo_root / "docs" / "releases"
            releases_dir.mkdir(parents=True)
            (releases_dir / "0.24.0.md").write_text("Notes for 0.24.0\n", encoding="utf-8")

            result = resolve_notes_file("0.24.0", repo_root)

            self.assertEqual(result, "docs/releases/0.24.0.md")

    def test_missing_notes_file_returns_empty_string(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_root = Path(tmp)

            result = resolve_notes_file("0.24.0", repo_root)

            # Empty, never a path that doesn't exist -- reusable-release.yml@v1
            # treats "" as unset but fails the run loudly on a non-empty path
            # it can't resolve to a real file.
            self.assertEqual(result, "")

    def test_other_versions_notes_file_does_not_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_root = Path(tmp)
            releases_dir = repo_root / "docs" / "releases"
            releases_dir.mkdir(parents=True)
            (releases_dir / "0.23.0.md").write_text("Notes for a different version\n", encoding="utf-8")

            result = resolve_notes_file("0.24.0", repo_root)

            self.assertEqual(result, "")


def workflow_text():
    return (MODULE_PATH.parent.parent / ".github/workflows/release.yml").read_text(encoding="utf-8")


def workflow_job(name):
    """The text of one job, up to the next job at the same indentation."""
    body = workflow_text().split("\njobs:\n", 1)[1].split(f"\n  {name}:\n", 1)[1]
    return re.split(r"\n  (?=[a-z][a-z-]*:\n)", body, maxsplit=1)[0]


class TestReleaseWorkflowRuntimeContract(unittest.TestCase):
    def test_a_github_release_never_waits_for_modrinth(self):
        """Every Modrinth listing is gone. No line that runs may read a
        Modrinth setting, hand secrets to the shared workflow, or call the
        Modrinth command line."""
        active = "\n".join(line for line in workflow_text().splitlines() if not line.lstrip().startswith("#"))
        for word in ("modrinth", "rinth", "secrets:", "secrets."):
            self.assertNotIn(word, active.lower())

    def test_first_attempt_goes_straight_to_the_github_release(self):
        release = workflow_job("release")
        self.assertIn("needs: [check-existing]", release)
        self.assertIn("needs.check-existing.outputs.branch == 'no_release'", release)
        self.assertIn("reusable-release.yml@v1", release)
        self.assertIn("outputs.prerelease == 'false'", release)

    def test_prerelease_has_one_dedicated_publisher_and_cannot_be_latest(self):
        beta = workflow_job("release-prerelease")
        self.assertIn("needs: [check-existing]", beta)
        self.assertIn("outputs.branch == 'no_release'", beta)
        self.assertIn("outputs.prerelease == 'true'", beta)
        self.assertIn("prerelease: true", beta)
        self.assertIn("make_latest: false", beta)
        self.assertIn("make pack-check check pack-verify", beta)
        self.assertIn('test "$(git rev-parse HEAD)" = "$SHA"', beta)
        self.assertIn("needs.check-existing.outputs.sha", beta)
        self.assertIn("expected missing release (404)", beta.lower())
        self.assertNotIn("reusable-release.yml@v1", beta)

    def test_read_back_covers_first_attempts_and_replays_and_cannot_write(self):
        verify = workflow_job("verify-release")
        self.assertIn("always()", verify)
        self.assertIn("needs.release.result == 'success'", verify)
        self.assertIn("needs.release-prerelease.result == 'success'", verify)
        self.assertIn("needs.check-existing.outputs.branch == 'replay'", verify)
        self.assertIn("contents: read", verify)
        self.assertNotIn("write", verify.split("steps:", 1)[0])

    def test_record_outcome_can_write_commit_status(self):
        outcome = workflow_job("record-outcome")
        self.assertIn("statuses: write", outcome)
        self.assertIn("needs: [check-hold, check-existing, release, release-prerelease, verify-release]", outcome)
        self.assertIn("needs.release-prerelease.result", outcome)

    def test_every_needed_job_exists(self):
        text = workflow_text().split("\njobs:\n", 1)[1]
        jobs = set(re.findall(r"(?m)^  ([a-z][a-z-]*):$", text))
        needed = {name.strip() for group in re.findall(r"needs: \[(.*?)\]", text) for name in group.split(",")}
        self.assertEqual(needed - jobs, set())


class TestNotesFileWorkflowWiring(unittest.TestCase):
    """MINECRAFT-49: the release job really uses the notes file that
    check-existing resolved, not just the decision function in isolation."""

    def test_check_existing_exposes_notes_file_output(self):
        existing = workflow_job("check-existing")
        self.assertIn("notes_file: ${{ steps.notes.outputs.path }}", existing)
        self.assertIn("resolve-notes-file \\", existing)

    def test_fresh_release_job_passes_notes_file_input(self):
        release_job = workflow_job("release")
        self.assertIn("notes-file: ${{ needs.check-existing.outputs.notes_file }}", release_job)


class TestPrereleaseChannel(unittest.TestCase):
    def test_real_semver_suffix_not_build_metadata_sets_prerelease(self):
        for version in ("0.75.0-beta.1", "1.0.0-rc.2+build-5", "2.0.0-alpha", "1.2.3-0"):
            self.assertIs(release_is_prerelease(version), True)
        for version in ("0.74.1", "1.0.0", "1.0.0+build-with-hyphen"):
            self.assertIs(release_is_prerelease(version), False)
        for version in ("v0.75.0", "0.75", "01.75.0", "0.75.0-", "0.75.0-beta.01", "0.75.0+", "0.75.0-beta..1"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                release_is_prerelease(version)

    def test_cli_marks_first_attempt_and_replay_with_exact_channel(self):
        for version, pre in (("0.75.0-beta.1", "true"), ("0.75.0", "false")):
            for existing in ("", "a" * 40):
                result = subprocess.run([sys.executable, str(MODULE_PATH), "check-existing",
                    "--version", version, "--sha", "a" * 40, "--existing-target-commitish", existing],
                    check=True, capture_output=True, text=True)
                self.assertIn("prerelease=" + pre, result.stdout)
                self.assertIn("branch=" + ("replay" if existing else "no_release"), result.stdout)


class TestVerifyRelease(unittest.TestCase):
    def verify(self, **changes):
        release = {
            "tag_name": "v0.24.0",
            "target_commitish": "a" * 40,
            "draft": False,
            "prerelease": False,
            "assets": [{"name": "Sickos-0.24.0.mrpack", "state": "uploaded", "digest": "sha256:" + "b" * 64}],
        }
        release.update(changes)
        return resolve_verify_release(
            release, expected_version="0.24.0", expected_sha="a" * 40, pack_name="Sickos")

    def test_exact_release_is_published_and_says_modrinth_is_off(self):
        result = self.verify()
        self.assertEqual(result["outcome"], "published")
        self.assertIn("v0.24.0 == aaaaaaaa", result["detail"])
        self.assertIn("Modrinth publishing is off", result["detail"])

    def test_unreadable_release_is_failed(self):
        result = resolve_verify_release(None, expected_version="0.24.0", expected_sha="a" * 40, pack_name="Sickos")
        self.assertEqual(result["outcome"], "failed")

    def test_any_mismatch_is_failed_never_a_silent_pass(self):
        good = {"name": "Sickos-0.24.0.mrpack", "state": "uploaded", "digest": "sha256:" + "b" * 64}
        for changes in (
            {"tag_name": "v0.23.9"},
            {"target_commitish": "main"},
            {"draft": True},
            {"draft": None},
            {"prerelease": True},
            {"prerelease": None},
            {"prerelease": "false"},
            {"assets": []},
            {"assets": [good, good]},
            {"assets": [{**good, "name": "Sickos-0.23.9.mrpack"}]},
            {"assets": [{**good, "state": "starter"}]},
            {"assets": [{**good, "digest": None}]},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.verify(**changes)["outcome"], "failed")

    def test_beta_must_be_public_prerelease_and_never_stable_metadata(self):
        version = "0.75.0-beta.1"
        record = {"tag_name": "v" + version, "target_commitish": "a" * 40, "draft": False,
                  "prerelease": True,
                  "assets": [{"name": "Sickos-" + version + ".mrpack", "state": "uploaded", "digest": "sha256:" + "b" * 64}]}
        def verify():
            return resolve_verify_release(record, expected_version=version, expected_sha="a" * 40, pack_name="Sickos")
        self.assertEqual(verify()["outcome"], "published")
        for value in (False, None, "true"):
            record["prerelease"] = value
            self.assertEqual(verify()["outcome"], "failed")
            self.assertIn("prerelease", verify()["detail"])
        del record["prerelease"]
        self.assertEqual(verify()["outcome"], "failed")

    def test_command_line_treats_an_empty_file_as_unreadable(self):
        with tempfile.TemporaryDirectory() as directory:
            record = Path(directory) / "release.json"
            record.write_text("", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(MODULE_PATH), "verify-release", "--release-json-file", str(record),
                 "--expected-version", "0.24.0", "--expected-sha", "a" * 40, "--pack-name", "Sickos"],
                check=True, capture_output=True, text=True)
        self.assertIn("outcome=failed", result.stdout)


class TestOutcomeToStatus(unittest.TestCase):
    def test_held_is_error_never_failure_or_success(self):
        result = outcome_to_status("held", "HELD")
        self.assertEqual(result["state"], "error")

    def test_skipped_is_error(self):
        result = outcome_to_status("skipped", "SKIPPED")
        self.assertEqual(result["state"], "error")

    def test_publishing_is_pending(self):
        result = outcome_to_status("publishing", "PUBLISHING")
        self.assertEqual(result["state"], "pending")

    def test_published_is_the_only_success(self):
        result = outcome_to_status("published", "PUBLISHED")
        self.assertEqual(result["state"], "success")

    def test_failed_is_failure(self):
        result = outcome_to_status("failed", "FAILED")
        self.assertEqual(result["state"], "failure")

    def test_unknown_outcome_raises(self):
        with self.assertRaises(ValueError):
            outcome_to_status("not-a-real-outcome", "x")


class TestResolveRunOutcome(unittest.TestCase):
    def test_held_short_circuits_everything_else(self):
        result = resolve_run_outcome(
            held=True, held_reason="batching merges",
            existing_branch="no_release", conflict_detail=None,
            release_job_result="success",
            verify_outcome="published", verify_detail="irrelevant",
        )
        self.assertEqual(result["outcome"], "held")
        self.assertEqual(result["state"], "error")
        self.assertIn("batching merges", result["description"])

    def test_conflict_is_failed(self):
        result = resolve_run_outcome(
            held=False, held_reason=None,
            existing_branch="conflict", conflict_detail="sha mismatch",
            release_job_result=None,
            verify_outcome=None, verify_detail=None,
        )
        self.assertEqual(result["outcome"], "failed")
        self.assertEqual(result["state"], "failure")

    def test_first_attempt_published(self):
        result = resolve_run_outcome(
            held=False, held_reason=None,
            existing_branch="no_release", conflict_detail=None,
            release_job_result="success",
            verify_outcome="published", verify_detail="v0.24.0 == abcdef12",
        )
        self.assertEqual(result["outcome"], "published")
        self.assertEqual(result["state"], "success")

    def test_first_attempt_build_failure(self):
        result = resolve_run_outcome(
            held=False, held_reason=None,
            existing_branch="no_release", conflict_detail=None,
            release_job_result="failure",
            verify_outcome=None, verify_detail=None,
        )
        self.assertEqual(result["outcome"], "failed")

    def test_first_attempt_verify_publication_mismatch(self):
        result = resolve_run_outcome(
            held=False, held_reason=None,
            existing_branch="no_release", conflict_detail=None,
            release_job_result="success",
            verify_outcome="failed", verify_detail="filename mismatch",
        )
        self.assertEqual(result["outcome"], "failed")

    def test_replay_that_reads_back_correctly_is_published(self):
        result = resolve_run_outcome(
            held=False, held_reason=None,
            existing_branch="replay", conflict_detail=None,
            release_job_result="skipped",
            verify_outcome="published", verify_detail="GitHub Release v0.24.0 == abcdef12",
        )
        self.assertEqual(result["outcome"], "published")

    def test_replay_that_does_not_read_back_is_failed(self):
        for outcome in ("failed", None):
            with self.subTest(outcome=outcome):
                result = resolve_run_outcome(
                    held=False, held_reason=None,
                    existing_branch="replay", conflict_detail=None,
                    release_job_result="skipped",
                    verify_outcome=outcome, verify_detail="wrong commit",
                )
                self.assertEqual(result["outcome"], "failed")

    def test_published_description_fits_a_commit_status(self):
        verified = resolve_verify_release(
            {"tag_name": "v10.100.1000", "target_commitish": "a" * 40, "draft": False, "prerelease": False,
             "assets": [{"name": "Sickos-10.100.1000.mrpack", "state": "uploaded", "digest": "sha256:" + "b" * 64}]},
            expected_version="10.100.1000", expected_sha="a" * 40, pack_name="Sickos")
        result = resolve_run_outcome(
            held=False, held_reason=None, existing_branch="no_release", conflict_detail=None,
            release_job_result="success",
            verify_outcome=verified["outcome"], verify_detail=verified["detail"])
        self.assertEqual(result["outcome"], "published")
        self.assertLessEqual(len(result["description"]), 140)

    def test_unrecognized_shape_fails_closed(self):
        result = resolve_run_outcome(
            held=False, held_reason=None,
            existing_branch="something-unexpected", conflict_detail=None,
            release_job_result=None,
            verify_outcome=None, verify_detail=None,
        )
        self.assertEqual(result["outcome"], "failed")


if __name__ == "__main__":
    unittest.main()
