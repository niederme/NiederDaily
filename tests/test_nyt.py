import pytest
import requests
from unittest.mock import patch

from modules.nyt import (DEFAULT_FEEDS, GUARDIAN_US_RSS_URL, NYT_RSS_URL,
                         feed_stories, nyt_block)

NYT_ITEMS = """
<item>
  <title>Big Story One</title>
  <link>https://www.nytimes.com/2026/12/18/world/story1.html</link>
  <description>Something important happened.</description>
  <dc:creator>Reporter One and Reporter Two</dc:creator>
  <pubDate>Fri, 18 Dec 2026 10:30:12 +0000</pubDate>
  <media:content height="700" medium="image" url="https://static01.nyt.com/img1.jpg" width="1050"/>
</item>
<item>
  <title>Big Story Two</title>
  <link>https://www.nytimes.com/2026/12/17/business/story2.html</link>
  <description>Something else happened.</description>
  <dc:creator>By Reporter Three</dc:creator>
  <pubDate>Thu, 17 Dec 2026 23:00:00 -0500</pubDate>
</item>
<item>
  <title></title>
  <link>https://www.nytimes.com/promo</link>
</item>
<item>
  <title>No link</title>
  <link>javascript:alert(1)</link>
</item>
""" + "".join(
    f"<item><title>Story {i}</title><link>https://www.nytimes.com/{i}</link></item>" for i in range(10)
)


def rss(items: str) -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:media="http://search.yahoo.com/mrss/"><channel><title>Feed</title>'
            f'{items}</channel></rss>')


GUARDIAN_ITEMS = """
<item>
  <title>Guardian Story</title>
  <link>https://www.theguardian.com/us-news/story</link>
  <description>&lt;p&gt;A summary with &lt;a href="x"&gt;markup&lt;/a&gt; &amp;amp; entities.&lt;/p&gt;</description>
  <dc:creator>Guardian Reporter</dc:creator>
  <pubDate>Fri, 18 Dec 2026 09:00:00 GMT</pubDate>
  <media:content width="140" url="https://i.guim.co.uk/small.jpg"/>
  <media:content width="460" url="https://i.guim.co.uk/large.jpg"/>
</item>
"""


def test_reads_the_nyt_home_page_feed_by_default(requests_mock):
    requests_mock.get(NYT_RSS_URL, text=rss(NYT_ITEMS))
    result = nyt_block()
    assert DEFAULT_FEEDS[0]["url"] == NYT_RSS_URL
    assert len(result) == 5
    assert result[0] == {
        "title": "Big Story One",
        "abstract": "Something important happened.",
        "byline": "By Reporter One and Reporter Two",
        "published_date": "2026-12-18",
        "url": "https://www.nytimes.com/2026/12/18/world/story1.html",
        "thumbnail": "https://static01.nyt.com/img1.jpg",
        "thumbnail_square": False,
        "fallback_source": "",
    }


def test_no_api_key_is_sent(requests_mock):
    requests_mock.get(NYT_RSS_URL, text=rss(NYT_ITEMS))
    nyt_block()
    assert "api-key" not in requests_mock.last_request.url
    assert "api-key" not in requests_mock.last_request.headers


def test_keeps_an_existing_by_prefix_and_tolerates_missing_art(requests_mock):
    requests_mock.get(NYT_RSS_URL, text=rss(NYT_ITEMS))
    second = nyt_block()[1]
    assert second["byline"] == "By Reporter Three"
    assert second["thumbnail"] is None
    assert second["published_date"] == "2026-12-17"


def test_skips_items_without_a_title_or_a_web_link(requests_mock):
    requests_mock.get(NYT_RSS_URL, text=rss(NYT_ITEMS))
    titles = [s["title"] for s in nyt_block()]
    assert "" not in titles and "No link" not in titles


def test_falls_back_to_the_backup_feed_when_nyt_is_gone(requests_mock):
    requests_mock.get(NYT_RSS_URL, status_code=404)
    requests_mock.get(GUARDIAN_US_RSS_URL, text=rss(GUARDIAN_ITEMS))
    result = nyt_block()
    assert [s["title"] for s in result] == ["Guardian Story"]
    assert result[0]["fallback_source"] == "The Guardian"


def test_falls_back_when_nyt_returns_no_stories(requests_mock):
    requests_mock.get(NYT_RSS_URL, text=rss(""))
    requests_mock.get(GUARDIAN_US_RSS_URL, text=rss(GUARDIAN_ITEMS))
    assert nyt_block()[0]["title"] == "Guardian Story"


def test_falls_back_when_nyt_returns_something_that_is_not_xml(requests_mock):
    requests_mock.get(NYT_RSS_URL, text="<html><body>Gone")
    requests_mock.get(GUARDIAN_US_RSS_URL, text=rss(GUARDIAN_ITEMS))
    assert nyt_block()[0]["title"] == "Guardian Story"


def test_strips_markup_and_picks_the_widest_image():
    with patch("modules.nyt._fetch", return_value=rss(GUARDIAN_ITEMS).encode()):
        story = feed_stories({"name": "The Guardian", "url": GUARDIAN_US_RSS_URL})[0]
    assert story["abstract"] == "A summary with markup & entities."
    assert story["thumbnail"] == "https://i.guim.co.uk/large.jpg"


def test_long_summaries_are_trimmed():
    long_item = ("<item><title>Long</title><link>https://example.com/a</link>"
                 f"<description>{'word ' * 200}</description></item>")
    with patch("modules.nyt._fetch", return_value=rss(long_item).encode()):
        story = feed_stories({"name": "X", "url": "https://example.com/rss"})[0]
    assert len(story["abstract"]) <= 281
    assert story["abstract"].endswith("…")


def test_custom_feed_list_is_used(requests_mock):
    requests_mock.get("https://example.com/rss", text=rss(GUARDIAN_ITEMS))
    result = nyt_block([{"name": "Example", "url": "https://example.com/rss"}])
    assert result[0]["fallback_source"] == "Example"


def test_retries_a_transient_error(requests_mock):
    requests_mock.get(NYT_RSS_URL, [
        {"exc": requests.exceptions.ConnectionError},
        {"text": rss(NYT_ITEMS)},
    ])
    with patch("modules.nyt.time.sleep"):
        result = nyt_block()
    assert len(result) == 5
    assert requests_mock.call_count == 2


def test_raises_when_every_feed_fails(requests_mock):
    """Persistent failure must raise so _safe() logs it — never vanish silently."""
    requests_mock.get(NYT_RSS_URL, status_code=403)
    requests_mock.get(GUARDIAN_US_RSS_URL, status_code=410)
    with pytest.raises(requests.HTTPError):
        nyt_block()
    assert requests_mock.call_count == 2


def test_raises_when_no_feed_has_stories(requests_mock):
    requests_mock.get(NYT_RSS_URL, text=rss(""))
    requests_mock.get(GUARDIAN_US_RSS_URL, text=rss(""))
    with pytest.raises(RuntimeError):
        nyt_block()


def test_nyt_square_art_is_marked_square_and_uses_the_smaller_crop(requests_mock):
    item = """
<item>
  <title>Square Story</title>
  <link>https://www.nytimes.com/2026/12/18/us/square.html</link>
  <media:content height="1798" medium="image" width="1800"
    url="https://static01.nyt.com/images/2026/12/18/us/x/x-mediumSquareAt3X.jpg"/>
</item>
"""
    requests_mock.get(NYT_RSS_URL, text=rss(item))
    story = nyt_block()[0]
    assert story["thumbnail_square"] is True
    assert story["thumbnail"] == "https://static01.nyt.com/images/2026/12/18/us/x/x-square640.jpg"


def test_art_without_dimensions_is_not_square(requests_mock):
    item = """
<item>
  <title>Unknown Shape</title>
  <link>https://www.nytimes.com/2026/12/18/us/unknown.html</link>
  <media:content medium="image" url="https://static01.nyt.com/images/a-mediumSquareAt3X.jpg"/>
</item>
"""
    requests_mock.get(NYT_RSS_URL, text=rss(item))
    story = nyt_block()[0]
    assert story["thumbnail_square"] is False
    assert story["thumbnail"] == "https://static01.nyt.com/images/a-mediumSquareAt3X.jpg"
