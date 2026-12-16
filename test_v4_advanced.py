import unittest
import socket
import httpx
import pymupdf

from unittest.mock import patch, MagicMock

import pdf_manager as pm
import pdf_security as ps


class TestAdvanced(unittest.TestCase):

    def test_mixed_dns_addresses(self):
        addresses = [
            (socket.AF_INET, socket.SOCK_STREAM,
             6, "", ("8.8.8.8", 443)),
            (socket.AF_INET, socket.SOCK_STREAM,
             6, "", ("127.0.0.1", 443))
        ]

        with patch(
            "pdf_security.socket.getaddrinfo",
            return_value=addresses
        ):
            with self.assertRaises(ValueError):
                ps.resolve_public_url(
                    "https://example.org"
                )

    def test_malicious_redirect(self):
        curl = MagicMock()
        options = {}

        def setopt(option, value):
            options[option] = value

        def perform():
            header = options[ps.pycurl.HEADERFUNCTION]
            header(b"HTTP/1.1 302 Found\r\n")
            header(b"Location: https://127.0.0.1/\r\n")

        curl.setopt.side_effect = setopt
        curl.perform.side_effect = perform

        curl.getinfo.side_effect = lambda option: (
            302 if option == ps.pycurl.RESPONSE_CODE
            else "8.8.8.8"
        )

        with patch(
            "pdf_security.pycurl.Curl",
            return_value=curl
        ) as factory, patch(
            "pdf_security.socket.getaddrinfo",
            return_value=[
                (socket.AF_INET, socket.SOCK_STREAM,
                 6, "", ("8.8.8.8", 443))
            ]
        ):
            with self.assertRaises(ValueError):
                ps.secure_download(
                    "https://example.org/article.pdf"
                )

            self.assertEqual(factory.call_count, 1)

    def test_dns_pinning(self):
        curl = MagicMock()
        options = {}

        def setopt(option, value):
            options[option] = value

        curl.setopt.side_effect = setopt

        curl.getinfo.side_effect = lambda option: (
            200 if option == ps.pycurl.RESPONSE_CODE
            else "127.0.0.1"
        )

        with patch(
            "pdf_security.pycurl.Curl",
            return_value=curl
        ), patch(
            "pdf_security.socket.getaddrinfo",
            return_value=[
                (socket.AF_INET, socket.SOCK_STREAM,
                 6, "", ("8.8.8.8", 443))
            ]
        ):
            with self.assertRaisesRegex(
                RuntimeError, "Unexpected peer IP"
            ):
                ps.secure_download(
                    "https://example.org/article.pdf"
                )

        self.assertEqual(
            options[ps.pycurl.RESOLVE],
            ["example.org:443:8.8.8.8"]
        )

        self.assertFalse(
            options[ps.pycurl.FOLLOWLOCATION]
        )

        self.assertEqual(
            options[ps.pycurl.PROXY], ""
        )

    def test_candidate_fallback(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text(
                (50, 50),
                "Example Research Article"
            )
            content = doc.tobytes()

        item = {
            "data": {
                "title": "Example Research Article",
                "DOI": "",
                "itemType": "journalArticle"
            }
        }

        candidates = [
            {
                "url": "https://example.org/first.pdf",
                "source": "unpaywall"
            },
            {
                "url": "https://example.org/second.pdf",
                "source": "arxiv"
            }
        ]

        with patch(
            "pdf_manager.get_item",
            return_value=item
        ), patch(
            "pdf_manager.find_pdf",
            return_value={"candidates": candidates}
        ), patch(
            "pdf_manager.secure_download",
            side_effect=[
                RuntimeError("HTTP 403"),
                (content, candidates[1]["url"])
            ]
        ):
            result = pm.download_pdf("TEST1234")

        self.assertEqual(
            result["metadata"]["source"], "arxiv"
        )

        self.assertEqual(
            result["metadata"]["identity"],
            "title_match"
        )

        self.assertEqual(
            len(result["previous_errors"]), 1
        )

    def test_storage_quota(self):
        with self.assertRaisesRegex(
            RuntimeError, "quota"
        ):
            pm.check_upload_response(
                httpx.Response(413)
            )

    def test_missing_storage_file(self):
        with patch(
            "pdf_manager.read_local_file",
            side_effect=FileNotFoundError()
        ), patch(
            "pdf_manager.read_remote_file",
            return_value=b"mock PDF"
        ):
            result = pm.load_pdf("TEST1234")

        self.assertEqual(result["source"], "remote")
        self.assertTrue(result["warnings"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
