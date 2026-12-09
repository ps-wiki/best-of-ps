#!/usr/bin/env python3
"""Validate the generated files in a best-of weekly update."""

from __future__ import annotations

import argparse
import csv
import math
import re
import subprocess
import sys
from pathlib import Path

import yaml


HISTORY_RE = re.compile(r"^history/(\d{4}-\d{2}-\d{2})_(changes|projects)\.(md|csv)$")
ALLOWED_STATIC_FILES = {"README.md", "latest-changes.md"}
CONFLICT_RE = re.compile(r"^(<<<<<<<|=======|>>>>>>>)")
UPSTREAM_EOF_BLANK_LINE_RE = re.compile(
    r"^(?:history/\d{4}-\d{2}-\d{2}_changes\.md|latest-changes\.md):\d+: "
    r"new blank line at EOF\.$"
)
PROJECT_SUMMARY_RE = re.compile(
    r"This curated list contains (?P<projects>\d+) open-source projects "
    r"with a total of .* grouped into (?P<categories>\d+) categories\."
)
CONTENTS_RE = re.compile(
    r"^- \[[^\]]+\]\([^\n]+\) _(?P<count>\d+) projects_$",
    re.MULTILINE,
)
REQUIRED_HISTORY_COLUMNS = {"name", "category", "resource", "projectrank"}


def git_output(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def diff_reference(base_ref: str, *, working_tree: bool) -> str:
    return base_ref if working_tree else f"{base_ref}...HEAD"


def changed_files(base_ref: str, *, working_tree: bool) -> list[str]:
    files = [
        path
        for path in git_output(
            "diff", "--name-only", diff_reference(base_ref, working_tree=working_tree)
        ).splitlines()
        if path
    ]
    if working_tree:
        files.extend(
            path
            for path in git_output(
                "ls-files", "--others", "--exclude-standard"
            ).splitlines()
            if path
        )
    return sorted(set(files))


def validate_changed_files(files: list[str]) -> list[str]:
    errors: list[str] = []
    history_files: dict[str, set[str]] = {}

    for path in files:
        if path in ALLOWED_STATIC_FILES:
            continue
        match = HISTORY_RE.fullmatch(path)
        if not match:
            errors.append(f"unexpected changed file: {path}")
            continue
        date, kind, extension = match.groups()
        history_files.setdefault(date, set()).add(f"{kind}.{extension}")

    if "README.md" not in files:
        errors.append("generated update must modify README.md")
    if "latest-changes.md" not in files:
        errors.append("generated update must modify latest-changes.md")

    if len(history_files) != 1:
        errors.append(
            "generated update must contain exactly one history date, "
            f"found {sorted(history_files) or 'none'}"
        )
    else:
        date, generated = next(iter(history_files.items()))
        expected = {"changes.md", "projects.csv"}
        if generated != expected:
            errors.append(
                f"history/{date} must contain exactly changes.md and projects.csv, "
                f"found {sorted(generated)}"
            )

    return errors


def validate_text_files(files: list[str]) -> list[str]:
    errors: list[str] = []
    for path_string in files:
        path = Path(path_string)
        if not path.is_file():
            errors.append(f"changed file is missing at HEAD: {path_string}")
            continue
        text = path.read_text(encoding="utf-8")
        conflict_lines = [
            f"{index}: {line}"
            for index, line in enumerate(text.splitlines(), start=1)
            if CONFLICT_RE.match(line)
        ]
        if conflict_lines:
            errors.append(f"{path_string} contains merge-conflict markers: {conflict_lines[0]}")

    readme = Path("README.md").read_text(encoding="utf-8")
    if "Popular Open Source Libraries for Power System Analysis" not in readme:
        errors.append("README.md is missing the generated project title")
    if "## Contents" not in readme or "## Explanation" not in readme:
        errors.append("README.md is missing generated Contents or Explanation sections")

    latest_changes = Path("latest-changes.md").read_text(encoding="utf-8")
    if not re.search(r"^##\s+", latest_changes, re.MULTILINE):
        errors.append("latest-changes.md has no Markdown section headings")

    return errors


def validate_history_csv(files: list[str]) -> list[str]:
    errors: list[str] = []
    history_csvs = [path for path in files if HISTORY_RE.fullmatch(path) and path.endswith("_projects.csv")]
    if len(history_csvs) != 1:
        return errors

    path = Path(history_csvs[0])
    with path.open(newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        columns = set(reader.fieldnames or [])
        missing_columns = sorted(REQUIRED_HISTORY_COLUMNS - columns)
        if missing_columns:
            return [
                f"{path} is missing required columns: {', '.join(missing_columns)}"
            ]

        rows = list(reader)

    if not rows:
        errors.append(f"{path} contains no project rows")
        return errors

    seen_names: set[str] = set()
    for index, row in enumerate(rows, start=2):
        name = (row.get("name") or "").strip()
        if not name:
            errors.append(f"{path}:{index} has no project name")
        elif name in seen_names:
            errors.append(f"{path}:{index} duplicates project {name}")
        seen_names.add(name)

        if not (row.get("category") or "").strip():
            errors.append(f"{path}:{index} has no category")

        resource = (row.get("resource") or "").strip().lower() in {"1", "true", "yes"}
        if not resource:
            projectrank = (row.get("projectrank") or "").strip()
            try:
                if not math.isfinite(float(projectrank)):
                    raise ValueError
            except ValueError:
                errors.append(f"{path}:{index} has an invalid projectrank: {projectrank!r}")

    return errors


def validate_generated_consistency(files: list[str]) -> list[str]:
    errors: list[str] = []
    history_csvs = [path for path in files if HISTORY_RE.fullmatch(path) and path.endswith("_projects.csv")]
    history_changes = [path for path in files if HISTORY_RE.fullmatch(path) and path.endswith("_changes.md")]
    if len(history_csvs) != 1 or len(history_changes) != 1:
        return errors

    csv_path = Path(history_csvs[0])
    with csv_path.open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))

    readme = Path("README.md").read_text(encoding="utf-8")
    summary = PROJECT_SUMMARY_RE.search(readme)
    if not summary:
        errors.append("README.md is missing the generated project summary")
    else:
        project_count = int(summary.group("projects"))
        category_count = int(summary.group("categories"))
        actual_categories = {row.get("category", "").strip() for row in rows}
        if project_count != len(rows):
            errors.append(
                f"README.md reports {project_count} projects, history CSV contains {len(rows)}"
            )
        if category_count != len(actual_categories):
            errors.append(
                f"README.md reports {category_count} categories, history CSV contains {len(actual_categories)}"
            )

    contents_counts = [
        int(match.group("count"))
        for match in CONTENTS_RE.finditer(readme)
    ]
    if not contents_counts:
        errors.append("README.md has no generated category counts")
    elif sum(contents_counts) != len(rows):
        errors.append(
            f"README.md category counts sum to {sum(contents_counts)}, history CSV contains {len(rows)}"
        )

    latest_changes = Path("latest-changes.md").read_bytes()
    history_changes_bytes = Path(history_changes[0]).read_bytes()
    if latest_changes != history_changes_bytes:
        errors.append("latest-changes.md differs from the matching history changes file")

    return errors


def validate_curated_coverage(files: list[str], projects_path: Path) -> list[str]:
    history_csvs = [
        path for path in files
        if HISTORY_RE.fullmatch(path) and path.endswith("_projects.csv")
    ]
    if len(history_csvs) != 1:
        return []
    document = yaml.safe_load(projects_path.read_text(encoding="utf-8"))
    projects = document.get("projects") if isinstance(document, dict) else None
    if not isinstance(projects, list):
        raise ValueError(f"{projects_path} has no projects list")
    expected = {
        str(project["name"]): str(project["category"])
        for project in projects
        if isinstance(project, dict)
    }
    with Path(history_csvs[0]).open(newline="", encoding="utf-8") as file:
        actual = {
            row.get("name", ""): row.get("category", "")
            for row in csv.DictReader(file)
        }
    errors = []
    missing = sorted(expected.keys() - actual.keys())
    extra = sorted(actual.keys() - expected.keys())
    if missing:
        errors.append("history CSV is missing curated projects: " + ", ".join(missing))
    if extra:
        errors.append("history CSV has uncurated projects: " + ", ".join(extra))
    for name in sorted(expected.keys() & actual.keys()):
        if expected[name] != actual[name]:
            errors.append(
                f"{name}: generated category {actual[name]!r} differs from curated "
                f"category {expected[name]!r}"
            )
    return errors


def unexpected_diff_check_lines(
    output: str, *, allow_upstream_eof_blank_line: bool
) -> list[str]:
    lines = [line for line in output.splitlines() if line]
    if allow_upstream_eof_blank_line:
        lines = [
            line
            for line in lines
            if not UPSTREAM_EOF_BLANK_LINE_RE.fullmatch(line)
        ]
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-ref", default="origin/main")
    parser.add_argument("--projects", type=Path, default=Path("projects.yaml"))
    parser.add_argument(
        "--working-tree",
        action="store_true",
        help="Validate uncommitted files in the working tree against the base ref.",
    )
    parser.add_argument(
        "--allow-upstream-eof-blank-line",
        action="store_true",
        help="Allow the known upstream blank line at EOF in generated Markdown files.",
    )
    args = parser.parse_args()

    try:
        files = changed_files(args.base_ref, working_tree=args.working_tree)
        errors = [] if files else ["generated update has no changed files"]
        errors.extend(validate_changed_files(files))
        errors.extend(validate_text_files(files))
        errors.extend(validate_history_csv(files))
        errors.extend(validate_generated_consistency(files))
        errors.extend(validate_curated_coverage(files, args.projects))

        diff_check = subprocess.run(
            [
                "git",
                "diff",
                "--check",
                diff_reference(args.base_ref, working_tree=args.working_tree),
            ],
            capture_output=True,
            text=True,
        )
        diff_check_lines = unexpected_diff_check_lines(
            diff_check.stdout + diff_check.stderr,
            allow_upstream_eof_blank_line=args.allow_upstream_eof_blank_line,
        )
        if diff_check_lines:
            errors.append("git diff --check failed:\n" + "\n".join(diff_check_lines))
    except (OSError, ValueError, yaml.YAMLError, subprocess.CalledProcessError, UnicodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if errors:
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
        return 1

    print(f"Validated generated weekly update ({len(files)} changed files).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
