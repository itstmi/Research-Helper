import ipaddress
import logging
import socket
from urllib.parse import urljoin, urlsplit

import httpx

from research_helper import web

MAX_BYTES = 25 * 1024 * 1024
MAX_REDIRECTS = 5


class FetchError(Exception):
    pass


NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _allowed(address):
    address = ipaddress.ip_address(address)
    return address.is_global and address not in NAT64


def public_host(url):
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return False
        if parts.port not in (None, 80, 443):
            return False
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
        return bool(infos) and all(_allowed(info[4][0]) for info in infos)
    except (ValueError, UnicodeError, OSError):
        return False


# Checks the address really connected to, against DNS rebinding.
def _peer_is_public(response):
    stream = response.extensions.get("network_stream")
    peer = stream.get_extra_info("server_addr") if stream else None
    return peer is None or _allowed(peer[0])


def download(url, client=None, max_bytes=MAX_BYTES):
    own = client is None
    client = client or web.client(follow_redirects=False, trust_env=False)
    try:
        for _ in range(MAX_REDIRECTS + 1):
            if not public_host(url):
                raise FetchError("Address is not a public web address")
            with client.stream("GET", url) as response:
                if not _peer_is_public(response):
                    raise FetchError("Address is not a public web address")
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("location", ""))
                    continue
                if response.status_code != 200:
                    raise FetchError(f"Status {response.status_code}")
                try:
                    declared = int(response.headers.get("content-length") or 0)
                except ValueError:
                    declared = 0
                if declared > max_bytes:
                    raise FetchError("File is too large")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > max_bytes:
                        raise FetchError("File is too large")
                return url, response.headers.get("content-type", ""), bytes(body)
        raise FetchError("Too many redirects")
    except FetchError:
        raise
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, UnicodeError, OSError) as error:
        raise FetchError(type(error).__name__) from error
    finally:
        if own:
            client.close()


def pdf_text(data, max_pages=40):
    if not data.startswith(b"%PDF"):
        raise FetchError("Not a PDF")
    from io import BytesIO

    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)
    try:
        reader = PdfReader(BytesIO(data))
        pages = list(reader.pages[:max_pages])
    except Exception as error:
        raise FetchError("Could not read the PDF") from error
    texts = []
    for page in pages:
        try:
            texts.append(page.extract_text() or "")
        except Exception:
            continue
    return "\n".join(texts)
