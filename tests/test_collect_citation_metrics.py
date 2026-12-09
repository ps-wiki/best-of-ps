from __future__ import annotations

import io
import sys
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from collect_citation_metrics import fetch_openalex


class OpenAlexRetryTests(unittest.TestCase):
    def test_retries_rate_limit_using_retry_after(self):
        headers = Message()
        headers["Retry-After"] = "2"
        rate_limited = HTTPError(
            "https://api.openalex.org/works/example",
            429,
            "Too Many Requests",
            headers,
            io.BytesIO(b""),
        )

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self):
                return b'{"id":"https://openalex.org/W1","title":"Example"}'

        with patch(
            "collect_citation_metrics.urlopen",
            side_effect=[rate_limited, Response()],
        ) as open_url, patch("collect_citation_metrics.time.sleep") as sleep:
            result = fetch_openalex("10.1000/example", timeout=5)

        self.assertEqual(result["title"], "Example")
        self.assertEqual(open_url.call_count, 2)
        sleep.assert_called_once_with(2.0)


if __name__ == "__main__":
    unittest.main()
