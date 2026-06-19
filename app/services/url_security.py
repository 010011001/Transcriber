"""SSRF guard — validate that a user-supplied URL points at a public host.

Used by any feature that fetches or posts to a user-controlled URL (URL
transcription via yt-dlp, outbound user webhooks). Resolves the hostname to its
IP(s) and rejects anything in a private / loopback / link-local / reserved range
so a logged-in user can't point the server at internal services (Redis, the
cloud metadata endpoint at 169.254.169.254, localhost, etc.).
"""
import ipaddress
import socket
from urllib.parse import urlparse


class UnsafeURLError(ValueError):
    """Raised when a URL fails the SSRF safety check."""


def _ip_is_blocked(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True  # not a parseable IP -> reject to be safe
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def validate_public_url(url: str) -> None:
    """Raise UnsafeURLError if url is malformed or resolves to a non-public IP.

    Checks scheme (http/https only), then resolves the hostname and rejects if
    ANY resolved address is internal (defeats DNS that points a public name at a
    private IP). Safe to call on untrusted input.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeURLError("URL must use http or https scheme")

    hostname = parsed.hostname
    if not hostname:
        raise UnsafeURLError("URL has no host")

    # If the host is already a literal IP, check it directly.
    try:
        ipaddress.ip_address(hostname)
        if _ip_is_blocked(hostname):
            raise UnsafeURLError("URL points at a non-public address")
        return
    except ValueError:
        pass  # hostname is a name, resolve it below

    # Resolve the name to every address it maps to; reject if any is internal.
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        raise UnsafeURLError("URL host could not be resolved")

    for info in infos:
        ip_str = info[4][0]
        if _ip_is_blocked(ip_str):
            raise UnsafeURLError("URL resolves to a non-public address")
