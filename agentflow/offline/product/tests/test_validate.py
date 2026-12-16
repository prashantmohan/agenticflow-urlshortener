import pytest

from app.validate import safe_host_header, url_error, valid_url

GOOD = [
    "http://example.com",
    "https://example.com/a/b?q=1&r=2#frag",
    "HTTPS://Example.COM/Path",
    "http://example.com:8080/x",
    "http://127.0.0.1/",
    "http://[::1]:8000/x",
    "https://sub-domain.example.co.uk/%E2%9C%93",
    "http://localhost/",
]

BAD = [
    ("http:// + delete * from 1", "spaces and SQL text"),
    ("http://x.com/'; DROP TABLE links;--", "SQL text with spaces"),
    ("", "empty"),
    ("http://", "no host"),
    ("http:///path", "no host"),
    ("http://exa mple.com/", "space in host"),
    ("http://x.com/a\r\nSet-Cookie: pwned=1", "CRLF"),
    ("http://x.com/a\nb", "newline"),
    ("http://x.com/a\tb", "tab"),
    ("http://x.com/\x00evil", "NUL"),
    ("javascript:alert(1)", "javascript scheme"),
    ("data:text/html,<script>alert(1)</script>", "data scheme"),
    ("file:///etc/passwd", "file scheme"),
    ("ftp://example.com/x", "ftp scheme"),
    ("//example.com/x", "scheme-relative"),
    ("example.com", "no scheme"),
    ("http:example.com", "no slashes"),
    ("http://user:pass@example.com/", "credentials"),
    ("http://example.com@evil.com/", "userinfo trick"),
    ("http://x.com\\@evil.com", "backslash"),
    ("http://example.com/<script>", "angle brackets"),
    ("http://example.com/\"onload=", "quote"),
    ("http://exämple.com/", "non-ASCII host"),
    ("http://example.com/ü", "non-ASCII path"),
    ("http://999.1.1.1/", "bad IPv4"),
    ("http://1.2.3/", "short IPv4"),
    ("http://-bad-.com/", "label edge hyphen"),
    ("http://exa_mple.com/", "underscore host"),
    ("http://example.com:99999/", "port too large"),
    ("http://example.com:0/", "port zero"),
    ("http://example.com:abc/", "port not a number"),
    ("http://[::zz]/", "bad IPv6"),
    ("http://" + "a" * 64 + ".com/", "label too long"),
    ("http://example.com/" + "a" * 2100, "too long"),
    (None, "none"),
    (5, "int"),
    (["http://example.com"], "list"),
]


@pytest.mark.parametrize("url", GOOD)
def test_good_urls_pass(url):
    assert url_error(url) is None


@pytest.mark.parametrize("url,why", [b for b in BAD if b[1]])
def test_bad_urls_are_refused(url, why):
    assert url_error(url) is not None, why


def test_a_sql_looking_url_made_only_of_url_characters_is_valid_data_not_code():
    # It is a legal URL; safety comes from parameterized queries (see test_security.py).
    assert valid_url("http://x.com/?id=1'/**/OR/**/'1'='1';--") is True


def test_the_user_reported_sample_is_refused_with_a_reason():
    assert "spaces" in url_error("http:// + delete * from 1")


@pytest.mark.parametrize("value", ["localhost:8000", "example.com", "[::1]:80", "127.0.0.1:1"])
def test_normal_host_headers_are_echoed(value):
    assert safe_host_header(value) == value


@pytest.mark.parametrize(
    "value", [None, "", "evil.com\r\nX: y", "a b", "evil.com/path", "ex@mple.com", "<x>", "a" * 300]
)
def test_odd_host_headers_fall_back_to_localhost(value):
    assert safe_host_header(value) == "localhost"
