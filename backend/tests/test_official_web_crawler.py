"""Hermetic unit tests for the official agricultural web crawler."""

import httpx

from app.intelligence.ingestion.official_web_crawler import (
    OfficialAgriWebCrawler,
    crawl_and_refresh_models,
    is_url_allowlisted,
)


def test_allowlist_blocks_unofficial_domains_and_non_http():
    assert is_url_allowlisted("https://kau.in/package-of-practices") is True
    assert is_url_allowlisted("https://agritech.tnau.ac.in/agriculture/") is True
    assert is_url_allowlisted("https://random-blog.example.com/prices") is False
    assert is_url_allowlisted("javascript:alert(1)") is False


def test_crawler_respects_robots_and_deduplicates_content():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            if request.url.host == "kau.in":
                return httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")
            return httpx.Response(404)
        if request.url.path == "/private/secret":
            return httpx.Response(200, text="Should never be fetched")
        html = (
            "<html><head><title>Paddy Advisory</title></head>"
            "<body><script>ignore()</script><p>Palakkad paddy water guidance.</p></body></html>"
        )
        return httpx.Response(200, headers={"content-type": "text/html"}, text=html)

    crawler = OfficialAgriWebCrawler(
        min_delay_seconds=0.0,
        transport=httpx.MockTransport(handler),
    )
    docs = crawler.crawl_urls(
        [
            "https://evil.example.org/fake",
            "https://kau.in/private/secret",
            "https://kau.in/paddy-guide",
            "https://kau.in/paddy-guide-mirror",
        ],
        keywords=["paddy", "palakkad", "cotton"],
    )

    assert [d.status for d in docs] == [
        "BLOCKED_DOMAIN",
        "BLOCKED_ROBOTS",
        "VALID",
        "DUPLICATE",
    ]
    assert docs[2].title == "Paddy Advisory"
    assert "ignore()" not in docs[2].excerpt
    assert "Palakkad paddy" in docs[2].excerpt
    assert docs[2].keywords_matched == ["paddy", "palakkad"]
    assert docs[2].content_hash == docs[3].content_hash


def test_crawl_and_refresh_models_triggers_callback_only_with_valid_docs():
    called_with = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text="<html><title>Kerala Scheme</title><body>Support for paddy farmers.</body></html>",
        )

    def trainer(db, valid_docs):
        called_with.extend(valid_docs)
        return {"ingested": len(valid_docs)}

    crawler = OfficialAgriWebCrawler(min_delay_seconds=0.0, transport=httpx.MockTransport(handler))
    summary = crawl_and_refresh_models(
        db=None,  # type: ignore[arg-type]
        urls=["https://keralaagriculture.gov.in/schemes"],
        keywords=["paddy"],
        crawler=crawler,
        trainer_callback=trainer,
    )

    assert summary["valid_count"] == 1
    assert summary["training"]["triggered"] is True
    assert summary["training"]["details"] == {"ingested": 1}
    assert len(called_with) == 1
