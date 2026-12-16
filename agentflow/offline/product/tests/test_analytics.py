from app.analytics import browser_of, device_of, referrer_host, visitor_hash

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17) AppleWebKit Mobile Safari/604.1"
CHROME = "Mozilla/5.0 (Macintosh) AppleWebKit Chrome/120 Safari/537"


def test_device_and_browser():
    assert device_of(IPHONE) == "mobile"
    assert device_of(CHROME) == "desktop"
    assert device_of("Googlebot/2.1") == "bot"
    assert browser_of(CHROME) == "Chrome"
    assert browser_of("curl/8") == "curl"


def test_referrer_host():
    assert referrer_host("") == "direct"
    assert referrer_host("https://news.example/a?b=1") == "news.example"


def test_visitor_hash_rotates_daily_and_hides_ip():
    a = visitor_hash("203.0.113.9", CHROME, "2026-01-01", "s")
    assert a == visitor_hash("203.0.113.9", CHROME, "2026-01-01", "s")
    assert a != visitor_hash("203.0.113.9", CHROME, "2026-01-02", "s")
    assert "203.0.113.9" not in a
