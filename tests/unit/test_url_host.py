"""The host of a URL: one helper for the config loader's token rule, the label-free owners and the wizard."""
from __future__ import annotations

import pytest

from config.url_host import url_host


@pytest.mark.parametrize(("url", "host"), [
    ("https://Nayax-Cloud.atlassian.net/", "nayax-cloud.atlassian.net"),
    ("https://jira.local:8443", "jira.local:8443"),
    ("https://bot:s3cret@GitLab.Example.com/", "gitlab.example.com"),
    ("https://gitlab.example.com/gitlab/", "gitlab.example.com"),
    ("https://[::1]:8080/", "[::1]:8080"),       # not the host of https://[::1:8080]
    ("https://[::1:8080]/", "[::1:8080]"),
    ("https://gitlab.example.com:0", "gitlab.example.com:0"),
    ("gitlab.example.com", ""),                  # no scheme: no host
    ("", ""),
])
def test_the_host(url, host):
    assert url_host(url) == host


@pytest.mark.parametrize("url", [
    "https://bot:pw1#pw2@gitlab.example.com",    # a password with an unencoded '#', '/' or '?'
    "https://bot:pw1/pw2@gitlab.example.com",
    "https://bot:pw1?pw2@gitlab.example.com",
    "https://bot:12#pw2@gitlab.example.com",     # its first piece a number: read as a port
    "https://gitlab.example.com:port",           # a port that is not a number
    "https://gitlab.example.com:99999",          # nor a port at all
    "https://[bad",                              # a bracket that does not close
    "https://[bad]",
    "https://:8080",                             # a port with no host name
    "https://@:443",
])
def test_a_host_that_cannot_be_read_safely_is_empty(url):
    assert url_host(url) == ""


@pytest.mark.parametrize("url", [None, 5, b"https://gitlab.example.com"])
def test_a_url_that_is_not_text_has_no_host(url):
    """A YAML key left with no value loads as None."""
    assert url_host(url) == ""
