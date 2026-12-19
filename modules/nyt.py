"""Top Stories: the front page from public RSS feeds.

The NYT closed its developer APIs (keys stop working from January 4, 2027), so
the section reads the NYT home page RSS feed, which needs no key. If that feed
fails or comes back empty, the next feed in the list fills in, and its stories
carry the outlet's name so the email says where they came from.
"""
from __future__ import annotations

import html
import logging
import re
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import requests

log = logging.getLogger(__name__)

NYT_RSS_URL = "https://rss.nytimes.com/services/xml/rss/nyt/HomePage.xml"
GUARDIAN_US_RSS_URL = "https://www.theguardian.com/us/rss"
PRIMARY_SOURCE = "The New York Times"
DEFAULT_FEEDS = [
    {"name": PRIMARY_SOURCE, "url": NYT_RSS_URL},
    {"name": "The Guardian", "url": GUARDIAN_US_RSS_URL},
]

MAX_STORIES = 5
MAX_ABSTRACT_CHARS = 280
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 5.0
HEADERS = {"User-Agent": "NiederDaily/1.0 (personal newsletter)"}

NS = {
    "dc": "http://purl.org/dc/elements/1.1/",
    "media": "http://search.yahoo.com/mrss/",
}
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


def _text(item: ET.Element, path: str) -> str:
    node = item.find(path, NS)
    return (node.text or "").strip() if node is not None and node.text else ""


def _plain(raw: str) -> str:
    """Feed descriptions may carry HTML (the Guardian's always do). Strip it and
    cap the length so one long summary can't swamp the section."""
    text = _SPACE_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", raw or ""))).strip()
    if len(text) <= MAX_ABSTRACT_CHARS:
        return text
    cut = text[:MAX_ABSTRACT_CHARS].rsplit(" ", 1)[0].rstrip(",;:.")
    return cut + "…"


def _http_url(url: str) -> str:
    return url if url.startswith(("https://", "http://")) else ""


def _published_date(raw: str) -> str:
    """RSS dates are RFC 822 ("Thu, 18 Dec 2026 15:04:05 +0000"); the renderer
    ages a plain ISO date."""
    if not raw:
        return ""
    try:
        return parsedate_to_datetime(raw).date().isoformat()
    except (TypeError, ValueError, IndexError):
        return ""


def _byline(raw: str) -> str:
    raw = raw.strip()
    if not raw:
        return ""
    return raw if raw.lower().startswith("by ") else f"By {raw}"


# NYT's feed offers a 1800px square crop (~480 KB). The same photo comes in a
# 640px square crop (~75 KB), plenty for the email's slot at 3x.
NYT_SQUARE_SUFFIX = "-mediumSquareAt3X.jpg"
NYT_SMALL_SQUARE_SUFFIX = "-square640.jpg"


def _pick_image(item: ET.Element) -> tuple[str | None, bool]:
    """Take the widest image the item offers and say whether it is square:
    the email's slot is shown at 2x on phones, and feeds often list a small
    crop first."""
    candidates = []
    for tag in ("media:content", "media:thumbnail"):
        for node in item.findall(tag, NS):
            url = _http_url(node.get("url", ""))
            medium = node.get("medium", "image")
            if url and medium == "image":
                try:
                    width = int(node.get("width") or 0)
                    height = int(node.get("height") or 0)
                except ValueError:
                    width = height = 0
                candidates.append((width, height, url))
    for node in item.findall("enclosure"):
        url = _http_url(node.get("url", ""))
        if url and node.get("type", "").startswith("image/"):
            candidates.append((0, 0, url))
    if not candidates:
        return None, False
    width, height, url = max(candidates, key=lambda c: c[0])
    # NYT's square crops are sometimes a few pixels off (1800x1798).
    square = width > 0 and height > 0 and abs(width - height) <= width * 0.02
    if square and url.endswith(NYT_SQUARE_SUFFIX):
        url = url[: -len(NYT_SQUARE_SUFFIX)] + NYT_SMALL_SQUARE_SUFFIX
    return url, square


def _parse(xml_bytes: bytes, source: str) -> list:
    root = ET.fromstring(xml_bytes)
    stories = []
    for item in root.iter("item"):
        title = _plain(_text(item, "title"))
        url = _http_url(_text(item, "link"))
        if not title or not url:
            continue
        thumbnail, square = _pick_image(item)
        stories.append({
            "title": title,
            "abstract": _plain(_text(item, "description")),
            "byline": _byline(_text(item, "dc:creator")),
            "published_date": _published_date(_text(item, "pubDate")),
            "url": url,
            "thumbnail": thumbnail,
            "thumbnail_square": square,
            # Only stories from a stand-in feed name their outlet in the email.
            "fallback_source": "" if source == PRIMARY_SOURCE else source,
        })
        if len(stories) == MAX_STORIES:
            break
    return stories


def _fetch(url: str) -> bytes:
    """Fetch one feed, retrying transient failures; raise on persistent ones."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=10)
            resp.raise_for_status()
            return resp.content
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as exc:
            status = exc.response.status_code if isinstance(exc, requests.HTTPError) else None
            retryable = status is None or status in RETRYABLE_STATUSES
            if retryable and attempt < MAX_ATTEMPTS:
                log.warning("News feed %s attempt %s/%s failed (%s); retrying.",
                            url, attempt, MAX_ATTEMPTS, exc)
                time.sleep(RETRY_DELAY_SECONDS * attempt)
                continue
            raise


def feed_stories(feed: dict) -> list:
    """Stories from one feed ({"name", "url"}). Raises if it can't be read."""
    return _parse(_fetch(feed["url"]), feed.get("name") or "")


def nyt_block(feeds: list | None = None) -> list | None:
    """Up to five front-page stories from the first feed that delivers any.

    Raises when every feed fails, so the orchestrator's _safe() logs it: a
    silently missing section is undiagnosable."""
    feeds = feeds or DEFAULT_FEEDS
    last_error: Exception | None = None
    for index, feed in enumerate(feeds):
        try:
            stories = feed_stories(feed)
        except (requests.RequestException, ET.ParseError) as exc:
            last_error = exc
            log.warning("News feed %s failed (%s).", feed.get("name") or feed.get("url"), exc)
            continue
        if stories:
            if index:
                log.warning("Top Stories is using the backup feed %s.", feed.get("name"))
            return stories
        log.warning("News feed %s had no usable stories.", feed.get("name") or feed.get("url"))
    if last_error is not None:
        raise last_error
    raise RuntimeError("No news feed returned any stories.")
