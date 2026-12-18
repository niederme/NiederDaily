#!/usr/bin/env python3
"""NiederDaily — daily personal email newsletter."""

import argparse
import logging
import sys
from pathlib import Path

log_dir = Path.home() / ".niederdaily" / "logs"
log_dir.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    filename=str(log_dir / "niederdaily.log"),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

import config as cfg
from modules.weather import weather_block, weather_sentence
from modules.calendar import calendar_block, calendar_access_granted, calendar_list_events
from modules.welcome import welcome_block
from modules import opening_history, profile
from modules.reminders import reminders_block, reminders_access_granted
from modules.messages import messages_block, contacts_access_granted
from modules.photo import photo_access_granted, photo_block
from modules.tweet import tweet_block
from modules.nyt import DEFAULT_FEEDS, feed_stories, nyt_block
from modules.parcel_api import live_packages_block
from renderer import render_email
from sender import send_email


def run(config_path: str = None, as_of=None, parcel_snapshot_path: str = None,
        require_packages: bool = False, test_mode: bool = False):
    try:
        conf = cfg.load_config(config_path)
    except cfg.ConfigError as e:
        logging.error(f"Config error: {e}")
        sys.exit(1)
    profile.configure(conf)
    if test_mode:
        require_packages = True
        # Fail closed: a test goes only to the explicitly configured owner address.
        allowed = (conf.get("test_recipient") or "").strip()
        if not allowed or conf.get("recipient_email") != allowed:
            logging.error("NiederDaily package test blocked: recipient is not the configured "
                          "test_recipient alone.")
            return False

    # Step 1 & 2: gather weather and calendar first (needed by welcome)
    weather = _safe(weather_block, conf, calendar_events=[])
    calendar = _safe(calendar_block, conf.get("calendars"), as_of=as_of)

    # Re-run weather with calendar events for travel detection
    if calendar:
        weather = _safe(weather_block, conf, calendar_events=calendar)

    # Generate Haiku sentence for each location
    if weather and weather.get("locations"):
        for loc in weather["locations"]:
            loc["sentence"] = weather_sentence(loc, conf["anthropic_api_key"])

    # Steps 3-6: independent modules
    reminders = _safe(reminders_block, conf.get("reminders_lists", []), as_of=as_of)
    messages  = None  # Unused quip has unreliable reply-state evidence; do not collect or generate.
    photo     = _safe(photo_block, conf["anthropic_api_key"], as_of=as_of)
    tweet     = _safe(tweet_block, as_of=as_of)
    nyt       = _safe(nyt_block, conf.get("news_feeds"))
    packages  = _safe(live_packages_block,
                      parcel_snapshot_path if parcel_snapshot_path is not None
                      else conf.get("parcel_snapshot_path"), as_of=as_of)

    if require_packages and (not packages or packages.get("freshness") != "fresh"
            or not (packages.get("shipments") or packages.get("unlabeled_statuses")
                    or packages.get("no_active"))
            or weather is None or calendar is None or reminders is None):
        logging.error("NiederDaily test blocked: fresh package summary or core sections unavailable.")
        return False

    # Step 7: orient the opening using the available day and task context.
    # Only a real daily send reads and later updates the mention history.
    real_send = not test_mode and as_of is None
    history_file = opening_history.history_path(conf)
    mention_history = opening_history.load(history_file) if real_send else {}
    welcome = _safe(welcome_block, conf["anthropic_api_key"],
                    weather_data=weather, calendar_events=calendar,
                    nyt_stories=nyt, photo=photo, messages=messages, tweet=tweet,
                    reminders=reminders, packages=packages,
                    mention_history=mention_history,
                    as_of=as_of,
                    # Private local diagnosis of rejected drafts; the log only gets reason codes.
                    rejections_path=conf.get("opening_rejections_path")
                    or Path.home() / ".niederdaily" / "state" / "opening_rejections.jsonl")

    msg = render_email(
        recipient=conf["recipient_email"],
        welcome=welcome,
        weather=weather,
        calendar=calendar_list_events(calendar, conf.get("calendar_hide_from_list")),
        reminders=reminders,
        messages=messages,
        photo=photo,
        nyt=nyt,
        tweet=tweet,
        packages=packages,
        as_of=as_of,
        test_mode=test_mode,
    )

    token_path = str(Path.home() / ".niederdaily" / "token.json")
    secret_path = str(Path.home() / ".niederdaily" / "client_secret.json")
    success = (send_email(msg, secret_path, token_path, max_attempts=1)
               if test_mode else send_email(msg, secret_path, token_path))
    if success:
        logging.info("NiederDaily package test sent successfully." if test_mode
                     else "NiederDaily sent successfully.")
        if real_send and welcome:
            from datetime import date as _today
            # Match only the reminders the opening could see, so a held-back item's
            # cooldown is not refreshed by an unrelated word.
            shown = opening_history.filter_for_prompt(reminders, mention_history, _today.today())
            mentioned = opening_history.mentioned_titles(welcome, shown)
            if not opening_history.record(history_file, mentioned, _today.today()):
                logging.warning("Could not update the opening mention history.")
    else:
        logging.error("Failed to send NiederDaily.")
    return success


def _safe(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        fn_name = getattr(fn, "__name__", fn.__class__.__name__)
        logging.warning(f"Module {fn_name} failed: {e}", exc_info=True)
        return None


def preflight():
    """Interactive check of all integrations. Run this before the first scheduled run."""
    print("NiederDaily Preflight Check\n" + "=" * 40)
    blocking_ok = True
    warnings = False

    def report(label: str, succeeded: bool, success_message: str, failure_message: str, *, blocking: bool):
        nonlocal blocking_ok, warnings
        if succeeded:
            print(f"✓ {label}{success_message}")
            return
        prefix = "✗" if blocking else "!"
        print(f"{prefix} {label}: {failure_message}")
        if blocking:
            blocking_ok = False
        else:
            warnings = True

    # Config
    try:
        conf = cfg.load_config()
        print("✓ Config loaded")
    except cfg.ConfigError as e:
        print(f"✗ Config: {e}")
        sys.exit(1)
    profile.configure(conf)

    # Calendar
    calendar_ready = calendar_access_granted(prompt=True)
    result = calendar_block(conf.get("calendars")) if calendar_ready else None
    report(
        "Calendar",
        result is not None,
        f" ({len(result or [])} events today)",
        "unavailable — grant full Calendar access in System Settings → Privacy & Security → Calendars. The newsletter will skip this section until access is granted.",
        blocking=False,
    )

    # Reminders
    reminders_ready = reminders_access_granted(prompt=True)
    rem = reminders_block(conf.get("reminders_lists", [])) if reminders_ready else None
    report(
        "Reminders",
        rem is not None,
        "",
        "unavailable — grant Reminders access in System Settings → Privacy & Security → Reminders. The newsletter will skip this section until access is granted.",
        blocking=False,
    )

    # Photos
    photos_ready = photo_access_granted(prompt=True)
    report(
        "Photos",
        photos_ready,
        " (Photo Library accessible)",
        "unavailable — grant Photos access in System Settings → Privacy & Security → Photos. The newsletter will skip this section until access is granted.",
        blocking=False,
    )

    # Twitter / birdclaw
    tweet = tweet_block()
    report(
        "Twitter",
        tweet is not None,
        f" (tweet of the day ready — {tweet['source']})" if tweet else "",
        "no tweet available — install birdclaw (brew install steipete/tap/birdclaw) and sync your archive/likes/bookmarks into ~/.birdclaw. The newsletter will skip this section until data is present.",
        blocking=False,
    )

    # Messages / chat.db
    from modules.messages import messages_db_readable
    report(
        "Messages",
        messages_db_readable(),
        " (chat.db readable — Full Disk Access granted)",
        "chat.db not accessible — add NiederDaily.app to Full Disk Access in System Settings → Privacy & Security → Full Disk Access. The newsletter will skip this section until access is granted.",
        blocking=False,
    )

    # Address Book / Contacts
    contacts_ready = contacts_access_granted(prompt=True)
    report(
        "Contacts",
        contacts_ready,
        " (Contacts accessible)",
        "unavailable — grant Contacts access in System Settings → Privacy & Security → Contacts. Message senders will fall back to raw handles until access is granted.",
        blocking=False,
    )

    # Gmail OAuth
    from pathlib import Path as P2
    token_path = P2.home() / ".niederdaily" / "token.json"
    secret_path = P2.home() / ".niederdaily" / "client_secret.json"
    if not secret_path.exists():
        print(f"✗ Gmail: client_secret.json not found at {secret_path}")
        print("  → Download it from Google Cloud Console (APIs & Services → Credentials)")
        blocking_ok = False
    else:
        try:
            from sender import get_gmail_service
            get_gmail_service(str(secret_path), str(token_path))
            print("✓ Gmail (OAuth token valid)")
        except Exception as e:
            print(f"✗ Gmail OAuth: {e}")
            blocking_ok = False

    # WeatherKit
    import requests
    try:
        from modules.weather import _make_jwt
        token = _make_jwt(conf)
        lat = conf["default_location"]["lat"]
        lon = conf["default_location"]["lon"]
        r = requests.get(
            f"https://weatherkit.apple.com/api/v1/availability/{lat}/{lon}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
        r.raise_for_status()
        print("✓ WeatherKit")
    except Exception as e:
        report(
            "WeatherKit",
            False,
            "",
            f"{e}. The newsletter will skip the weather section until this recovers.",
            blocking=False,
        )

    # Claude Haiku
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=conf["anthropic_api_key"])
        resp = client.messages.create(model="claude-haiku-4-5-20251001", max_tokens=10,
            messages=[{"role": "user", "content": "Say 'ok'"}])
        print("✓ Claude Haiku")
    except Exception as e:
        report(
            "Claude Haiku",
            False,
            "",
            f"{e}. The welcome line will be omitted until this recovers.",
            blocking=False,
        )

    # Top Stories (public RSS feeds; the first one that works is used)
    feeds = conf.get("news_feeds") or DEFAULT_FEEDS
    for index, feed in enumerate(feeds):
        name = feed.get("name") or feed["url"]
        label = "Top Stories" if index == 0 else f"Top Stories backup ({name})"
        try:
            stories = feed_stories(feed)
            if not stories:
                raise ValueError("feed returned no usable stories")
            print(f"✓ {label}: {len(stories)} stories from {name}")
        except Exception as e:
            later = "the backup feed will be used" if index < len(feeds) - 1 else "the news section will be skipped"
            report(label, False, "", f"{e}. If this persists, {later}.", blocking=False)

    print("\n" + ("=" * 40))
    if blocking_ok and not warnings:
        print("All checks passed. Load the LaunchAgent with:")
        print("  launchctl load ~/Library/LaunchAgents/me.nieder.daily.plist")
    elif blocking_ok:
        print("Preflight degraded. Scheduling is safe, but unavailable sections will be skipped until access is granted.")
        print("You can still load the LaunchAgent with:")
        print("  launchctl load ~/Library/LaunchAgents/me.nieder.daily.plist")
    else:
        print("Blocking checks failed. Fix the issues above before scheduling.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--config", default=None)
    parser.add_argument("--parcel-snapshot", default=None,
                        help="Fallback owner-private Parcel summary file, used only when the Parcel API (Keychain key) is unavailable.")
    parser.add_argument("--require-packages", action="store_true",
                        help="For a one-time real test, abort before sending if fresh packages or core sections are unavailable.")
    parser.add_argument("--test-packages", action="store_true",
                        help="Send one clearly marked package test to the owner (config test_recipient), with no automatic send retry.")
    parser.add_argument("--date", default=None,
                        help="Override 'today' (YYYY-MM-DD) — send the newsletter as if it were this date. "
                             "Affects the date-driven modules: tweet + photo on-this-day, calendar and "
                             "reminders for that day, the welcome greeting, and the email's date line. "
                             "Weather and NYT are always live (no historical data).")
    args = parser.parse_args()

    as_of = None
    if args.date:
        from datetime import date as _date
        try:
            as_of = _date.fromisoformat(args.date)
        except ValueError:
            parser.error(f"--date must be YYYY-MM-DD, got: {args.date}")

    if args.preflight:
        preflight()
    else:
        success = run(config_path=args.config, as_of=as_of,
                      parcel_snapshot_path=args.parcel_snapshot,
                      require_packages=args.require_packages,
                      test_mode=args.test_packages)
        if (args.require_packages or args.test_packages) and not success:
            sys.exit(1)
