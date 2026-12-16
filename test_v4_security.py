import fcntl
import unittest
import socket
import httpx

from pathlib import Path
from unittest.mock import patch

import pdf_manager as pm
import pdf_security as ps


class TestSecurity(unittest.TestCase):

    def test_valid_url(self):
        self.assertEqual(
            ps.canonical_url("https://arxiv.org/pdf/2506.05127"),
            "https://arxiv.org/pdf/2506.05127"
        )

    def test_forbidden_urls(self):
        urls = [
            "http://arxiv.org",
            "file:///etc/passwd",
            "https://localhost",
            "https://127.0.0.1",
            "https://192.168.1.1",
            "https://169.254.169.254",
            "https://2130706433",
            "https://0x7f000001",
            "https://[::1]",
            "https://arxiv.org:8080",
            "https://user@arxiv.org",
            "https://arxiv.org\\@localhost",
            "https://%61rxiv.org",
            "https://arxiv.org\n",
            "https://arxiv.org\t"
        ]

        for url in urls:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    ps.canonical_url(url)

    def test_private_dns(self):
        for ip in [
            "127.0.0.1",
            "10.0.0.1",
            "192.168.1.1",
            "169.254.169.254",
            "::1",
            "::ffff:127.0.0.1"
        ]:
            with self.subTest(ip=ip):
                address = [
                    (
                        socket.AF_INET,
                        socket.SOCK_STREAM,
                        6,
                        "",
                        (ip, 443)
                    )
                ]

                with patch(
                    "pdf_security.socket.getaddrinfo",
                    return_value=address
                ):
                    with self.assertRaises(ValueError):
                        ps.resolve_public_url(
                            "https://example.org"
                        )

    def test_public_dns(self):
        address = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("8.8.8.8", 443)
            )
        ]

        with patch(
            "pdf_security.socket.getaddrinfo",
            return_value=address
        ):
            host, ips = ps.resolve_public_url(
                "https://example.org"
            )

        self.assertEqual(host, "example.org")
        self.assertEqual(ips, ["8.8.8.8"])

    def test_invalid_pdf(self):
        with self.assertRaises(ValueError):
            pm.validate_pdf(b"<html>Error</html>")

    def test_quota_error(self):
        response = httpx.Response(413)

        with self.assertRaisesRegex(
            RuntimeError, "quota"
        ):
            pm.check_upload_response(response)

    def test_invalid_key(self):
        for key in ["../secret", "", "123", "abcdefgh"]:
            with self.assertRaises(ValueError):
                pm.validate_key(key)

    def test_concurrent_attachment(self):
        key = "TEST1234"

        directory = Path(pm.__file__).parent / ".locks"
        directory.mkdir(mode=0o700, exist_ok=True)

        path = directory / (key + ".lock")

        with path.open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)

            with self.assertRaisesRegex(
                RuntimeError, "already in progress"
            ):
                pm.attach_pdf(key)

        with patch(
            "pdf_manager._attach_pdf_unlocked",
            return_value={"status": "mock"}
        ):
            self.assertEqual(
                pm.attach_pdf(key)["status"],
                "mock"
            )

    def test_checksum(self):
        with self.assertRaises(ValueError):
            pm.verify_checksum(
                b"invalid",
                {"md5": "0" * 32}
            )

    def test_invalid_page_ranges(self):
        for start, end in [(0, 3), (4, 2), (1, 21)]:
            with self.assertRaises(ValueError):
                pm.read_pdf("TEST1234", start, end)


if __name__ == "__main__":
    unittest.main(verbosity=2)
