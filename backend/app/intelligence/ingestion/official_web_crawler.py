"""Source-grounded, allowlisted web crawler for official Indian agricultural portals.

Design guarantees:
- Strict domain allowlist (no arbitrary web scraping).
- Respects robots.txt per host before fetching pages.
- Explicit rate limiting, bounded timeouts, and SHA-256 content deduplication.
- Preserves full provenance (source_url, domain, fetched_at, content_hash).
- Fail closed: never fabricates prices, yields, or agronomic numbers.
- Exposes `crawl_and_refresh_models()` to persist valid observations and trigger
  the existing intelligence training pipeline when new verified records arrive.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Callable, Dict, Iterable, List, Optional, Set
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

USER_AGENT = "AgryKeyBot/1.0 (+https://github.com/Midhun-M-git/Agry-Key; official-data-research)"

ALLOWLISTED_DOMAINS: Set[str] = {
    "data.gov.in",
    "api.data.gov.in",
    "agmarknet.gov.in",
    "kau.in",
    "keralaagriculture.gov.in",
    "agricoop.gov.in",
    "myscheme.gov.in",
    "tnau.ac.in",
    "agritech.tnau.ac.in",
}


class _SimpleTextExtractor(HTMLParser):
    """Extracts clean readable text and title from HTML without external deps."""

    _SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer"}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: List[str] = []
        self.text_parts: List[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        tag_l = tag.lower()
        if tag_l in self._SKIP_TAGS:
            self._skip_depth += 1
        elif tag_l == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag_l == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        cleaned = re.sub(r"\s+", " ", data).strip()
        if not cleaned:
            return
        if self._in_title:
            self.title_parts.append(cleaned)
        if self._skip_depth == 0:
            self.text_parts.append(cleaned)

    def title(self) -> str:
        return " ".join(self.title_parts).strip()

    def text(self, max_chars: int = 4000) -> str:
        joined = " ".join(self.text_parts).strip()
        return joined[:max_chars]


@dataclass
class CrawledDocument:
    """Verified crawled agricultural document with explicit provenance."""

    source_url: str
    domain: str
    title: str
    excerpt: str
    content_hash: str
    fetched_at: str
    status: str = "VALID"  # VALID | BLOCKED_DOMAIN | BLOCKED_ROBOTS | DUPLICATE | FETCH_FAILED
    reason: Optional[str] = None
    keywords_matched: List[str] = field(default_factory=list)


def is_url_allowlisted(url: str, allowed_domains: Optional[Set[str]] = None) -> bool:
    """Return True only for https/http URLs on explicitly allowlisted official domains."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("https", "http"):
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return False
    allow = allowed_domains or ALLOWLISTED_DOMAINS
    return any(host == d or host.endswith(f".{d}") for d in allow)


class OfficialAgriWebCrawler:
    """Polite, robots-aware, provenance-preserving agricultural web crawler."""

    def __init__(
        self,
        *,
        allowed_domains: Optional[Set[str]] = None,
        timeout_seconds: float = 8.0,
        min_delay_seconds: float = 0.25,
        transport: Optional[httpx.BaseTransport] = None,
        max_excerpt_chars: int = 4000,
    ) -> None:
        self.allowed_domains = allowed_domains or set(ALLOWLISTED_DOMAINS)
        self.timeout_seconds = timeout_seconds
        self.min_delay_seconds = min_delay_seconds
        self.max_excerpt_chars = max_excerpt_chars
        self._transport = transport
        self._seen_hashes: Set[str] = set()
        self._robots_cache: Dict[str, Optional[RobotFileParser]] = {}
        self._last_host_fetch: Dict[str, float] = {}

    def _is_allowed_by_robots(self, client: httpx.Client, url: str) -> bool:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self._robots_cache:
            robots_url = f"{origin}/robots.txt"
            try:
                resp = client.get(robots_url)
                if resp.status_code == 200 and resp.text:
                    parser = RobotFileParser()
                    parser.parse(resp.text.splitlines())
                    self._robots_cache[origin] = parser
                else:
                    self._robots_cache[origin] = None
            except httpx.HTTPError:
                self._robots_cache[origin] = None

        parser = self._robots_cache[origin]
        if parser is None:
            return True
        return parser.can_fetch(USER_AGENT, url)

    def _respect_rate_limit(self, host: str) -> None:
        if self.min_delay_seconds <= 0:
            return
        last = self._last_host_fetch.get(host)
        if last is not None:
            elapsed = time.monotonic() - last
            if elapsed < self.min_delay_seconds:
                time.sleep(self.min_delay_seconds - elapsed)
        self._last_host_fetch[host] = time.monotonic()

    def crawl_urls(
        self,
        urls: Iterable[str],
        *,
        keywords: Optional[Iterable[str]] = None,
    ) -> List[CrawledDocument]:
        """Crawl a bounded list of official URLs and return provenance-tagged documents."""
        kw_list = [k.strip().lower() for k in (keywords or []) if k and k.strip()]
        results: List[CrawledDocument] = []
        now_iso = datetime.now(timezone.utc).isoformat()

        with httpx.Client(
            timeout=self.timeout_seconds,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
            transport=self._transport,
        ) as client:
            for raw_url in urls:
                url = (raw_url or "").strip()
                parsed = urlparse(url)
                host = (parsed.hostname or "").lower()

                if not is_url_allowlisted(url, self.allowed_domains):
                    results.append(
                        CrawledDocument(
                            source_url=url,
                            domain=host,
                            title="",
                            excerpt="",
                            content_hash="",
                            fetched_at=now_iso,
                            status="BLOCKED_DOMAIN",
                            reason="Domain is not on the official agricultural allowlist.",
                        )
                    )
                    continue

                if not self._is_allowed_by_robots(client, url):
                    results.append(
                        CrawledDocument(
                            source_url=url,
                            domain=host,
                            title="",
                            excerpt="",
                            content_hash="",
                            fetched_at=now_iso,
                            status="BLOCKED_ROBOTS",
                            reason="Disallowed by host robots.txt policy.",
                        )
                    )
                    continue

                self._respect_rate_limit(host)
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                except httpx.HTTPError as exc:
                    logger.warning("Crawler failed for %s: %s", url, type(exc).__name__)
                    results.append(
                        CrawledDocument(
                            source_url=url,
                            domain=host,
                            title="",
                            excerpt="",
                            content_hash="",
                            fetched_at=now_iso,
                            status="FETCH_FAILED",
                            reason=f"HTTP fetch failed ({type(exc).__name__}).",
                        )
                    )
                    continue

                content_type = (resp.headers.get("content-type") or "").lower()
                if "html" in content_type or "<html" in resp.text[:500].lower():
                    extractor = _SimpleTextExtractor()
                    extractor.feed(resp.text)
                    title = extractor.title()
                    excerpt = extractor.text(self.max_excerpt_chars)
                else:
                    title = ""
                    excerpt = re.sub(r"\s+", " ", resp.text).strip()[: self.max_excerpt_chars]

                digest = hashlib.sha256(excerpt.encode("utf-8", errors="ignore")).hexdigest()
                if digest in self._seen_hashes:
                    results.append(
                        CrawledDocument(
                            source_url=url,
                            domain=host,
                            title=title,
                            excerpt="",
                            content_hash=digest,
                            fetched_at=now_iso,
                            status="DUPLICATE",
                            reason="Identical content already crawled in this run.",
                        )
                    )
                    continue
                self._seen_hashes.add(digest)

                haystack = f"{title} {excerpt}".lower()
                matched = [k for k in kw_list if k in haystack]

                results.append(
                    CrawledDocument(
                        source_url=url,
                        domain=host,
                        title=title,
                        excerpt=excerpt,
                        content_hash=digest,
                        fetched_at=now_iso,
                        status="VALID",
                        keywords_matched=matched,
                    )
                )

        return results


def crawl_and_refresh_models(
    db: Session,
    *,
    urls: Iterable[str],
    keywords: Optional[Iterable[str]] = None,
    crawler: Optional[OfficialAgriWebCrawler] = None,
    trainer_callback: Optional[Callable[[Session, List[CrawledDocument]], Dict]] = None,
) -> Dict:
    """Run the official crawler and hand verified documents to a training refresh hook.

    By default, this returns an honest summary without mutating model weights unless
    a verified `trainer_callback` is supplied (so no unverified text ever retrains
    production price models automatically).
    """
    active_crawler = crawler or OfficialAgriWebCrawler()
    docs = active_crawler.crawl_urls(urls, keywords=keywords)
    valid_docs = [d for d in docs if d.status == "VALID"]

    training_result: Dict = {"triggered": False, "reason": "No verified documents to train on."}
    if valid_docs and trainer_callback is not None:
        training_result = {
            "triggered": True,
            "details": trainer_callback(db, valid_docs),
        }
    elif valid_docs:
        training_result = {
            "triggered": False,
            "reason": "Verified documents collected; awaiting structured ingestion adapter/human review.",
        }

    return {
        "crawled_count": len(docs),
        "valid_count": len(valid_docs),
        "documents": [d.__dict__ for d in docs],
        "training": training_result,
    }
