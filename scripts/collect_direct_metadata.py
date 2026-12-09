#!/usr/bin/env python3
"""Enrich curated projects from GitHub and PyPI without Libraries.io."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

import yaml


USER_AGENT = "ps-wiki/best-of-ps metadata collector"
GITHUB_API = "https://api.github.com/repos"
PYPI_API = "https://pypi.org/pypi"


def fetch_public_json(url: str, *, timeout: float) -> dict[str, Any] | None:
    """Fetch package metadata without any credential header."""
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers=headers), timeout=timeout) as response:
                payload = json.load(response)
            if not isinstance(payload, dict):
                raise ValueError(f"{url} returned a non-object JSON response")
            return payload
        except HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(2**attempt)
                continue
            raise RuntimeError(f"{url} returned HTTP {exc.code}") from exc
        except (URLError, TimeoutError) as exc:
            if attempt < 2:
                time.sleep(2**attempt)
                continue
            raise RuntimeError(f"{url} is unavailable: {exc}") from exc
    raise AssertionError("unreachable")


class GitHubOnlyRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if parsed.scheme != "https" or parsed.hostname != "api.github.com":
            raise RuntimeError("GitHub API redirected outside api.github.com")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def fetch_github_json(
    github_id: str, *, token: str, timeout: float
) -> dict[str, Any] | None:
    """Send the GitHub credential only to api.github.com."""
    url = f"{GITHUB_API}/{quote(github_id, safe='/')}"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    opener = build_opener(GitHubOnlyRedirect())
    for attempt in range(3):
        try:
            with opener.open(Request(url, headers=headers), timeout=timeout) as response:
                payload = json.load(response)
            if not isinstance(payload, dict):
                raise ValueError(f"{github_id}: GitHub returned a non-object JSON response")
            return payload
        except HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(2**attempt)
                continue
            raise RuntimeError(f"{github_id}: GitHub returned HTTP {exc.code}") from exc
        except (URLError, TimeoutError) as exc:
            if attempt < 2:
                time.sleep(2**attempt)
                continue
            raise RuntimeError(f"{github_id}: GitHub unavailable: {exc}") from exc
    raise AssertionError("unreachable")


def timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc).replace(tzinfo=None)


def enrich_github(project: dict[str, Any], data: dict[str, Any]) -> None:
    github_id = str(project["github_id"]).strip("/")
    project["github_id"] = github_id
    project["github_url"] = data.get("html_url") or f"https://github.com/{github_id}"
    project["homepage"] = project.get("homepage") or data.get("homepage") or project["github_url"]
    project["description"] = project.get("description") or data.get("description")
    license_info = data.get("license") or {}
    license_id = license_info.get("spdx_id") if isinstance(license_info, dict) else None
    if not project.get("license") and license_id not in (None, "NOASSERTION"):
        project["license"] = license_id
    mapping = {
        "stargazers_count": "star_count",
        "forks_count": "fork_count",
        "subscribers_count": "watchers_count",
        "open_issues_count": "open_issue_count",
    }
    for source, target in mapping.items():
        value = data.get(source)
        if isinstance(value, int) and value >= 0:
            project[target] = value
    for source, target in (("created_at", "created_at"), ("pushed_at", "updated_at")):
        value = timestamp(data.get(source))
        if value:
            project[target] = value
    project["metadata_github_status"] = "ok"


def enrich_pypi(project: dict[str, Any], data: dict[str, Any]) -> None:
    package = str(project["pypi_id"])
    project["pypi_url"] = f"https://pypi.org/project/{quote(package)}/"
    info = data.get("info") or {}
    releases = data.get("releases") or {}
    if not isinstance(info, dict) or not isinstance(releases, dict):
        raise ValueError(f"{package}: malformed PyPI metadata")
    project["homepage"] = project.get("homepage") or info.get("home_page") or project["pypi_url"]
    project["description"] = project.get("description") or info.get("summary")
    project["release_count"] = sum(bool(files) for files in releases.values())
    version = info.get("version")
    if version:
        files = releases.get(version) or []
        dates = [
            timestamp(file.get("upload_time_iso_8601") or file.get("upload_time"))
            for file in files
            if isinstance(file, dict)
        ]
        dates = [date for date in dates if date]
        if dates:
            project["pypi_latest_release_published_at"] = max(dates)
            prior = project.get("updated_at")
            if prior is None or prior < max(dates):
                project["updated_at"] = max(dates)
    project["metadata_pypi_status"] = "ok"


def collect(
    document: dict[str, Any], *, token: str, timeout: float
) -> tuple[dict[str, Any], list[str]]:
    if not token:
        raise ValueError("GITHUB_TOKEN is required for direct metadata collection")
    projects = document.get("projects")
    if not isinstance(projects, list):
        raise ValueError("projects.yaml must contain a projects list")
    warnings: list[str] = []
    names: set[str] = set()
    for project in projects:
        if not isinstance(project, dict):
            raise ValueError("projects.yaml contains a non-object project")
        name = project.get("name")
        if not isinstance(name, str) or not name or name in names:
            raise ValueError(f"missing or duplicate project name: {name!r}")
        names.add(name)
        github_id = project.get("github_id")
        if github_id:
            github_id = str(github_id).strip("/")
            if github_id.count("/") != 1:
                raise ValueError(f"{name}: invalid github_id {github_id!r}")
            data = fetch_github_json(github_id, token=token, timeout=timeout)
            if data is None:
                project["metadata_github_status"] = "not_found"
                project["github_url"] = f"https://github.com/{github_id}"
                project["homepage"] = project.get("homepage") or project["github_url"]
                warnings.append(f"{name}: GitHub repository not found: {github_id}")
            else:
                enrich_github(project, data)
        pypi_id = project.get("pypi_id")
        if pypi_id:
            url = f"{PYPI_API}/{quote(str(pypi_id), safe='')}/json"
            data = fetch_public_json(url, timeout=timeout)
            if data is None:
                project["metadata_pypi_status"] = "not_found"
                warnings.append(f"{name}: PyPI package not found: {pypi_id}")
            else:
                enrich_pypi(project, data)
        if not project.get("homepage") and project.get("gitlab_id"):
            project["homepage"] = "https://gitlab.com/" + str(project["gitlab_id"]).strip("/")
        if not project.get("homepage") or not project.get("description"):
            raise ValueError(f"{name}: missing homepage or description after enrichment")
    return document, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projects", type=Path, default=Path("projects.yaml"))
    parser.add_argument(
        "--output", type=Path, default=Path("metadata/generated/projects_enriched.yaml")
    )
    parser.add_argument("--timeout", type=float, default=20.0)
    args = parser.parse_args()
    try:
        document = yaml.safe_load(args.projects.read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            raise ValueError("projects.yaml must contain a YAML mapping")
        enriched, warnings = collect(
            document,
            token=os.environ.get("GITHUB_TOKEN", ""),
            timeout=args.timeout,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            yaml.safe_dump(enriched, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
    except (OSError, ValueError, RuntimeError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)
    print(f"Collected direct metadata for {len(enriched['projects'])} projects.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
