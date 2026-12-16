import ipaddress
import re
import socket
import pycurl
import certifi

from urllib.parse import urlsplit, urljoin


MAX_PDF_SIZE = 100 * 1024**2
MAX_REDIRECTS = 5


def canonical_url(url: str):
    if not isinstance(url, str) or not url:
        raise ValueError("Invalid URL")

    if len(url) > 16384:
        raise ValueError("URL too long")

    if any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise ValueError("Forbidden URL character")

    if "\\" in url:
        raise ValueError("Backslash forbidden")

    parsed = urlsplit(url)

    if parsed.scheme != "https":
        raise ValueError("Only HTTPS is allowed")

    if not parsed.hostname:
        raise ValueError("Missing hostname")

    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Credentials forbidden")

    if parsed.port not in (None, 443):
        raise ValueError("Invalid port")

    host = parsed.hostname.encode("idna").decode("ascii").lower()

    if len(host) > 253:
        raise ValueError("Hostname too long")

    labels = host.split(".")

    if len(labels) < 2:
        raise ValueError("Fully qualified hostname required")

    if not all(
        re.fullmatch(
            r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",
            label
        )
        for label in labels
    ):
        raise ValueError("Invalid hostname")

    if not re.fullmatch(r"[a-z][a-z0-9-]*", labels[-1]):
        raise ValueError("IP literals forbidden")

    authority = parsed.netloc.lower()

    if authority not in (host, host + ":443"):
        raise ValueError("Ambiguous URL authority")

    return parsed._replace(
        netloc=host,
        fragment=""
    ).geturl()


def resolve_public_url(url: str):
    url = canonical_url(url)
    parsed = urlsplit(url)

    if parsed.scheme != "https":
        raise ValueError("Only HTTPS is allowed")

    if not parsed.hostname:
        raise ValueError("Missing hostname")

    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Credentials forbidden")

    if parsed.port not in (None, 443):
        raise ValueError("Invalid port")

    host = parsed.hostname.encode("idna").decode("ascii")

    addresses = socket.getaddrinfo(
        host,
        443,
        type=socket.SOCK_STREAM
    )

    ips = []

    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])

        if not ip.is_global or ip.is_multicast:
            raise ValueError("Non-public IP forbidden")

        ips.append(str(ip))

    if not ips:
        raise ValueError("No valid IP found")

    return host, list(dict.fromkeys(ips))


def validate_public_url(url: str) -> str:
    resolve_public_url(url)
    return url


def secure_download(
    url: str,
    max_size: int = MAX_PDF_SIZE
) -> tuple[bytes, str]:

    for _ in range(MAX_REDIRECTS + 1):

        url = canonical_url(url)
        host, ips = resolve_public_url(url)

        content = bytearray()
        headers = {}
        too_large = False

        def write_chunk(chunk):
            nonlocal too_large

            if len(content) + len(chunk) > max_size:
                too_large = True
                return 0

            content.extend(chunk)
            return len(chunk)

        def read_header(line):
            decoded = line.decode("iso-8859-1").strip()

            if decoded.startswith("HTTP/"):
                headers.clear()

            elif ":" in decoded:
                name, value = decoded.split(":", 1)
                headers[name.lower()] = value.strip()

            return len(line)

        curl = pycurl.Curl()

        try:
            curl.setopt(pycurl.URL, url)
            curl.setopt(pycurl.PROXY, "")
            curl.setopt(pycurl.PROTOCOLS, pycurl.PROTO_HTTPS)
            curl.setopt(pycurl.FOLLOWLOCATION, False)

            # Pin DNS resolution to validated public IPs.
            pinned = ",".join(
                f"[{ip}]" if ":" in ip else ip
                for ip in ips
            )

            curl.setopt(
                pycurl.RESOLVE,
                [f"{host}:443:{pinned}"]
            )

            # Preserve TLS certificate verification.
            curl.setopt(pycurl.SSL_VERIFYPEER, 1)
            curl.setopt(pycurl.SSL_VERIFYHOST, 2)
            curl.setopt(pycurl.CAINFO, certifi.where())

            curl.setopt(pycurl.CONNECTTIMEOUT, 15)
            curl.setopt(pycurl.TIMEOUT, 120)
            curl.setopt(pycurl.MAXFILESIZE_LARGE, max_size)

            curl.setopt(pycurl.WRITEFUNCTION, write_chunk)
            curl.setopt(pycurl.HEADERFUNCTION, read_header)

            curl.setopt(
                pycurl.USERAGENT,
                "Zotero-MCP/4.0"
            )

            curl.perform()

            status = curl.getinfo(pycurl.RESPONSE_CODE)
            peer = curl.getinfo(pycurl.PRIMARY_IP)

            if ipaddress.ip_address(peer) not in {
                ipaddress.ip_address(ip) for ip in ips
            }:
                raise RuntimeError("Unexpected peer IP")

        except pycurl.error as e:
            if too_large or e.args[0] == 63:
                raise ValueError("Download size limit exceeded") from None

            raise RuntimeError(
                f"Download failed (curl error {e.args[0]})"
            ) from None

        finally:
            curl.close()

        if status in (301, 302, 303, 307, 308):
            location = headers.get("location")

            if not location:
                raise RuntimeError("Invalid redirect")

            url = urljoin(url, location)
            continue

        if status != 200:
            raise RuntimeError(f"HTTP {status}")

        if not content.startswith(b"%PDF-"):
            raise ValueError("Response is not a PDF")

        return bytes(content), url

    raise RuntimeError("Too many redirects")
