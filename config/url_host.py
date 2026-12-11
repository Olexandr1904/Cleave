"""The host of a URL, for the rules that send a token to its own host only and for the texts that name a host. One
helper for the config loader, the label-free owners and the wizard: it imports nothing of Cleave's."""
from __future__ import annotations

from urllib.parse import urlsplit

# How a text names a host url_host could not read.
UNREADABLE = "a URL whose host cannot be read"


def url_host(url: str) -> str:
    """The URL's host, lower-cased, with its port when it has one (an IPv6 host in its brackets); "" when it has none or it cannot be read safely.
    Never raises, and never returns a piece of a user or a password: a password with an unencoded '/', '?' or '#'
    ends the host early, and its rest, with the '@', is read as a path, a query or a fragment. A value that is not
    text (a YAML key with no value is None) has no host."""
    if not isinstance(url, str):
        return ""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:      # a bracket that does not close, a port that is not a number
        return ""
    if "@" in parts.path + parts.query + parts.fragment:
        return ""
    host = (parts.hostname or "").lower()
    if not host:            # a port with no host name (`https://:8080`) is no host
        return ""
    if ":" in host:         # IPv6: bracketed, or its last group reads as a port
        host = f"[{host}]"
    return host if port is None else f"{host}:{port}"
