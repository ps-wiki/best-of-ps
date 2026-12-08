import io
import urllib.error
import unittest
from unittest.mock import patch

from scripts.check_libraries_api import check


class LibrariesApiCheckTests(unittest.TestCase):
    def test_rejects_missing_key_without_network_call(self):
        with patch("scripts.check_libraries_api.urllib.request.urlopen") as urlopen:
            with self.assertRaisesRegex(ValueError, "LIBRARIES_KEY is empty"):
                check("")
            urlopen.assert_not_called()

    def test_reports_forbidden_without_exposing_key(self):
        with patch("scripts.check_libraries_api.urllib.request.urlopen") as urlopen:
            urlopen.side_effect = urllib.error.HTTPError(
                "https://libraries.io/api/pypi/PyYAML?api_key=secret-value",
                403,
                "Forbidden",
                None,
                None,
            )
            with self.assertRaises(ValueError) as raised:
                check("secret-value")
            self.assertIn("HTTP 403", str(raised.exception))
            self.assertNotIn("secret-value", str(raised.exception))

    def test_accepts_valid_json_response(self):
        response = io.BytesIO(b'{"name": "PyYAML"}')
        response.status = 200
        with patch("scripts.check_libraries_api.urllib.request.urlopen", return_value=response):
            check("secret-value")


if __name__ == "__main__":
    unittest.main()
