#!/usr/bin/env python3
"""Fail early when the Libraries.io API cannot supply generator metadata."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


def check(key: str) -> None:
    if not key:
        raise ValueError("LIBRARIES_KEY is empty; configure the repository secret")

    query = urllib.parse.urlencode({"api_key": key})
    request = urllib.request.Request(
        f"https://libraries.io/api/pypi/PyYAML?{query}",
        headers={"Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            if response.status != 200 or not isinstance(json.load(response), dict):
                raise ValueError("Libraries.io returned an unexpected response")
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 429):
            raise ValueError(
                f"Libraries.io returned HTTP {exc.code}; check the LIBRARIES_KEY "
                "secret and account quota before running the update"
            ) from None
        raise ValueError(f"Libraries.io returned HTTP {exc.code}") from None
    except urllib.error.URLError:
        raise ValueError("Libraries.io could not be reached") from None


def main() -> int:
    try:
        check(os.environ.get("LIBRARIES_KEY", ""))
    except (ValueError, TimeoutError) as exc:
        print(f"Metadata preflight failed: {exc}", file=sys.stderr)
        return 1
    print("Libraries.io metadata API is available.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
