from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from collect_direct_metadata import GitHubOnlyRedirect, collect, fetch_public_json


class DirectMetadataTests(unittest.TestCase):
    def test_github_and_pypi_enrichment(self) -> None:
        project = {
            "name": "Example",
            "category": "tools",
            "description": "Curated project description",
            "github_id": "owner/repo/",
            "pypi_id": "example",
        }
        github = {
            "html_url": "https://github.com/owner/repo",
            "homepage": "",
            "created_at": "2020-01-01T00:00:00Z",
            "pushed_at": "2026-12-01T00:00:00Z",
            "stargazers_count": 12,
            "forks_count": 3,
            "subscribers_count": 2,
            "open_issues_count": 1,
            "license": {"spdx_id": "MIT"},
        }
        pypi = {
            "info": {"version": "1.2.0", "home_page": ""},
            "releases": {
                "1.0.0": [{"upload_time_iso_8601": "2024-01-01T00:00:00Z"}],
                "1.2.0": [{"upload_time_iso_8601": "2026-12-02T00:00:00Z"}],
            },
        }
        with patch("collect_direct_metadata.fetch_github_json", return_value=github) as github_fetch, patch(
            "collect_direct_metadata.fetch_public_json", return_value=pypi
        ) as pypi_fetch:
            output, warnings = collect({"projects": [project]}, token="test-token", timeout=5)
        self.assertEqual(warnings, [])
        self.assertEqual(output["projects"][0]["homepage"], "https://github.com/owner/repo")
        self.assertEqual(output["projects"][0]["star_count"], 12)
        self.assertEqual(output["projects"][0]["release_count"], 2)
        self.assertEqual(output["projects"][0]["latest_stable_release_number"], "1.2.0")
        self.assertEqual(
            output["projects"][0]["latest_stable_release_published_at"],
            datetime(2026, 12, 2),
        )
        github_fetch.assert_called_once_with("owner/repo", token="test-token", timeout=5)
        pypi_fetch.assert_called_once_with(
            "https://pypi.org/pypi/example/json", timeout=5
        )

    def test_missing_repo_keeps_curated_project(self) -> None:
        project = {
            "name": "Gone",
            "category": "tools",
            "description": "Curated description",
            "github_id": "owner/gone",
        }
        with patch("collect_direct_metadata.fetch_github_json", return_value=None):
            output, warnings = collect({"projects": [project]}, token="test-token", timeout=5)
        self.assertEqual(len(output["projects"]), 1)
        self.assertEqual(output["projects"][0]["metadata_github_status"], "not_found")
        self.assertEqual(output["projects"][0]["homepage"], "https://github.com/owner/gone")
        self.assertEqual(len(warnings), 1)

    def test_provider_failure_stops_collection(self) -> None:
        project = {
            "name": "Example",
            "category": "tools",
            "description": "Curated description",
            "github_id": "owner/repo",
        }
        with patch("collect_direct_metadata.fetch_github_json", side_effect=RuntimeError("HTTP 403")):
            with self.assertRaisesRegex(RuntimeError, "403"):
                collect({"projects": [project]}, token="test-token", timeout=5)

    def test_duplicate_names_are_rejected(self) -> None:
        project = {"name": "Same", "description": "Description", "homepage": "https://example.com"}
        with self.assertRaisesRegex(ValueError, "duplicate"):
            collect({"projects": [project, dict(project)]}, token="test-token", timeout=5)

    def test_public_request_has_no_authorization_header(self) -> None:
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self):
                return b'{"info": {}}'

        with patch("collect_direct_metadata.urlopen", return_value=Response()) as open_url:
            fetch_public_json("https://pypi.org/pypi/example/json", timeout=5)
        request = open_url.call_args.args[0]
        self.assertNotIn("Authorization", request.headers)

    def test_github_redirect_cannot_leave_github_api(self) -> None:
        handler = GitHubOnlyRedirect()
        with self.assertRaisesRegex(RuntimeError, "redirected outside"):
            handler.redirect_request(
                None, None, 302, "Found", {}, "https://pypi.org/pypi/example/json"
            )


if __name__ == "__main__":
    unittest.main()
