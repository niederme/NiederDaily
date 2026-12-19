import pytest
import sys
from datetime import date, timedelta
from pathlib import Path

from renderer import render_email

WEATHER = {"locations": [{"location": "Warwick, NY", "temp": 54, "condition": "Overcast", "high": 61, "low": 44, "sunrise": "6:52am", "sunset": "7:31pm", "sentence": "Overcast today, with gusts up to 28 mph this afternoon.", "alerts": []}], "travel_city": None}
CALENDAR = [{"time": "9:00am", "title": "Weekly sync", "location": "Zoom", "calendar": "Personal", "identifier": "event-123", "calendar_color": "#0088FF", "all_day": False}]
REMINDERS = {"overdue": [{"title": "Call accountant", "due": "2026-03-20", "list": "House Wish List", "identifier": "reminder-123", "list_color": "#0088FF"}], "today": [], "upcoming": []}
MESSAGES = {
    "summary": "Yesterday was mostly logistics, a couple of check-ins, and one conversation still politely clearing its throat for a reply.",
    "thread_count": 4,
    "needs_reply_count": 1,
}
PHOTO = (b'\xff\xd8\xff' + b'\x00' * 100, {"year": "2019", "date": "2019-03-25", "location": "Warwick, NY", "is_favorite": True, "title": "Downtown selfie", "description": "Flash photo after drinks.", "keywords": ["friends", "night"], "filename": "IMG_1234.JPG", "face_count": 2})
NYT = [{"title": "Story One", "abstract": "Things happened.", "byline": "By Reporter One", "published_date": (date.today() - timedelta(days=1)).isoformat(), "url": "https://nytimes.com/1", "thumbnail": None}]


def _html_from_message(msg) -> str:
    html_part = next(part for part in msg.walk() if part.get_content_type() == "text/html")
    return html_part.get_payload(decode=True).decode()

def test_render_returns_mime_message():
    msg = render_email(
        recipient="me@example.com",
        welcome="Wednesday. Cold and grey.",
        weather=WEATHER, calendar=CALENDAR, reminders=REMINDERS,
        messages=MESSAGES, photo=PHOTO, nyt=NYT
    )
    assert msg["To"] == "me@example.com"
    assert "NiederDaily" in msg["Subject"]

def test_render_subject_includes_date():
    from datetime import date
    msg = render_email(recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=None, messages=None, photo=None, nyt=None)
    assert date.today().strftime("%Y") in msg["Subject"]

def test_render_includes_compact_weather():
    msg = render_email(
        recipient="me@example.com", welcome=None,
        weather=WEATHER, calendar=None, reminders=None, messages=None, photo=None, nyt=None
    )
    html = _html_from_message(msg)
    assert 'class="weather-line"' in html
    assert 'class="weather-summary"' in html
    assert "weather-card" not in html
    assert "<svg" not in html
    assert "54°" in html
    assert "(44°/61°)" in html
    assert "Overcast today, with gusts up to 28 mph this afternoon." in html
    assert "Sunrise" not in html
    assert "weatherkit.apple.com/legal-attribution.html" in html  # footer credit


def test_render_rule_separates_compact_weather_from_next_section():
    msg = render_email(
        recipient="me@example.com", welcome=None,
        weather=WEATHER, calendar=CALENDAR, reminders=None, messages=None, photo=None, nyt=None
    )
    html = _html_from_message(msg)
    assert html.count('class="section-rule"') == 1
    assert html.index("weather-line") < html.index('class="section-rule"') < html.index("Calendar")
    assert "Personal" in html
    assert "#0088FF" in html

def test_render_includes_photo_attachment():
    msg = render_email(
        recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=None, messages=None, photo=PHOTO, nyt=None
    )
    html = _html_from_message(msg)
    assert "On This Day" in html
    assert "March 25, 2019" in html
    assert "Flash photo after drinks." in html
    assert "Warwick, NY" in html
    assert "Favorite" not in html
    assert "2 faces" not in html
    assert "IMG_1234.JPG" not in html
    assert "Keywords:" not in html
    assert "photo-caption" not in html
    content_ids = [part.get("Content-ID", "") for part in msg.walk() if hasattr(part, "get")]
    assert any("onthisday" in cid for cid in content_ids)

def test_render_does_not_render_messages_section():
    msg = render_email(
        recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=None, messages=MESSAGES, photo=None, nyt=None
    )
    html = _html_from_message(msg)
    assert "Messages" not in html
    assert "Yesterday was mostly logistics" not in html
    assert "4 active conversations in the last day" not in html
    assert "1 still may need a reply" not in html

def test_render_skips_none_sections_without_error():
    # Should not raise, and should produce a valid email
    msg = render_email(recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=None, messages=None, photo=None, nyt=None)
    html = _html_from_message(msg)
    assert "NiederDaily" in html
    assert f'color:{__import__("renderer").ACCENT};' in html
    assert "@media only screen and (max-width: 640px)" in html
    assert '<div class="wrap">' in html

def test_render_welcome_appears_in_header():
    msg = render_email(
        recipient="me@example.com", welcome="Today is fine.",
        weather=None, calendar=None, reminders=None, messages=None, photo=None, nyt=None
    )
    html = _html_from_message(msg)
    assert "Today is fine." in html
    assert "font-style:italic" not in html

def test_render_reminders_hide_future_days():
    reminders = {
        "overdue": [],
        "today": [],
        "upcoming": [
            {"title": "Call mom", "due": "2026-03-26"},
            {"title": "Pick up Rx", "due": "2026-03-26"},
            {"title": "UMAC uniforms", "due": "2026-03-30"},
        ],
    }
    msg = render_email(
        recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=reminders, messages=None, photo=None, nyt=None
    )
    html = _html_from_message(msg)
    assert "Call mom" not in html
    assert "Pick up Rx" not in html
    assert "UMAC uniforms" not in html
    assert "All clear." in html


def test_render_reminders_include_list_label_and_color():
    msg = render_email(
        recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=REMINDERS, messages=None, photo=None, nyt=None
    )
    html = _html_from_message(msg)
    assert "House Wish List" in html
    assert "#0088FF" in html


def test_render_nyt_without_thumbnail_has_no_placeholder_block():
    msg = render_email(
        recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=None, messages=None, photo=None, nyt=NYT
    )
    html = _html_from_message(msg)
    assert 'class="nytthumb"' not in html
    assert "1d ago" in html
    assert "By Reporter One" in html
    assert "1d ago · By Reporter One" in html
    assert "text-transform:uppercase" in html


def test_render_places_photo_before_news():
    msg = render_email(
        recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=None, messages=None, photo=PHOTO, nyt=NYT
    )
    html = _html_from_message(msg)
    assert html.index("On This Day") < html.index("Story One")


TWEET_AUTHORED = {
    "id": "555", "text": "Shipping beats perfect.", "handle": "john",
    "display_name": "John", "date": "2021-06-23", "year": "2021",
    "like_count": 12, "url": "https://twitter.com/john/status/555", "source": "authored",
}
TWEET_BOOKMARK = {
    "id": "777", "text": "Local-first software is the future.", "handle": "steipete",
    "display_name": "Peter Steinberger", "date": "2026-06-20", "year": "2026",
    "like_count": 1240, "url": "https://twitter.com/steipete/status/777", "source": "bookmarked",
}


def test_render_includes_authored_tweet():
    msg = render_email(
        recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=None, messages=None, photo=None, nyt=None,
        tweet=TWEET_AUTHORED,
    )
    html = _html_from_message(msg)
    years = date.today().year - 2021
    assert f"You Tweeted · {years} years ago" in html
    assert "You Tweeted · 2021" not in html
    assert "Shipping beats perfect." in html
    assert "https://twitter.com/john/status/555" in html


def test_render_bookmarked_tweet_heading_and_author():
    msg = render_email(
        recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=None, messages=None, photo=None, nyt=None,
        tweet=TWEET_BOOKMARK,
    )
    html = _html_from_message(msg)
    assert "From Your Bookmarks" in html
    assert "Peter Steinberger" in html
    assert "@steipete" in html
    assert "1,240 likes" in html


def test_render_places_tweet_between_photo_and_news():
    msg = render_email(
        recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=None, messages=None,
        photo=PHOTO, nyt=NYT, tweet=TWEET_AUTHORED,
    )
    html = _html_from_message(msg)
    assert html.index("On This Day") < html.index("You Tweeted")
    assert html.index("You Tweeted") < html.index("Story One")


def test_render_calendar_section_includes_event_title():
    msg = render_email(
        recipient="me@example.com", welcome=None,
        weather=None, calendar=CALENDAR, reminders=None, messages=None, photo=None, nyt=None
    )
    html = _html_from_message(msg)
    assert "Weekly sync" in html
    assert "Personal" in html


def test_welcome_preserves_paragraphs_and_escapes_text():
    msg = render_email(
        recipient="me@example.com", welcome="First <priority>.\n\nSecond & final.",
        weather=None, calendar=None, reminders=None, messages=None, photo=None, nyt=None
    )
    html = _html_from_message(msg)
    assert '<p>First &lt;priority&gt;.</p><p>Second &amp; final.</p>' in html


def test_render_welcome_paragraphs_become_separate_p_tags():
    msg = render_email(recipient="me@example.com", welcome="City day today.\n\nThe game is on at 7.",
                       weather=None, calendar=None, reminders=None, messages=None,
                       photo=None, nyt=None)
    html = _html_from_message(msg)
    assert '<div class="welcome"><p>City day today.</p><p>The game is on at 7.</p></div>' in html


def test_calendar_row_puts_calendar_first_then_title_then_location():
    msg = render_email(recipient="me@example.com", welcome=None,
        weather=None, calendar=CALENDAR, reminders=None, messages=None, photo=None, nyt=None)
    html = _html_from_message(msg)
    row = html[html.index('class="list-time"'):]
    assert row.index("Personal") < row.index('class="calendar-title">Weekly sync') < row.index("Zoom")
    assert 'meta-sep' not in row.split("</div>")[0]


def test_footer_omits_weather_credit_without_weather():
    msg = render_email(recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=None, messages=None, photo=None, nyt=None)
    assert "legal-attribution" not in _html_from_message(msg)


def test_reminders_render_as_checkbox_rows_under_list_headings():
    reminders = {
        "overdue": [{"title": "Order heating oil", "due": "2026-03-20", "list": "Little York", "list_color": "#c27be3"}],
        "today": [{"title": "Return books", "due": "2026-03-21", "list": "Niedertodo", "list_color": "#0088FF"}],
        "upcoming": [{"title": "Call accountant", "due": "2026-03-24", "list": "Niedertodo"}],
    }
    msg = render_email(recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=reminders, messages=None, photo=None, nyt=None)
    html = _html_from_message(msg)
    assert html.count('class="reminder-list"') == 2
    assert html.index('class="reminder-list">Niedertodo') < html.index("Return books")
    assert html.index("Return books") < html.index('class="reminder-list">Little York') < html.index("Order heating oil")
    assert "Call accountant" not in html
    assert 'border-color:#c27be3' in html
    assert '<span class="reminder-status reminder-overdue">Overdue</span>' in html
    assert '<span class="reminder-status">Today</span>' in html
    assert '<span class="reminder-status">Tue</span>' not in html


def test_reminders_grouped_by_list_in_preferred_order():
    reminders = {
        "overdue": [
            {"title": "Pay invoice", "due": "2026-03-20", "list": "Work"},
            {"title": "Order heating oil", "due": "2026-03-20", "list": "Little York"},
        ],
        "today": [
            {"title": "Book flights", "due": "2026-03-21", "list": "niedertodo"},
            {"title": "Loose end", "due": "2026-03-21"},
        ],
        "upcoming": [{"title": "Renew passport", "due": "2026-03-22", "list": "Niedertodo"}],
    }
    msg = render_email(recipient="me@example.com", welcome=None,
        weather=None, calendar=None, reminders=reminders, messages=None, photo=None, nyt=None)
    html = _html_from_message(msg)
    order = ["Book flights", "Order heating oil", "Pay invoice", "Loose end"]
    assert "Renew passport" not in html
    positions = [html.index(t) for t in order]
    assert positions == sorted(positions)


def test_calendar_location_is_plain_line_under_title():
    msg = render_email(recipient="me@example.com", welcome=None,
        weather=None, calendar=CALENDAR, reminders=None, messages=None, photo=None, nyt=None)
    html = _html_from_message(msg)
    assert '<span class="calendar-location">Zoom</span>' in html
    css = html[html.index(".calendar-location{"):]
    rule = css[:css.index("}")]
    assert "font-size" not in rule and "margin" not in rule and "font-weight:400" in rule


def test_calendar_source_is_bold_in_its_calendar_color():
    msg = render_email(recipient="me@example.com", welcome=None,
        weather=None, calendar=CALENDAR + [{"time": "1:00pm", "title": "No color",
                                            "calendar": "Other", "all_day": False}],
        reminders=None, messages=None, photo=None, nyt=None)
    html = _html_from_message(msg)
    assert ('<span class="calendar-source calendar-line" style="color:#0088FF;">'
            '<span class="calendar-dot" style="display:inline-block;width:8px;height:8px;border-radius:4px;'
            'background:#0088FF;vertical-align:middle;margin:0 6px 2px 0;font-size:0;line-height:0;"></span>'
            'Personal</span>') in html
    assert '<span class="calendar-source calendar-line" style="color:#6d7178;">Other</span>' in html
    assert ".calendar-source{font-weight:700;}" in html


def test_authored_tweet_heading_singular_and_fallback():
    from renderer import _tweet_html
    last_year = str(date.today().year - 1)
    assert "You Tweeted · 1 year ago" in _tweet_html({**TWEET_AUTHORED, "year": last_year})
    this_year = str(date.today().year)
    assert f"You Tweeted · {this_year}" in _tweet_html({**TWEET_AUTHORED, "year": this_year})
    assert "You Tweeted<" in _tweet_html({**TWEET_AUTHORED, "year": ""})


def test_list_time_is_fixed_width_column_on_desktop_and_mobile():
    msg = render_email(recipient="me@example.com", welcome=None,
        weather=None, calendar=CALENDAR, reminders=None, messages=None, photo=None, nyt=None)
    html = _html_from_message(msg)
    cell = html[html.index('<td width="92"'):]
    cell = cell[:cell.index(">")]
    assert "width:92px;" in cell and "white-space:nowrap;" in cell
    assert "min-width:62px" not in html


def test_layout_avoids_css_gmail_web_ignores():
    """Gmail on the web drops flex and gap, which broke the rows there."""
    reminders = {"overdue": [{"title": "Pay bill", "due": "2026-03-20", "list": "Niedertodo", "list_color": "#0088FF"}],
                 "today": [{"title": "Return books", "due": "2026-03-21", "list": "Niedertodo"}], "upcoming": []}
    msg = render_email(recipient="me@example.com", welcome=None, weather=WEATHER, calendar=CALENDAR,
                       reminders=reminders, messages=None, photo=PHOTO, nyt=NYT, tweet=TWEET_AUTHORED)
    html = _html_from_message(msg)
    for banned in ("display:flex", "inline-flex", "gap:", "flex:", "flex-shrink", "align-items"):
        assert banned not in html, banned
    # Reminder status sits in its own right-aligned cell, not right after the title.
    row = html[html.index('class="reminder-row"'):]
    row = row[:row.index("</tr>")]
    assert '<td align="right"' in row and "Overdue" in row.split('<td align="right"')[1]


def test_square_nyt_art_gets_a_square_slot_and_landscape_art_keeps_3_by_2():
    from renderer import _nyt_html
    base = {"title": "T", "abstract": "", "byline": "", "published_date": None, "url": "https://nytimes.com/1"}
    html = _nyt_html([
        {**base, "thumbnail": "https://static01.nyt.com/a-square640.jpg", "thumbnail_square": True},
        {**base, "thumbnail": "https://i.guim.co.uk/b.jpg"},
    ])
    square, landscape = html.split('<img ')[1:3]
    assert 'class="nytthumb nytthumb-sq"' in square
    assert 'height="175"' in square and "height:175px" in square
    assert 'class="nytthumb"' in landscape
    assert 'height="117"' in landscape and "height:117px" in landscape


def test_square_slot_stays_square_on_phones():
    from renderer import BASE_STYLES as CSS
    assert ".nytthumb-sq{height:112px !important;}" in CSS
