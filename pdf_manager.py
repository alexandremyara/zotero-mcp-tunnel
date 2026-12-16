import os
import re
import hashlib
import time
import httpx
import pymupdf

from pathlib import Path
from urllib.parse import quote, urlsplit, unquote
from dotenv import load_dotenv
from pdf_security import secure_download, MAX_PDF_SIZE

load_dotenv(Path(__file__).with_name(".env"))

LOCAL = "http://127.0.0.1:23119/api/users/0"
REMOTE = (
    "https://api.zotero.org/users/"
    + os.environ["ZOTERO_USER_ID"]
)

HEADERS = {
    "Zotero-API-Key": os.environ["ZOTERO_API_KEY"],
    "Zotero-API-Version": "3"
}

VERSION_PRIORITY = {
    "publishedVersion": 0,
    "acceptedVersion": 1,
    "submittedVersion": 2
}


def validate_key(key):
    if not re.fullmatch(r"[A-Z0-9]{8}", key):
        raise ValueError("Invalid Zotero key")
    return key


def get_item(item_key, remote=True):
    item_key = validate_key(item_key)

    response = httpx.get(
        f"{REMOTE if remote else LOCAL}/items/{item_key}",
        headers=HEADERS if remote else {},
        timeout=30,
        trust_env=False
    )

    response.raise_for_status()
    return response.json()


def search_unpaywall(doi):
    email = os.environ.get("UNPAYWALL_EMAIL")

    if not email or not doi:
        return []

    response = httpx.get(
        f"https://api.unpaywall.org/v2/{quote(doi, safe='/')}",
        params={"email": email},
        timeout=30,
        trust_env=False
    )

    if response.status_code == 404:
        return []

    response.raise_for_status()

    candidates = []

    for location in response.json().get("oa_locations", []):
        url = location.get("url_for_pdf")

        if url and url.startswith("https://"):
            candidates.append({
                "url": url,
                "source": "unpaywall",
                "version": location.get("version"),
                "license": location.get("license")
            })

    return candidates


def search_arxiv(data):
    fields = [
        data.get("url", ""),
        data.get("DOI", ""),
        data.get("extra", ""),
        data.get("archiveID", "")
    ]

    text = "\n".join(fields)

    match = re.search(
        r"(?:arxiv\.org/(?:abs|pdf)/|arxiv[.:]\s*)"
        r"(\d{4}\.\d{4,5}(?:v\d+)?)",
        text,
        re.IGNORECASE
    )

    if not match:
        return []

    return [{
        "url": f"https://arxiv.org/pdf/{match.group(1)}",
        "source": "arxiv",
        "version": "submittedVersion",
        "license": None
    }]


def find_pdf(item_key):
    data = get_item(item_key)["data"]

    if data["itemType"] in ("attachment", "note"):
        raise ValueError("Expected a bibliographic item")

    candidates = []
    warnings = []

    try:
        candidates.extend(
            search_unpaywall(data.get("DOI", ""))
        )
    except httpx.HTTPError as exc:
        warnings.append(
            f"Unpaywall unavailable: {type(exc).__name__}"
        )

    candidates.extend(search_arxiv(data))

    if not candidates:
        try:
            candidates.extend(
                search_europe_pmc(data.get("DOI", ""))
            )
        except httpx.HTTPError as exc:
            warnings.append(
                f"Europe PMC unavailable: {type(exc).__name__}"
            )

    url = data.get("url", "")

    if (
        url.startswith("https://")
        and urlsplit(url).path.lower().endswith(".pdf")
    ):
        candidates.append({
            "url": url,
            "source": "zotero_url",
            "version": None,
            "license": None
        })

    candidates.sort(
        key=lambda x: VERSION_PRIORITY.get(x["version"], 3)
    )

    unique = {}

    for candidate in candidates:
        unique.setdefault(candidate["url"], candidate)

    return {
        "item_key": item_key,
        "title": data.get("title"),
        "doi": data.get("DOI"),
        "candidates": list(unique.values()),
        "warnings": warnings
    }


def validate_pdf(content):
    if not content.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF signature")

    if len(content) > MAX_PDF_SIZE:
        raise ValueError("PDF size limit exceeded")

    with pymupdf.open(
        stream=content,
        filetype="pdf"
    ) as doc:

        if doc.needs_pass:
            raise ValueError("Encrypted PDF")

        if len(doc) == 0:
            raise ValueError("Empty PDF")

        return {
            "pages": len(doc),
            "size_bytes": len(content),
            "size_mib": round(len(content) / 1024**2, 2),
            "md5": hashlib.md5(content).hexdigest(),
            "first_page": doc[0].get_text()[:1000]
        }


def download_pdf(item_key, pdf_url=""):
    item_key = validate_key(item_key)
    item = get_item(item_key)["data"]

    if pdf_url:
        candidates = [{
            "url": pdf_url,
            "source": "manual",
            "version": None,
            "license": None
        }]
    else:
        candidates = find_pdf(item_key)["candidates"]

    errors = []
    attempted = set()

    def try_candidates(candidates):
        for candidate in candidates:
            url = candidate["url"]

            if url in attempted:
                continue

            if len(attempted) >= 8:
                break

            attempted.add(url)

            try:
                content, _ = secure_download(url)

                info = validate_pdf(content)
                identity = verify_identity(item, content)

                return {
                    "content": content,
                    "metadata": {
                        **candidate,
                        **info,
                        "identity": identity
                    },
                    "previous_errors": errors
                }

            except Exception as exc:
                errors.append({
                    "source": candidate["source"],
                    "error_type": type(exc).__name__
                })

        return None

    result = try_candidates(candidates)

    if result is not None:
        return result

    if not pdf_url:
        try:
            extra = search_europe_pmc(
                item.get("DOI", "")
            )
            result = try_candidates(extra)

            if result is not None:
                return result

        except httpx.HTTPError as exc:
            errors.append({
                "source": "europe_pmc",
                "error_type": type(exc).__name__
            })

    raise RuntimeError(
        f"No verified downloadable PDF found: {errors}"
    )


def normalize_text(text):
    import unicodedata

    text = unicodedata.normalize("NFKD", text)
    text = "".join(
        c for c in text
        if not unicodedata.combining(c)
    )

    return re.sub(r"[^a-z0-9]", "", text.lower())


def verify_identity(item, content):
    with pymupdf.open(
        stream=content,
        filetype="pdf"
    ) as doc:
        text = "\n".join(
            doc[i].get_text()
            for i in range(min(2, len(doc)))
        )

    title = normalize_text(item.get("title", ""))
    normalized = normalize_text(text)

    if title and title in normalized:
        return "title_match"

    doi = item.get("DOI", "").strip().lower()

    if doi and doi in text.lower():
        return "doi_match"

    raise ValueError(
        "PDF identity could not be verified"
    )


def get_attachments(item_key, remote=False):
    item_key = validate_key(item_key)
    get_item(item_key, remote=remote)

    base = REMOTE if remote else LOCAL
    headers = HEADERS if remote else {}

    result = []
    start = 0

    while True:
        response = httpx.get(
            f"{base}/items/{item_key}/children",
            headers=headers,
            params={"limit": 100, "start": start},
            timeout=30,
            trust_env=False
        )

        response.raise_for_status()
        page = response.json()

        result.extend(
            item for item in page
            if item["data"]["itemType"] == "attachment"
        )

        if len(page) < 100:
            break

        start += len(page)

    return result


def make_filename(item):
    creators = item.get("creators", [])

    author = "Unknown"

    if creators:
        author = creators[0].get(
            "lastName",
            creators[0].get("name", "Unknown")
        )

    if len(creators) > 1:
        author += " et al."

    year = re.search(
        r"\b\d{4}\b",
        item.get("date", "")
    )

    year = year.group(0) if year else "Unknown"

    title = item.get("title", "Article")

    filename = f"{author} - {year} - {title}"

    filename = re.sub(
        r'[<>:"/\\|?*\x00-\x1f]',
        "_",
        filename
    )

    filename = (
        filename.encode("utf-8")[:180]
        .decode("utf-8", errors="ignore")
    )

    return filename.rstrip(" .") + ".pdf"


def check_upload_response(response):
    if response.status_code == 413:
        raise RuntimeError(
            "Zotero Storage quota or upload size limit exceeded. "
            "Check available storage before retrying."
        )

    response.raise_for_status()


def _attach_pdf_unlocked(item_key, pdf_url=""):
    item_key = validate_key(item_key)
    item = get_item(item_key)["data"]

    if item["itemType"] in ("note", "attachment"):
        raise ValueError("Expected a bibliographic item")

    existing = [
        attachment
        for attachment in get_attachments(
            item_key, remote=True
        )
        if attachment["data"].get("contentType")
        == "application/pdf"
    ]

    complete = [
        attachment for attachment in existing
        if attachment["data"].get("md5")
    ]

    if complete:
        return {
            "status": "already_attached",
            "item_key": item_key,
            "attachment_keys": [
                attachment["key"]
                for attachment in complete
            ]
        }

    if existing:
        raise RuntimeError(
            "Existing incomplete or unverified PDF attachment. "
            "Inspect it before retrying."
        )

    downloaded = download_pdf(item_key, pdf_url)
    content = downloaded["content"]
    metadata = downloaded["metadata"]

    identity = verify_identity(item, content)

    filename = make_filename(item)
    md5 = metadata["md5"]

    version = metadata.get("version") or "unknownVersion"

    attachment_key = None

    with httpx.Client(
        headers=HEADERS,
        timeout=120,
        follow_redirects=False,
        trust_env=False
    ) as client:

        response = client.post(
            f"{REMOTE}/items",
            json=[{
                "itemType": "attachment",
                "parentItem": item_key,
                "linkMode": "imported_url",
                "title": f"Full Text PDF ({version})",
                "contentType": "application/pdf",
                "filename": filename,
                "url": metadata["url"]
            }]
        )

        check_upload_response(response)

        result = response.json()

        if result.get("failed"):
            raise RuntimeError(
                f"Attachment creation failed: {result['failed']}"
            )

        attachment_key = result["success"]["0"]

        file_url = (
            f"{REMOTE}/items/{attachment_key}/file"
        )

        try:
            response = client.post(
                file_url,
                headers={"If-None-Match": "*"},
                data={
                    "md5": md5,
                    "filename": filename,
                    "filesize": len(content),
                    "mtime": int(time.time() * 1000)
                }
            )

            check_upload_response(response)

            authorization = response.json()

            reused_storage = bool(
                authorization.get("exists")
            )

            if not reused_storage:
                upload_url = authorization["url"]

                parsed = urlsplit(upload_url)

                if (
                    parsed.scheme != "https"
                    or not parsed.hostname
                    or parsed.username is not None
                    or parsed.password is not None
                ):
                    raise RuntimeError(
                        "Invalid storage upload URL"
                    )

                payload = (
                    authorization["prefix"].encode("utf-8")
                    + content
                    + authorization["suffix"].encode("utf-8")
                )

                # Separate client: never send Zotero API
                # credentials to the storage provider.
                response = httpx.post(
                    upload_url,
                    content=payload,
                    headers={
                        "Content-Type":
                            authorization["contentType"]
                    },
                    timeout=180,
                    follow_redirects=False,
                    trust_env=False
                )

                check_upload_response(response)

                response = client.post(
                    file_url,
                    headers={"If-None-Match": "*"},
                    data={
                        "upload":
                            authorization["uploadKey"]
                    }
                )

                check_upload_response(response)

            saved = get_item(attachment_key)["data"]

            if saved.get("md5") != md5:
                raise RuntimeError(
                    "Uploaded PDF checksum mismatch"
                )

        except Exception as exc:
            raise RuntimeError(
                f"Upload not confirmed. "
                f"Inspect attachment {attachment_key}. "
                f"Cause: {type(exc).__name__}: {exc}"
            ) from None

    return {
        "status": "attached",
        "item_key": item_key,
        "attachment_key": attachment_key,
        "filename": filename,
        "source_url": metadata["url"],
        "version": version,
        "identity": identity,
        "pages": metadata["pages"],
        "size_mib": metadata["size_mib"],
        "md5": md5,
        "reused_storage": reused_storage
    }


def get_attachment_data(attachment_key, remote=True):
    data = get_item(
        attachment_key,
        remote=remote
    )["data"]

    if data["itemType"] != "attachment":
        raise ValueError("Expected an attachment")

    if data.get("contentType") != "application/pdf":
        raise ValueError("Expected a PDF attachment")

    if data.get("linkMode") not in (
        "imported_file",
        "imported_url"
    ):
        raise ValueError("Unsupported attachment link mode")

    return data


def get_storage_roots():
    configured = os.environ.get("ZOTERO_STORAGE_DIR")

    if configured:
        return [Path(configured).expanduser().resolve()]

    home = Path.home()

    return [
        (home / "Zotero/storage").resolve(),
        (
            home
            / "snap/zotero-snap/common/Zotero/storage"
        ).resolve()
    ]


def verify_checksum(content, metadata):
    expected = metadata.get("md5")

    if expected:
        actual = hashlib.md5(content).hexdigest()

        if actual.lower() != expected.lower():
            raise ValueError("PDF checksum mismatch")


def read_local_file(attachment_key):
    metadata = get_attachment_data(
        attachment_key,
        remote=False
    )

    response = httpx.get(
        f"{LOCAL}/items/{attachment_key}/file",
        follow_redirects=False,
        timeout=15,
        trust_env=False
    )

    if response.status_code != 302:
        raise RuntimeError("Local PDF unavailable")

    location = urlsplit(response.headers["Location"])

    if location.scheme != "file" or location.netloc:
        raise ValueError("Invalid local file location")

    path = Path(unquote(location.path)).resolve()

    filename = metadata.get("filename")

    if (
        not filename
        or Path(filename).name != filename
        or filename in (".", "..")
        or "\\" in filename
    ):
        raise ValueError("Invalid attachment filename")

    allowed_paths = [
        root / attachment_key / filename
        for root in get_storage_roots()
    ]

    if path not in allowed_paths:
        raise ValueError("Path outside Zotero storage")

    if not path.is_file():
        raise FileNotFoundError("Local PDF unavailable")

    with path.open("rb") as file:
        content = file.read(MAX_PDF_SIZE + 1)

    if len(content) > MAX_PDF_SIZE:
        raise ValueError("PDF size limit exceeded")

    verify_checksum(content, metadata)
    validate_pdf(content)

    return content


def read_remote_file(attachment_key):
    metadata = get_attachment_data(
        attachment_key,
        remote=True
    )

    with httpx.stream(
        "GET",
        f"{REMOTE}/items/{attachment_key}/file",
        headers=HEADERS,
        follow_redirects=False,
        timeout=60,
        trust_env=False
    ) as response:

        if response.status_code in (
            301, 302, 303, 307, 308
        ):
            location = response.headers["Location"]
            content = None

        else:
            response.raise_for_status()

            content = bytearray()

            for chunk in response.iter_bytes():
                if len(content) + len(chunk) > MAX_PDF_SIZE:
                    raise ValueError("PDF size limit exceeded")

                content.extend(chunk)

            content = bytes(content)

    if content is None:
        # No Zotero credentials are sent to the
        # external storage provider.
        content, _ = secure_download(location)

    verify_checksum(content, metadata)
    validate_pdf(content)

    return content


def load_pdf(attachment_key, prefer_local=True):
    attachment_key = validate_key(attachment_key)

    warnings = []

    if prefer_local:
        try:
            content = read_local_file(attachment_key)

            return {
                "content": content,
                "source": "local",
                "warnings": warnings
            }

        except (
            httpx.HTTPError,
            OSError,
            ValueError,
            RuntimeError
        ) as exc:
            warnings.append(
                f"Local read unavailable: {type(exc).__name__}"
            )

    content = read_remote_file(attachment_key)

    return {
        "content": content,
        "source": "remote",
        "warnings": warnings
    }


def get_pdf_info(attachment_key):
    result = load_pdf(attachment_key)
    content = result["content"]

    info = validate_pdf(content)
    info.pop("first_page", None)

    with pymupdf.open(
        stream=content,
        filetype="pdf"
    ) as doc:

        metadata = doc.metadata or {}

        return {
            "attachment_key": attachment_key,
            "source": result["source"],
            **info,
            "title": metadata.get("title"),
            "author": metadata.get("author"),
            "subject": metadata.get("subject"),
            "warnings": result["warnings"]
        }


def read_pdf(
    attachment_key,
    start_page=1,
    end_page=5,
    max_chars=30000
):
    if start_page < 1:
        raise ValueError("Pages start at 1")

    if end_page < start_page:
        raise ValueError("Invalid page range")

    if end_page - start_page + 1 > 20:
        raise ValueError("Maximum 20 pages per request")

    if not 1 <= max_chars <= 30000:
        raise ValueError("max_chars must be 1 to 30000")

    result = load_pdf(attachment_key)

    pages = []
    remaining = max_chars
    truncated = False

    with pymupdf.open(
        stream=result["content"],
        filetype="pdf"
    ) as doc:

        total_pages = len(doc)

        if start_page > total_pages:
            raise ValueError("Start page outside document")

        end_page = min(end_page, total_pages)

        for index in range(start_page - 1, end_page):

            if remaining <= 0:
                truncated = True
                break

            text = doc[index].get_text(sort=True)

            page_truncated = len(text) > remaining

            extracted = text[:remaining]

            pages.append({
                "page": index + 1,
                "text": extracted,
                "truncated": page_truncated
            })

            remaining -= len(extracted)

            if page_truncated:
                truncated = True
                break

    return {
        "attachment_key": attachment_key,
        "source": result["source"],
        "total_pages": total_pages,
        "pages": pages,
        "characters": max_chars - remaining,
        "truncated": truncated,
        "warnings": result["warnings"]
    }


def search_europe_pmc(doi):
    if not doi:
        return []

    response = httpx.get(
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        params={
            "query": f'DOI:"{doi}"',
            "format": "json",
            "resultType": "core",
            "pageSize": 10
        },
        timeout=httpx.Timeout(10.0, connect=5.0),
        trust_env=False
    )

    response.raise_for_status()

    candidates = []

    for article in response.json().get(
        "resultList", {}
    ).get("result", []):

        if article.get("doi", "").lower() != doi.lower():
            continue

        for location in article.get(
            "fullTextUrlList", {}
        ).get("fullTextUrl", []):

            url = location.get("url", "")

            if (
                location.get("documentStyle", "").lower() == "pdf"
                and location.get("availabilityCode") == "OA"
                and url.startswith("https://")
            ):
                candidates.append({
                    "url": url,
                    "source": "europe_pmc",
                    "version": None,
                    "license": None
                })

    return candidates


def attach_pdf(item_key, pdf_url=""):
    import fcntl

    item_key = validate_key(item_key)

    lock_dir = Path(__file__).parent / ".locks"
    lock_dir.mkdir(mode=0o700, exist_ok=True)

    lock_path = lock_dir / (item_key + ".lock")

    fd = os.open(
        lock_path,
        os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
        0o600
    )

    with os.fdopen(fd, "a+") as lock:
        try:
            fcntl.flock(
                lock.fileno(),
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )
        except BlockingIOError:
            raise RuntimeError(
                "PDF attachment already in progress"
            ) from None

        try:
            return _attach_pdf_unlocked(item_key, pdf_url)
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
