import unittest
from pathlib import Path


WORKFLOW = (
    Path(__file__).resolve().parents[1]
    / ".github"
    / "workflows"
    / "finish-best-of-update.yml"
).read_text()
UPDATE_WORKFLOW = (
    Path(__file__).resolve().parents[1]
    / ".github"
    / "workflows"
    / "update-best-of-list.yml"
).read_text()


class FinishWorkflowTests(unittest.TestCase):
    def test_reviewed_checkout_precedes_trusted_checkout(self):
        reviewed = WORKFLOW.index("- name: Checkout reviewed repository")
        trusted = WORKFLOW.index("- name: Checkout trusted workflow repository")

        self.assertLess(reviewed, trusted)
        self.assertIn("path: trusted", WORKFLOW[trusted:])

    def test_automatic_finalization_retries_after_three_hour_delay(self):
        for schedule in (
            'cron: "17 21 * * 4"',
            'cron: "17 22 * * 4"',
            'cron: "17 23 * * 4"',
            'cron: "17 0 * * 5"',
            'cron: "17 1 * * 5"',
        ):
            self.assertIn(schedule, WORKFLOW)
        self.assertIn('cron: "17 18 * * 4"', UPDATE_WORKFLOW)
        self.assertNotIn('cron: "0 18 * * 4"', UPDATE_WORKFLOW)

    def test_automatic_finalization_does_not_hold_runner(self):
        self.assertNotIn("workflow_run", WORKFLOW)
        self.assertNotIn("Wait for two-hour review window", WORKFLOW)
        self.assertNotIn('sleep "$remaining"', WORKFLOW)
        self.assertNotIn("SKIP_FINISH", WORKFLOW)

    def test_workflows_pin_ubuntu_runner_image(self):
        self.assertIn("runs-on: ubuntu-24.04", WORKFLOW)
        self.assertIn("runs-on: ubuntu-24.04", UPDATE_WORKFLOW)
        self.assertNotIn("runs-on: ubuntu-latest", WORKFLOW)
        self.assertNotIn("runs-on: ubuntu-latest", UPDATE_WORKFLOW)

    def test_updater_normalizes_and_validates_before_publishing(self):
        collection = UPDATE_WORKFLOW.index("- name: collect direct GitHub and PyPI metadata")
        generator = UPDATE_WORKFLOW.index("- name: update-best-of-list")
        normalization = UPDATE_WORKFLOW.index("- name: normalize generated project count")
        validation = UPDATE_WORKFLOW.index("- name: validate generated weekly update")
        publishing = UPDATE_WORKFLOW.index("- name: push-update")
        section = UPDATE_WORKFLOW[validation:publishing]

        self.assertLess(collection, generator)
        self.assertNotIn("secrets.LIBRARIES_KEY", UPDATE_WORKFLOW)
        self.assertIn("projects_file: metadata/generated/projects_enriched.yaml", UPDATE_WORKFLOW)
        self.assertIn("history/${{ env.HISTORY_DATE }}_projects.csv", UPDATE_WORKFLOW)
        self.assertLess(normalization, validation)
        self.assertLess(validation, publishing)
        self.assertIn("normalize_generated_project_count.py", UPDATE_WORKFLOW[normalization:validation])
        self.assertIn("scripts/validate_generated_update.py", section)
        self.assertIn("--working-tree", section)
        self.assertIn("--allow-upstream-eof-blank-line", section)

    def test_updater_avoids_existing_tags_and_generated_branches(self):
        version_check = UPDATE_WORKFLOW[
            UPDATE_WORKFLOW.index("- name: check-version-tag") :
            UPDATE_WORKFLOW.index("- name: create-update-branch")
        ]
        self.assertIn('git show-ref --tags --verify --quiet -- "refs/tags/${{ env.VERSION }}"', version_check)
        self.assertIn('git ls-remote --exit-code --heads origin "${BRANCH_PREFIX}${VERSION}"', version_check)
        self.assertIn("date '+%Y.%m.%d-%H.%M'", version_check)

    def test_feature_branch_update_is_validated_without_publishing(self):
        for step in (
            "create-update-branch",
            "push-update",
            "create-pull-request",
            "create-release",
        ):
            start = UPDATE_WORKFLOW.index(f"- name: {step}")
            section = UPDATE_WORKFLOW[start : start + 220]
            self.assertIn("github.ref_name == github.event.repository.default_branch", section)
        validation = UPDATE_WORKFLOW[
            UPDATE_WORKFLOW.index("- name: validate generated weekly update") :
            UPDATE_WORKFLOW.index("- name: push-update")
        ]
        self.assertIn('base_ref="$GITHUB_SHA"', validation)
        self.assertIn("retain validated feature-branch preview", UPDATE_WORKFLOW)

    def test_updater_post_processes_generated_wording(self):
        wording = UPDATE_WORKFLOW[
            UPDATE_WORKFLOW.index("- name: soften generated dead-project wording") :
        ]
        self.assertIn("project-quality score", wording)
        self.assertIn("project-popularity score", wording)
        self.assertIn('Path("latest-changes.md")', wording)
        self.assertIn('Path("history") / f"{version_date}_changes.md"', wording)
        self.assertIn("tempfile.NamedTemporaryFile", wording)
        self.assertIn("os.replace(replacement_path, path)", wording)

    def test_scheduled_finalization_discovers_current_update(self):
        schedule = WORKFLOW.index('cron: "17 21 * * 4"')
        section = WORKFLOW[schedule:]

        self.assertIn('today="$(date -u \'+%Y.%m.%d\')"', section)
        self.assertIn('yesterday="$(date -u -d \'1 day ago\' \'+%Y.%m.%d\')"', section)
        self.assertIn('two_days_ago="$(date -u -d \'2 days ago\' \'+%Y.%m.%d\')"', section)
        self.assertIn("gh pr list", section)
        self.assertIn("headRefOid", section)
        self.assertIn('select(.headRefName == ("update/" + .version))', section)
        self.assertIn("No recent open or merged update PR found", section)
        self.assertIn('finalize_mode="complete"', section)
        self.assertIn('finalize_mode="already-merged"', section)
        self.assertIn("Confirm already finalized update", section)
        self.assertIn("exit 1", section)


if __name__ == "__main__":
    unittest.main()
