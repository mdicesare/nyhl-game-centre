#!/usr/bin/env python3
"""
NYHL Schedule & Standings Scraper

Scrapes the Agilex SSP WebForms application used by NYHL's Game Centre.
No REST API exists — we replay ASP.NET ViewState to fetch rendered HTML pages,
then parse the server-side tables into normalized JSON.

Usage:
    python nyhl_scrape.py                    # scrape current season, all divisions
    python nyhl_scrape.py --division U14     # one division only
    python nyhl_scrape.py --club "Vaughan"   # one club only
    python nyhl_scrape.py --team-id 12345    # one team by Agilex data-teamid
    python nyhl_scrape.py --season 25-26     # historical season
    python nyhl_scrape.py --dry-run          # parse but don't write files
"""

import argparse
import json
import logging
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

AGILEX_BASE = "https://www.agilex.ca/SSP/Hockey"
SCHEDULE_URL = f"{AGILEX_BASE}/schedules.aspx?event=176"
# Only a fallback: the standings event id is re-created by NYHL from season
# to season (it has moved 162 -> 171 -> 185; on 2026-10-05 the old 171 shell
# started answering every postback with a page that carries *no table at
# all*, which the slice guards read as "nothing published" and quietly kept
# the pre-season zeros). resolve_standings_event() points this at the
# current id from EVENT_MAP_URL before any standings request goes out.
STANDINGS_URL = f"{AGILEX_BASE}/Standings.aspx?event=171"
EVENT_MAP_URL = f"{AGILEX_BASE}/Event.js"

VIEWSTATE_GENERATOR = "EBDC8456"  # observed stable across sessions

# Be a polite guest. www.agilex.ca/robots.txt is a 404 (checked 2026-09-26),
# so there are no directives to obey — the house rules are therefore ours to
# keep: say who we are and where to reach us, wait THROTTLE_SECONDS between
# every request, back off when the site signals pressure, honour Retry-After
# when it is given, and fetch only what we publish. Problems with the run
# should be reported through the repository below.
USER_AGENT = (
    "NYHL-GameCentre/1.0 "
    "(+https://github.com/mdicesare/nyhl-game-centre; polite scraper, "
    "2s between requests) python-requests"
)

THROTTLE_SECONDS = 2.0

# Reported at the end of every run so the traffic this scraper generates is
# visible rather than assumed.
REQUEST_COUNT = 0


def bump_requests(n: int = 1) -> None:
    global REQUEST_COUNT
    REQUEST_COUNT += n

# Schedule HTML table ID
SCHEDULE_TABLE_ID = "sche_repeater"
# Standings HTML table ID
STANDINGS_TABLE_ID = "st_tblRepeater"

# Date format for Agilex form posts
AGILEX_DATE_FMT = "%d-%b-%Y"  # e.g. 31-Aug-2026

# Output paths (relative to project root)
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "public" / "data"
LOGO_DIR = Path(__file__).resolve().parent.parent / "public" / "images" / "teams"

# Logo base URL on Agilex (relative to /SSP/Hockey/ pages, ../ resolves to /SSP/)
LOGO_BASE_URL = f"{AGILEX_BASE}/../Images/NYHL/Logo"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("nyhl_scraper")


# ---------------------------------------------------------------------------
# HTTP session
# ---------------------------------------------------------------------------

def create_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.5",
    })
    return s


def throttle():
    time.sleep(THROTTLE_SECONDS)


# Agilex degrades in two ways while it is publishing or rate-limiting, both
# answered with HTTP 200 and no error status:
#   1. a 253-byte "The requested URL is invalid." stub
#   2. a full-size page whose ViewState collapsed to a few hundred bytes
# Case 2 is the dangerous one: the page looks fine by byte count, but with no
# ViewState ASP.NET posts back with no control state, renders no dropdowns and
# no rows, and the scrape records "0 games" as fact. A healthy page here
# carries ~4.5KB of ViewState.
THROTTLE_MARKER = "The requested URL is invalid"
MIN_VIEWSTATE = 1000


def is_throttle_stub(html: str) -> bool:
    return THROTTLE_MARKER in html or len(html) < 1000


def has_full_viewstate(html: str) -> bool:
    return len(extract_viewstate(html).get("__VIEWSTATE", "")) >= MIN_VIEWSTATE


def request_with_retry(do_request, *, label: str, healthy=None, attempts: int = 8,
                       fatal: bool = True):
    """Repeat a request until Agilex serves a usable page.

    Backs off 5s, 10s, 20s, 40s, 60s... A degraded window lasted about five
    minutes while the new season was being published, so the retries are sized
    to outlast one rather than give up inside it.

    fatal=False returns None instead of exiting, for callers whose dataset can
    be skipped without endangering the other one — a dead schedule page must
    not stop standings from updating.
    """
    is_ok = healthy if healthy is not None else (lambda text: not is_throttle_stub(text))
    delay = 5
    for attempt in range(1, attempts + 1):
        resp = None
        failure = None
        try:
            bump_requests()
            resp = do_request()
            resp.raise_for_status()
        except requests.RequestException as exc:
            # A read timeout or a 5xx is the same story as a degraded page:
            # Agilex is publishing or rate-limiting. Letting it escape would
            # kill the whole run with a traceback on one slow response
            # instead of backing off and retrying like any other failure.
            # Drop resp too — an error page whose body happens to look healthy
            # must never be returned as if the request had succeeded.
            resp = None
            failure = f"{exc.__class__.__name__}: {exc}"
            # 429/503 is the site stating how long it wants to be left alone.
            # That answer outranks our own backoff schedule.
            http = getattr(exc, "response", None)
            if http is not None and http.status_code in (429, 503):
                try:
                    asked = int(http.headers.get("Retry-After", ""))
                except (TypeError, ValueError):
                    asked = 0
                if asked > delay:
                    delay = min(asked, 300)
        if resp is not None and is_ok(resp.text):
            return resp
        if failure is None:
            failure = f"unhealthy response ({len(resp.text)} bytes)"
        log.warning(
            "%s: %s — attempt %d/%d, backing off %ds",
            label, failure, attempt, attempts, delay,
        )
        if attempt < attempts:
            time.sleep(delay)
            delay = min(delay * 2, 60)
    if not fatal:
        log.warning(
            "%s: still unhealthy after %d attempts — continuing without this "
            "dataset; matching files will be left exactly as they are.",
            label, attempts,
        )
        return None
    log.error(
        "%s: still unhealthy after %d attempts. Aborting without writing "
        "anything so the site keeps its last good data.",
        label, attempts,
    )
    sys.exit(1)


# ---------------------------------------------------------------------------
# Logo handling
# ---------------------------------------------------------------------------

def extract_logo_codes(html: str) -> set[str]:
    """Extract unique team logo codes from HTML (data-alt on logo images)."""
    soup = BeautifulSoup(html, "lxml")
    codes = set()
    for img in soup.find_all("img", class_="logo-img"):
        code = img.get("data-alt", "").strip()
        if code:
            codes.add(code)
    return codes


def download_logos(session: requests.Session, codes: set[str], dry_run: bool = False) -> dict[str, str]:
    """
    Download team logos from Agilex. Returns a mapping of code -> local filename.
    Only downloads logos that don't already exist locally.
    """
    if not codes:
        return {}

    LOGO_DIR.mkdir(parents=True, exist_ok=True)
    mapping = {}

    for code in sorted(codes):
        filename = f"{code}.png"
        local_path = LOGO_DIR / filename
        mapping[code] = filename

        if local_path.exists():
            log.debug("Logo %s already exists, skipping", code)
            continue

        url = f"{LOGO_BASE_URL}/{filename}"
        try:
            if dry_run:
                log.info("Dry run: would download logo %s from %s", code, url)
                continue

            log.info("Downloading logo: %s", code)
            bump_requests()
            resp = session.get(url, timeout=15)
            if resp.status_code == 200 and len(resp.content) > 100:
                local_path.write_bytes(resp.content)
                log.info("Saved logo %s (%d bytes)", code, len(resp.content))
            else:
                log.warning("Logo %s not found or too small (%d bytes)", code, len(resp.content))
            throttle()
        except Exception as e:
            log.warning("Failed to download logo %s: %s", code, e)

    return mapping


def get_team_logo(team_data_attr: str) -> str:
    """
    Extract logo code from a pipe-delimited data attribute.
    e.g. "3250|NORTH TORONTO|25-26|U14|SL" -> we need the logo code
    which comes from the img data-alt, not this attribute.
    Returns empty string - logo codes come from extract_logo_codes().
    """
    return ""


# ---------------------------------------------------------------------------
# ViewState extraction
# ---------------------------------------------------------------------------

def extract_viewstate(html: str) -> dict:
    """Extract ASP.NET ViewState fields from raw HTML."""
    soup = BeautifulSoup(html, "lxml")
    fields = {}
    for name in ("__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION", "__VIEWSTATEENCRYPTED"):
        tag = soup.find("input", {"name": name})
        if tag:
            fields[name] = tag.get("value", "")
        else:
            fields[name] = ""
    # If VIEWSTATEGENERATOR missing from page, use known value
    if not fields.get("__VIEWSTATEGENERATOR"):
        fields["__VIEWSTATEGENERATOR"] = VIEWSTATE_GENERATOR
    log.info("ViewState extracted — __VIEWSTATE length: %d", len(fields.get("__VIEWSTATE", "")))
    return fields


# ---------------------------------------------------------------------------
# Schedule scraping
# ---------------------------------------------------------------------------

def fetch_schedule_page(
    session: requests.Session,
    viewstate: dict,
    *,
    event_id: int = 176,
    division: str = "ALL",
    tier: str = "ALL",
    game_type: str = "ALL",
    club: str = "ALL",
    arena: str = "ALL",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    event_target: str = "ddlDiv",
) -> str:
    """POST to schedules.aspx and return rendered HTML."""
    payload = {
        "__VIEWSTATE": viewstate["__VIEWSTATE"],
        "__VIEWSTATEGENERATOR": viewstate["__VIEWSTATEGENERATOR"],
        "__EVENTTARGET": event_target,
        "__EVENTARGUMENT": "",
        "lbEventID": str(event_id),
        "ddlDiv": division,
        "ddlTier": tier,
        "ddlType": game_type,
        "ddlClub": club,
        "ddlArena": arena,
    }
    if date_from:
        payload["dpFrom"] = date_from
    if date_to:
        payload["dpTo"] = date_to

    resp = request_with_retry(
        lambda: session.post(SCHEDULE_URL, data=payload, timeout=60),
        label="schedule POST",
    )
    # DEBUG: dump raw response
    debug_path = Path(__file__).resolve().parent / "debug_schedule.html"
    debug_path.write_text(resp.text, encoding="utf-8")
    log.debug("DEBUG: wrote %s (%d bytes)", debug_path, len(resp.text))
    return resp.text


def tier_label(text: Optional[str]) -> str:
    """Canonical tier label: "TIER 1" / "tier 1" -> "Tier 1", blank stays blank.

    The site's own text is inconsistent about case (the 24-25 schedule mixes
    both spellings inside one division) and the app matches tiers as exact
    strings — dropdown options, filters and saved teams all compare with ===,
    so mixed case would split one tier into two options and hide half its
    games. Same idea as title-casing team names in normalize_standings.
    """
    text = (text or "").strip()
    if not text:
        return ""
    return " ".join(word.capitalize() for word in text.split())


def pipe_tier(parts: list) -> str:
    """The tier half of a pipe identity — "" when it is only a placeholder.

    Every row link carries "id|NAME|season|division|TIER" (plus a logo field
    since the late-November 2026 markup). Since that redesign the tier slot
    reads "SL" on *every* row — real tiers never appear there anymore, and
    taking the placeholder at face value filed fresh tables under a bogus
    "Sl" tier while the real tier slices carried their old rows forward
    forever. The table's actual tier now lives in the request context (the
    selected ddlTier option), so a placeholder reads as "no tier declared"
    and the caller supplies the context. A pre-redesign row that still
    declares "Tier 1" passes straight through.
    """
    if len(parts) < 5:
        return ""
    raw = str(parts[4]).strip()
    if raw.upper() == "SL":
        return ""
    return tier_label(raw)


def split_division_tier(div_tier: str) -> tuple[str, str]:
    """Split a combined "U14 / Tier 3" cell into its two halves.

    With no tier the site still prints the separator ("U9 / "), and stripping
    the text removes the trailing space the split keys on — so a bare slash
    is treated as an empty tier rather than part of the label.
    """
    if " / " in div_tier:
        parts = div_tier.split(" / ", 1)
        return parts[0].strip(), tier_label(parts[1])
    if div_tier.endswith("/"):
        return div_tier[:-1].strip(), ""
    return div_tier, ""


def clean_livebarn(url: Optional[str]) -> str:
    """Keep only a real http(s) LiveBarn URL — anything else becomes "".

    This value is dropped straight into an href on the site, so the scheme
    has to be proven before it is written: a javascript: or data: URL must
    never travel from upstream HTML (or an old snapshot) into a clickable
    link, even when it happens to contain the word "livebarn". Everything
    the source actually serves is https://livebarn.com/... (one host, one
    scheme, across every value in the committed data), so requiring an
    http(s) scheme *and* a livebarn host loses nothing real while closing
    that door.
    """
    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return ""
    if "livebarn" not in parsed.netloc.lower():
        return ""
    return url


def parse_schedule_table(html: str) -> list[dict]:
    """
    Parse the schedule repeater table into structured rows.

    Two row shapes exist. The site renders the first one since the September
    2026 redesign; the second is what the pre-redesign page served, kept as a
    fallback so a revert mid-season does not read as "no games".

    Current shape — cells carry data-label, teams and score share one
    colspan cell:
      Date    - "05-Oct-2026&nbsp;Mon" with data='2026-10-05'
      Time    - "6:10 PM"
      (match) - class match-container: span.cell-away / cell-score / cell-home
                plus span.logo-span imgs (away logo first, home logo last)
      Div/Tier- "U12 / Tier 1"
      Type    - "FS"
      Arena   - "Commander Park R1"
      Status  - (often empty for scheduled games)

    Legacy shape (0-indexed positional):
      0: Date   1: Time   2: Away logo   3: Away team   4: Score
      5: Home logo   6: Home team   7: Div/Tier   8: Type
      9: Arena   10: Status   11: LiveBarn link or empty
    """
    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table", {"id": SCHEDULE_TABLE_ID})
    if not table:
        log.warning("Schedule table '%s' not found in response", SCHEDULE_TABLE_ID)
        return []

    rows = []
    skipped = 0
    for tr in table.find_all("tr"):
        cells = tr.find_all("td")
        labelled = {td.get("data-label"): td for td in cells if td.get("data-label")}

        if "Date" in labelled:
            # --- current shape ---
            date_cell = labelled["Date"]
            iso_date = date_cell.get("data", "")
            date_text = date_cell.get_text(strip=True)
            time_cell = labelled.get("Time")
            time_text = time_cell.get_text(strip=True) if time_cell else ""

            match = tr.find("td", class_="match-container")
            if match is None:
                # A labelled row without the team cell carries no game.
                skipped += 1
                continue

            def side_name(side: str) -> str:
                span = match.select_one(f"span.cell-{side}")
                if not span:
                    return ""
                link = span.find("a")
                return (link if link else span).get_text(strip=True)

            logos = match.select("span.logo-span img.logo-img")
            score_span = match.select_one("span.cell-score")

            away_name = side_name("away")
            home_name = side_name("home")
            away_logo = logos[0].get("data-alt", "").strip() if len(logos) > 0 else ""
            home_logo = logos[1].get("data-alt", "").strip() if len(logos) > 1 else ""
            score_text = score_span.get_text(strip=True) if score_span else ""

            div_cell = labelled.get("Div/Tier")
            division, tier = split_division_tier(
                div_cell.get_text(strip=True) if div_cell else ""
            )
            type_cell = labelled.get("Type")
            arena_cell = labelled.get("Arena")
            status_cell = labelled.get("Status")
            game_type = type_cell.get_text(strip=True) if type_cell else ""
            arena = arena_cell.get_text(strip=True) if arena_cell else ""
            status = status_cell.get_text(strip=True) if status_cell else ""

            # The watch button is an unlabelled trailing cell (its header is
            # an empty <th>) holding an anchor to LiveBarn that wraps a
            # stream icon — present for some games only. Match on the href
            # so the row's postback anchors can't be mistaken for it.
            stream_a = tr.find("a", href=re.compile("livebarn", re.I))
            livebarn = clean_livebarn(stream_a.get("href", "")) if stream_a else ""

        elif len(cells) >= 10:
            # --- legacy shape ---
            date_cell = cells[0]
            iso_date = date_cell.get("data", "")
            date_text = date_cell.get_text(strip=True)
            time_text = cells[1].get_text(strip=True)

            away_link = cells[3].find("a")
            away_name = away_link.get_text(strip=True) if away_link else cells[3].get_text(strip=True)
            away_img = cells[2].find("img", class_="logo-img")
            away_logo = away_img.get("data-alt", "").strip() if away_img else ""

            score_text = cells[4].get_text(strip=True)

            home_link = cells[6].find("a")
            home_name = home_link.get_text(strip=True) if home_link else cells[6].get_text(strip=True)
            home_img = cells[5].find("img", class_="logo-img")
            home_logo = home_img.get("data-alt", "").strip() if home_img else ""

            division, tier = split_division_tier(cells[7].get_text(strip=True))
            game_type = cells[8].get_text(strip=True)
            arena = cells[9].get_text(strip=True)
            status = cells[10].get_text(strip=True) if len(cells) > 10 else ""
            # Column 11 is the LiveBarn link or empty.
            stream_a = cells[11].find("a") if len(cells) > 11 else None
            livebarn = clean_livebarn(stream_a.get("href", "")) if stream_a else ""
        else:
            continue

        row = {
            "date": iso_date or date_text,
            "time": time_text,
            "awayTeam": {"id": "", "name": away_name, "logo": away_logo},
            "score": score_text,
            "homeTeam": {"id": "", "name": home_name, "logo": home_logo},
            "division": division,
            "tier": tier,
            "gameType": game_type,
            "arena": arena,
            "status": status,
            "livebarn": livebarn,
        }
        rows.append(row)

    if skipped:
        log.warning("Skipped %d labelled schedule rows without a match cell", skipped)
    log.info("Parsed %d schedule rows", len(rows))
    return rows


# ---------------------------------------------------------------------------
# Standings scraping
# ---------------------------------------------------------------------------

# Set once resolve_standings_event() has run, so the shared season-list GET
# in main() and a later scrape_standings() call only ever pay for the tiny
# Event.js fetch between them.
_STANDINGS_EVENT_RESOLVED = False


def parse_standings_event_id(js_text: str) -> Optional[int]:
    """Read g_EventID.NYHL.Standings out of the site's Event.js map.

    Pure and network-free so tests can pin it against the real file. Returns
    None on anything unrecognised, so callers keep the URL's built-in event
    id instead of failing the run over a config file.
    """
    client = re.search(r"\bNYHL\s*:\s*\{(.*?)\}", js_text, re.S)
    if not client:
        return None
    found = re.search(r"\bStandings\s*:\s*(\d+)", client.group(1))
    return int(found.group(1)) if found else None


def resolve_standings_event(session: requests.Session) -> str:
    """Point STANDINGS_URL at the current NYHL standings event (once/run).

    Every page's nav loads its event ids from Event.js — that map is the
    site's own answer to "which event is live", so one sub-kilobyte static
    GET per run replaces an id that has already gone stale twice. On any failure
    the run continues on the fallback URL exactly as before: the slice
    guards carry rows forward rather than losing them.
    """
    global STANDINGS_URL, _STANDINGS_EVENT_RESOLVED
    if _STANDINGS_EVENT_RESOLVED:
        return STANDINGS_URL
    _STANDINGS_EVENT_RESOLVED = True
    resp = request_with_retry(
        lambda: session.get(EVENT_MAP_URL, timeout=30),
        label="event map GET",
        healthy=lambda text: "g_EventID" in text,
        attempts=3,
        fatal=False,
    )
    event_id = parse_standings_event_id(resp.text) if resp is not None else None
    if not event_id:
        log.warning(
            "Event map unavailable or missing NYHL.Standings — standings "
            "will use the fallback %s", STANDINGS_URL,
        )
        return STANDINGS_URL
    resolved = f"{AGILEX_BASE}/Standings.aspx?event={event_id}"
    if resolved != STANDINGS_URL:
        log.info(
            "Standings event id from Event.js: %d (fallback was %s)",
            event_id, STANDINGS_URL,
        )
    STANDINGS_URL = resolved
    return STANDINGS_URL


def fetch_standings_page(
    session: requests.Session,
    viewstate: dict,
    *,
    event_id: int = 162,
    division: str = "ALL",
    tier: str = "ALL",
    season: str = "",
    game_type: str = "FS",
    event_target: str = "ddlDiv",
) -> str:
    """POST to Standings.aspx and return rendered HTML."""
    payload = {
        "__VIEWSTATE": viewstate["__VIEWSTATE"],
        "__VIEWSTATEGENERATOR": viewstate["__VIEWSTATEGENERATOR"],
        "__EVENTTARGET": event_target,
        "__EVENTARGUMENT": "",
        "lbEventID": str(event_id),
        "lbGameType": game_type,
        "ddlDiv": division,
        "ddlTier": tier,
        "ddlType": game_type,
    }
    if season:
        payload["ddlSeason"] = season

    resp = request_with_retry(
        lambda: session.post(STANDINGS_URL, data=payload, timeout=60),
        label=f"standings POST ({game_type} {division} {tier})",
        # The full-size page with a collapsed ViewState answers 200 and parses
        # to "no rows", which is indistinguishable from a season that has not
        # been published — refuse it here rather than record that as fact.
        healthy=has_full_viewstate,
    )
    # DEBUG: dump raw standings response
    debug_path = Path(__file__).resolve().parent / "debug_standings.html"
    debug_path.write_text(resp.text, encoding="utf-8")
    log.debug("DEBUG: wrote %s (%d bytes)", debug_path, len(resp.text))
    return resp.text


def parse_standings_table(html: str, context_tier: str = "") -> list[dict]:
    """
    Parse the standings repeater table into structured rows.

    Two row shapes exist (the site redesigned in September 2026); the first is
    current, the second kept as a fallback so a revert mid-season does not read
    as "no standings".

    Current shape — logo and team share one leading cell, every stat cell
    declares its column via data-label:
      cell-team: img.logo-img plus a balloon link whose data attr is the
                 pipe identity "3250|NORTH TORONTO|25-26|U14|Tier 1"
                 (the logo link holds the same identity but a placeholder
                 tier, so the balloon link is the one to trust)
      labels:    GP, W-L-T, PTS, WIN%, GFA, GAA, GF, GA, GF/GA,
                 Home, Away, P10, Streak, PIM

    Since the late-November 2026 markup the *balloon* link carries the same
    placeholder "SL" in its tier slot too (identity grew a sixth logo field),
    so no row declares its tier anymore: pipe_tier reads the placeholder as
    empty and `context_tier` — the tier this response is displaying, from the
    selected ddlTier option or the tier that was just posted — fills it in.
    A row that still declares a real tier (pre-redesign markup) wins over the
    context, which is what keeps an echoed table from being relabelled.

    Legacy shape (0-indexed positional):
      0: Logo (img data-alt)   1: Team (data attr "3250|TEAM|25-26|U14|Tier 1")
      2: GP   3: W-L-T   4: PTS   5: WIN%   6: GFA   7: GAA   8: GF
      9: GA  10: GF/GA  11: Home  12: Away  13: P10  14: Streak  15: PIM
    """
    def safe_int(text):
        text = text.strip().replace(",", "")
        try:
            return int(text)
        except (ValueError, TypeError):
            return 0

    def safe_float(text):
        text = text.strip().replace(",", "")
        try:
            return float(text)
        except (ValueError, TypeError):
            return 0.0

    def parse_wlt(text):
        w, l, t = 0, 0, 0
        if "-" in text:
            parts = text.split("-")
            if len(parts) == 3:
                try:
                    w, l, t = int(parts[0]), int(parts[1]), int(parts[2])
                except ValueError:
                    pass
        return w, l, t

    soup = BeautifulSoup(html, "lxml")
    # A chained tier response can carry more than one repeater table (the one
    # left over from the previous selection plus the new one). Reading only
    # the first silently drops whichever tier rendered second, so take them
    # all — the caller keys rows on the tier each row declares about itself.
    tables = soup.find_all("table", {"id": STANDINGS_TABLE_ID})
    if not tables:
        log.warning("Standings table '%s' not found in response", STANDINGS_TABLE_ID)
        return []

    rows = []
    for table in tables:
        for tr in table.find_all("tr"):
            cells = tr.find_all("td")
            if not cells:
                continue
            labelled = {td.get("data-label"): td for td in cells if td.get("data-label")}

            if "GP" in labelled:
                # --- current shape ---
                team_td = next(
                    (td for td in cells
                     if not td.get("data-label") and td.find("a", attrs={"data": True})),
                    None,
                )
                if team_td is None:
                    continue

                def cell_text(label):
                    td = labelled.get(label)
                    return td.get_text(strip=True) if td else ""

                # Balloon link first: the logo link's identity carries a
                # placeholder tier ("SL") that would make the row unfilterable.
                a_tag = tr.select_one("div.balloon a[data]") or team_td.find(
                    "a", attrs={"data": True}
                )
                team_id = ""
                team_name = ""
                division = ""
                tier = tier_label(context_tier)
                parts = a_tag.get("data", "").split("|")
                if len(parts) >= 5:
                    team_id = parts[0].strip()
                    team_name = parts[1].strip()
                    division = parts[3].strip()
                    tier = pipe_tier(parts) or tier
                elif len(parts) >= 2:
                    team_id = parts[0].strip()
                    team_name = parts[1].strip()
                if not team_name:
                    team_name = team_td.get("data", "").strip() or team_td.get_text(strip=True)

                logo_img = team_td.find("img", class_="logo-img")
                logo_code = logo_img.get("data-alt", "").strip() if logo_img else ""

                w, l, t = parse_wlt(cell_text("W-L-T"))
                row = {
                    "teamId": team_id,
                    "name": team_name,
                    "logo": logo_code,
                    "division": division,
                    "tier": tier,
                    "gp": safe_int(cell_text("GP")),
                    "w": w,
                    "l": l,
                    "t": t,
                    "pts": safe_int(cell_text("PTS")),
                    "winPct": safe_float(cell_text("WIN%")),
                    "gfAvg": safe_float(cell_text("GFA")),
                    "gaAvg": safe_float(cell_text("GAA")),
                    "gf": safe_int(cell_text("GF")),
                    "ga": safe_int(cell_text("GA")),
                    "home": cell_text("Home"),
                    "away": cell_text("Away"),
                    "last10": cell_text("P10"),
                    "streak": cell_text("Streak"),
                    "pim": safe_int(cell_text("PIM")),
                }
                rows.append(row)
                continue

            if len(cells) < 13:
                continue

            # --- legacy shape ---
            # Extract team identity from the data attribute on the <a> tag
            # Format: "3250|TEAM NAME|25-26|U14|Tier 1"
            team_cell = cells[1]
            a_tag = team_cell.find("a")
            team_id = ""
            team_name = team_cell.get("data", "").strip()
            division = ""
            tier = tier_label(context_tier)
            if a_tag:
                parts = a_tag.get("data", "").split("|")
                if len(parts) >= 5:
                    team_id = parts[0].strip()
                    team_name = parts[1].strip()
                    division = parts[3].strip()
                    tier = pipe_tier(parts) or tier
                elif len(parts) >= 2:
                    team_id = parts[0].strip()
                    team_name = parts[1].strip()

            if not team_name:
                team_name = team_cell.get_text(strip=True)

            w, l, t = parse_wlt(cells[3].get_text(strip=True))

            logo_code = ""
            logo_img = cells[0].find("img", class_="logo-img")
            if logo_img:
                logo_code = logo_img.get("data-alt", "").strip()

            row = {
                "teamId": team_id,
                "name": team_name,
                "logo": logo_code,
                "division": division,
                "tier": tier,
                "gp": safe_int(cells[2].get_text(strip=True)),
                "w": w,
                "l": l,
                "t": t,
                "pts": safe_int(cells[4].get_text(strip=True)),
                "winPct": safe_float(cells[5].get_text(strip=True)),
                "gfAvg": safe_float(cells[6].get_text(strip=True)),
                "gaAvg": safe_float(cells[7].get_text(strip=True)),
                "gf": safe_int(cells[8].get_text(strip=True)),
                "ga": safe_int(cells[9].get_text(strip=True)),
                "home": cells[11].get_text(strip=True),
                "away": cells[12].get_text(strip=True),
                "last10": cells[13].get_text(strip=True) if len(cells) > 13 else "",
                "streak": cells[14].get_text(strip=True) if len(cells) > 14 else "",
                "pim": safe_int(cells[15].get_text(strip=True)) if len(cells) > 15 else 0,
            }
            rows.append(row)

    log.info("Parsed %d standings rows", len(rows))
    return rows


# ---------------------------------------------------------------------------
# Season date range
# ---------------------------------------------------------------------------

def get_season_date_range(season: str) -> tuple[str, str]:
    """
    Return (start_date, end_date) for a NYHL season string like '26-27'.
    NYHL seasons run roughly late August through March/April.
    """
    # Parse "26-27" -> start year 2026, end year 2027
    parts = season.split("-")
    start_year = 2000 + int(parts[0])
    end_year = 2000 + int(parts[1])
    start = datetime(start_year, 8, 25)
    end = datetime(end_year, 4, 30)
    return start.strftime(AGILEX_DATE_FMT), end.strftime(AGILEX_DATE_FMT)


def current_season(today: Optional[datetime] = None) -> str:
    """
    Work out which NYHL season is running right now.
    Seasons run 25-Aug -> 30-Apr, so:
      Aug-Dec  -> the season starts this calendar year
      Jan-Jul  -> the season started last calendar year
    """
    today = today or datetime.now()
    start = (today.year % 100) if today.month >= 8 else (today.year % 100) - 1
    return f"{start:02d}-{(start + 1) % 100:02d}"


def season_is_complete(season: str, today: Optional[datetime] = None) -> bool:
    """True once the season's end date (30-Apr) has passed."""
    _, end_str = get_season_date_range(season)
    end = datetime.strptime(end_str, AGILEX_DATE_FMT)
    return (today or datetime.now()) > end


def read_json(path: Path) -> Optional[dict]:
    """Read a JSON file, returning None if missing or unreadable."""
    if not path.exists():
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def preserve_existing_snapshots() -> None:
    """
    Copy the default schedule/standings files into per-season snapshots
    before they get replaced. This is what lets completed seasons stay
    cached locally instead of being scraped again every morning.
    """
    for kind in ("schedule", "standings"):
        default = OUTPUT_DIR / f"{kind}.json"
        data = read_json(default)
        if not data:
            continue
        season = data.get("season")
        if not season:
            continue
        snap = OUTPUT_DIR / f"{kind}-{season}.json"
        if snap.exists():
            continue
        with open(snap, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        log.info("Preserved existing %s as %s", default.name, snap.name)


def chunk_date_range(start_str: str, end_str: str, chunk_days: int = 30) -> list[tuple[str, str]]:
    """Split a date range into 30-day chunks."""
    fmt = "%d-%b-%Y"
    start = datetime.strptime(start_str, fmt)
    end = datetime.strptime(end_str, fmt)
    chunks = []
    current = start
    while current < end:
        chunk_end = min(current + timedelta(days=chunk_days), end)
        chunks.append((
            current.strftime(fmt),
            chunk_end.strftime(fmt),
        ))
        current = chunk_end + timedelta(days=1)
    return chunks


# ---------------------------------------------------------------------------
# Filter options discovery
# ---------------------------------------------------------------------------

def extract_select_options(html: str, select_id: str) -> list[str]:
    """Extract option values from a <select> element."""
    soup = BeautifulSoup(html, "lxml")
    sel = soup.find("select", {"id": select_id})
    if not sel:
        return []
    return [opt.get("value", "") for opt in sel.find_all("option")]


def extract_selected_option(html: str, select_id: str) -> str:
    """Value of the option a server-rendered <select> shows as selected.

    ASP.NET marks it explicitly; when a server omits the attribute the
    browser shows and posts the first option, so fall back to that.
    """
    sel = BeautifulSoup(html, "lxml").find("select", {"id": select_id})
    if not sel:
        return ""
    options = sel.find_all("option")
    chosen = sel.find("option", selected=True) or (options[0] if options else None)
    return chosen.get("value", "") if chosen else ""


def extract_event_id(html: str) -> Optional[int]:
    """Read the hidden lbEventID the next postback must echo (None if absent)."""
    tag = BeautifulSoup(html, "lxml").find("input", {"id": "lbEventID"})
    if not tag:
        return None
    try:
        return int(tag.get("value") or "")
    except ValueError:
        return None


def discover_filters(html: str) -> dict:
    """Extract available filter options from the schedule page."""
    return {
        "divisions": extract_select_options(html, "ddlDiv"),
        "tiers": extract_select_options(html, "ddlTier"),
        "gameTypes": extract_select_options(html, "ddlType"),
        "clubs": extract_select_options(html, "ddlClub"),
        "arenas": extract_select_options(html, "ddlArena"),
        "seasons": extract_select_options(html, "ddlSeason"),
    }


# ---------------------------------------------------------------------------
# Data normalization
# ---------------------------------------------------------------------------

def normalize_game(raw: dict, season: str) -> dict:
    """Normalize a raw scraped schedule row into the application schema."""
    # Date is already ISO from the data attribute (e.g. "2025-10-26")
    game_date = raw.get("date", "")
    game_time = raw.get("time", "")

    # Try to convert 12h time to 24h
    if game_time:
        try:
            from datetime import datetime as _dt
            parsed_time = _dt.strptime(game_time, "%I:%M %p")
            game_time = parsed_time.strftime("%H:%M")
        except ValueError:
            pass

    # Parse score if present — format is "2 : 1" or "2:1"
    score = None
    status_text = raw.get("status", "").lower().strip()
    score_text = raw.get("score", "").strip()
    if score_text:
        # Handle "2 : 1", "2:1", etc.
        cleaned = score_text.replace(" ", "")
        if ":" in cleaned:
            parts = cleaned.split(":")
            if len(parts) == 2:
                try:
                    score = {"away": int(parts[0]), "home": int(parts[1])}
                except ValueError:
                    pass

    # Determine status category
    if score is not None:
        status_cat = "final"
    elif status_text in ("cancelled", "canceled"):
        status_cat = "cancelled"
    elif status_text in ("postponed", "ppd"):
        status_cat = "postponed"
    else:
        status_cat = "scheduled"

    away = raw.get("awayTeam", {})
    home = raw.get("homeTeam", {})

    # The site renders an unassigned side as an empty cell (preseason house
    # games get a blank opponent for weeks). Name it so a card never shows a
    # hole where a team belongs — and so the id below stays stable.
    away_name = (away.get("name", "") or "").strip() or "TBD"
    home_name = (home.get("name", "") or "").strip() or "TBD"

    # Build a stable ID
    game_id = f"{season}_{game_date}_{game_time}_{away_name}_{home_name}"

    return {
        "id": game_id,
        "date": game_date,
        "time": game_time,
        "homeTeam": {
            "id": home.get("id", ""),
            "name": home_name,
            "logo": home.get("logo", ""),
        },
        "awayTeam": {
            "id": away.get("id", ""),
            "name": away_name,
            "logo": away.get("logo", ""),
        },
        "division": raw.get("division", ""),
        "tier": raw.get("tier", ""),
        "gameType": raw.get("gameType", ""),
        "arena": raw.get("arena", ""),
        # LiveBarn watch URL ("" when the source offers no stream for the
        # game). Kept on the game so the list and detail sheet can link
        # straight to the replay instead of the visitor hunting for it.
        "livebarn": clean_livebarn(raw.get("livebarn", "")),
        "status": status_cat,
        "score": score,
    }


def normalize_standings(raw: dict, season: str, division: str, tier: str) -> dict:
    """Normalize a raw standings row."""
    name = raw.get("name", "").strip()
    # Normalize to title case to match schedule data (e.g. "VAUGHAN BLUE" -> "Vaughan Blue")
    name = " ".join(word.capitalize() for word in name.split()) if name else name
    return {
        "teamId": raw.get("teamId", ""),
        "name": name,
        "logo": raw.get("logo", ""),
        "division": raw.get("division", division),
        "tier": tier_label(raw.get("tier") or tier),
        "season": season,
        "gp": raw.get("gp", 0),
        "w": raw.get("w", 0),
        "l": raw.get("l", 0),
        "t": raw.get("t", 0),
        "pts": raw.get("pts", 0),
        "winPct": raw.get("winPct", 0.0),
        "gfAvg": raw.get("gfAvg", 0.0),
        "gaAvg": raw.get("gaAvg", 0.0),
        "gf": raw.get("gf", 0),
        "ga": raw.get("ga", 0),
        "home": raw.get("home", ""),
        "away": raw.get("away", ""),
        "last10": raw.get("last10", ""),
        "streak": raw.get("streak", ""),
        "pim": raw.get("pim", 0),
    }


# ---------------------------------------------------------------------------
# Main scraper
# ---------------------------------------------------------------------------

def game_identity(game: dict) -> tuple:
    """
    What makes two schedule rows the same game.

    Date, time, division, tier, type and both teams — the fixture itself.
    Deliberately not the row: the source renders the same game twice in two
    ways (identical rows differing only in the postback control index, and
    one fixture listed as scheduled and again as final), while a club that
    fields teams in two divisions gets two genuinely different rows that
    share an id but differ here. status/score/arena are outcomes of the
    fixture, not part of it, so a stale copy still matches the played one.
    """
    return (
        game.get("date"), game.get("time"), game.get("division"),
        game.get("tier"), game.get("gameType"),
        (game.get("awayTeam") or {}).get("name"),
        (game.get("homeTeam") or {}).get("name"),
    )


def played_rank(game: dict) -> int:
    """Higher when a row actually records a result — the copy worth keeping."""
    return (2 if game.get("status") == "final" else 0) + (1 if game.get("score") else 0)


def scrape_schedules(
    session: requests.Session,
    viewstate: dict,
    *,
    season: str = "26-27",
    division: str = "ALL",
    club: str = "ALL",
    arena: str = "ALL",
    tier: str = "ALL",
) -> list[dict]:
    """Scrape schedules for an entire season in 30-day chunks."""
    start_str, end_str = get_season_date_range(season)
    chunks = chunk_date_range(start_str, end_str, chunk_days=30)
    log.info("Scraping schedules: %d chunks from %s to %s", len(chunks), start_str, end_str)

    # Dedupe on the fixture, not on the row: see game_identity(). The dict
    # keeps scrape order (chunks run chronologically) and re-inserting a
    # better copy holds its position, so the output stays in date order.
    games_by_identity: dict[tuple, dict] = {}
    for i, (chunk_start, chunk_end) in enumerate(chunks, 1):
        log.info("Chunk %d/%d: %s → %s", i, len(chunks), chunk_start, chunk_end)
        html = fetch_schedule_page(
            session,
            viewstate,
            division=division,
            club=club,
            arena=arena,
            tier=tier,
            date_from=chunk_start,
            date_to=chunk_end,
        )
        raw_rows = parse_schedule_table(html)
        for raw in raw_rows:
            game = normalize_game(raw, season)
            key = game_identity(game)
            kept = games_by_identity.get(key)
            if kept is None:
                games_by_identity[key] = game
            elif played_rank(game) > played_rank(kept):
                log.info("Replacing stale copy of %s %s @ %s with the played one",
                         game.get("date"), game.get("awayTeam", {}).get("name"),
                         game.get("homeTeam", {}).get("name"))
                games_by_identity[key] = game
            else:
                log.info("Skipping duplicate source row: %s %s @ %s",
                         game.get("date"), game.get("awayTeam", {}).get("name"),
                         game.get("homeTeam", {}).get("name"))
        if i < len(chunks):
            throttle()

    all_games = list(games_by_identity.values())
    log.info("Total schedule games scraped: %d", len(all_games))
    return all_games


def scrape_standings(
    session: requests.Session,
    *,
    season: str = "26-27",
    division: str = "ALL",
    tier: str = "ALL",
    only_divisions: Optional[set[str]] = None,
    initial_html: Optional[str] = None,
    listed_tiers: Optional[dict[tuple[str, str], set[str]]] = None,
) -> list[dict]:
    """Scrape standings for a season, walking every division and tier.

    The standings page builds its tier dropdown *per division*: a fresh page
    only offers the default division's first tier, so a tier posted together
    with the division change is rejected by ASP.NET and quietly falls back to
    Tier 1 — which is why every snapshot used to hold Tier 1 only. Reaching
    the other tiers takes two chained POSTs per game type:

      __EVENTTARGET=ddlDiv   -> the response carries this division's real
                                tier list plus the default tier's table
      __EVENTTARGET=ddlTier  -> one POST per remaining tier, replaying the
                                ViewState the response above just returned

    The event id (hidden lbEventID) is scoped to the season *and* to the
    game type, so a scrape of any season other than the one the page opened
    on first selects that season, and then keeps one id per game type,
    taking each from the response that first produced it — exactly as a
    browser does, moving the type dropdown and posting the hidden field of
    the page it is looking at. Under an id that belongs to another season
    the site answers with a *different event's* stats (the 25-26 backfill
    recorded playoff rows under Fall/Winter Season labels that way), and
    under another type's id it serves that type's table whatever ddlType
    says (the first multi-division run recorded WS rows under FS labels).

    Division "ALL" walks every division the page lists, unless only_divisions
    narrows it to divisions the caller already knows hold data — the page
    offers every division the event has (U07..U21, OTH), and probing empties
    is the largest request cost in the run. initial_html lets a caller that
    has already fetched this page hand it over instead of paying for a
    second GET. Each POST is throttled, and a POST that exhausts its retries
    aborts the whole run instead of writing a half-scraped tier set over a
    complete one.

    listed_tiers, when the caller passes a dict, is filled with the tier list
    each healthy division step declared for its (division, game type) — the
    site's own answer to which tables exist there. The merge uses it to retire
    rows for tiers the site does not list (see merge_standings).
    """
    # Every entry point resolves the current event first: main() does it
    # before the shared season-list GET, and a direct caller (dropcheck,
    # a scoped debug run) lands here without one. After the first call this
    # is free.
    resolve_standings_event(session)

    # GET standings page to harvest its ViewState and event ID
    if initial_html:
        log.info("Reusing the standings page the caller already fetched")
        page_html = initial_html
    else:
        log.info("Fetching standings page for ViewState...")
        resp = request_with_retry(
            lambda: session.get(STANDINGS_URL, timeout=60),
            label="standings GET",
            healthy=has_full_viewstate,
        )
        page_html = resp.text
        throttle()
    viewstate = extract_viewstate(page_html)

    # Extract lbEventID from hidden field (varies by season/event)
    soup = BeautifulSoup(page_html, "lxml")
    event_id = extract_event_id(page_html) or 162
    log.info("Standings event ID: %d", event_id)

    # The URL opens on whatever event Event.js reported (185 for 26-27 as of
    # 2026-10-05, previously 171) and only a ddlSeason postback rebinds the
    # hidden event id to another
    # season's event (162 for 25-26, 136 for 24-25). Posting a past season
    # under the stale id makes the site answer with a *different event's*
    # stats: the 25-26 backfill walked the whole season against event 171
    # and recorded playoff rows under Fall/Winter Season labels (191 of
    # 473). A browser picks the season first and then posts whatever id
    # that response handed back — do the same when the page is on a
    # season we are not scraping.
    selected_season = extract_selected_option(page_html, "ddlSeason")
    if season and selected_season and selected_season != season:
        log.info(
            "Standings page is on season %s but we scrape %s — selecting it "
            "to rebind the event id",
            selected_season, season,
        )
        page_html = fetch_standings_page(
            session,
            viewstate,
            event_id=event_id,
            season=season,
            event_target="ddlSeason",
        )
        throttle()
        viewstate = extract_viewstate(page_html)
        rebound = extract_event_id(page_html)
        if rebound:
            log.info("Standings event ID rebound: %d -> %d", event_id, rebound)
            event_id = rebound
        else:
            log.warning(
                "Season postback carried no lbEventID — continuing with %d",
                event_id,
            )
        rebound_season = extract_selected_option(page_html, "ddlSeason")
        if rebound_season and rebound_season != season:
            log.warning(
                "Season postback landed on %s, not %s — tables may still be "
                "read from the wrong event",
                rebound_season, season,
            )
        # The rebound response carries the new season's dropdowns (and
        # collapsed viewstate guards already rejected a degraded page),
        # so discovery below reads it instead of the un-rebound GET.
        soup = BeautifulSoup(page_html, "lxml")
    elif season and not selected_season:
        # Without a readable season dropdown there is no way to tell whether
        # the page sits on the season we mean to scrape, so say so rather
        # than let a stale event id poison a backfill without a trace.
        log.warning(
            "No readable ddlSeason on the standings page — cannot confirm it "
            "is on %s; walking with event id %d",
            season, event_id,
        )

    # Discover available game types from the standings page
    type_select = soup.find("select", {"id": "ddlType"})
    game_types = ["FS"]
    if type_select:
        game_types = [
            opt.get("value", "FS")
            for opt in type_select.find_all("option")
            if opt.get("value")
        ]
    log.info("Available standings game types: %s", game_types)

    # lbEventID is scoped to (season, game type), not just to the season: after
    # a type change the site hands back that type's own id (25-26 is 162 for
    # FS, 167 for WS), and a type-specific id answers with *its own* table
    # whatever ddlType says — posting 167 while asking for FS served the WS
    # table for every FS pass once the walk had done one WS request, which is
    # how the first multi-division run recorded WS rows under FS labels (U07,
    # the first division, was the only one right). A browser reaches each type
    # from the page's main id, where ddlType is still honoured, then posts the
    # id that response carried. Seed every type with that main id and keep each
    # one's id to itself, so each type's first request is its own div step.
    event_ids: dict[str, int] = {gt: event_id for gt in game_types}
    log.info("Standings event ID per game type: %s",
             ", ".join(f"{gt}={ev}" for gt, ev in event_ids.items()))

    # Unlike the schedule page, ddlDiv here has no ALL option — resolve it to
    # the real list so "ALL" means every division rather than the default one.
    divisions = extract_select_options(page_html, "ddlDiv")
    if division != "ALL":
        divisions = [division]
    elif not divisions:
        divisions = ["ALL"]
    if only_divisions:
        # Keep only divisions the caller can vouch for. A hint that matches
        # nothing (brand-new season, nothing scraped yet) falls back to the
        # full walk rather than scraping nothing at all.
        picked = [d for d in divisions if d.strip().lower() in only_divisions]
        if picked:
            log.info(
                "Trimmed %d listed divisions down to %d known-active ones: %s",
                len(divisions), len(picked), picked,
            )
            divisions = picked
        else:
            log.info("Division hint matched nothing — walking every division")
    log.info("Standings divisions to scrape: %s", divisions)

    results = []
    for div in divisions:
        for gt in game_types:
            # Step 1: pick the division. This is the postback that populates
            # the tier dropdown for it, and the response already contains the
            # default tier's table.
            html = fetch_standings_page(
                session,
                viewstate,
                event_id=event_ids[gt],
                division=div,
                tier="ALL",
                season=season,
                game_type=gt,
            )
            throttle()
            # Follow the id the response hands back — but only within this
            # game type: a browser posts the hidden field of the page it is
            # looking at, and that field is this type's id.
            event_ids[gt] = extract_event_id(html) or event_ids[gt]
            raw_tier_options = extract_select_options(html, "ddlTier")
            tier_options = raw_tier_options or ["Tier 1"]
            # The tier this response's table is showing lives in the option
            # the dropdown marks selected (fallback: the first one, what a
            # browser would post). Since the November 2026 markup no row
            # declares a real tier of its own — the pipe identity carries the
            # "SL" placeholder — this context is where a row's tier comes from.
            default_tier = tier_label(extract_selected_option(html, "ddlTier"))
            if default_tier == tier_label("ALL"):
                # An "ALL" selection would mean every tier rendered at once —
                # it is not a tier a row can belong to.
                default_tier = ""
            default_rows = parse_standings_table(html, context_tier=default_tier)
            if not default_rows:
                # A response with no standings table is not this slice
                # speaking. Selecting a historical season turns the later
                # game-type answers into tableless pages whose tier dropdowns
                # describe another season (the 24-25 WS pass lists 25-26's
                # tiers); recording those as "what the site offers" would
                # retire rows the run never looked at — 24-25 U09 Tier 1 WS
                # is real — and its tier posts answer just as empty. The
                # merge carries the slice instead, the honest state of data
                # this run did not actually see.
                log.info(
                    "Standings %s %s %s: no table in the response — slice "
                    "carried, nothing recorded",
                    season, div, gt,
                )
                continue
            if listed_tiers is not None and raw_tier_options:
                # The dropdown is the site's own statement of which tiers have
                # tables for this (division, game type) — read only from a
                # response that actually rendered a table, per the guard above.
                # Remember it so the merge can retire rows for a tier the site
                # does not offer: a WS-only pod's fabricated FS rows used to
                # live forever, because a slice this run returns nothing for
                # is carried on.
                listed_tiers[(div, gt)] = {tier_label(t) for t in raw_tier_options}
            # Options are posted back exactly as the site lists them (ASP.NET
            # rejects an unlisted value); comparisons use their canonical
            # label so a "TIER 1" dropdown still matches "Tier 1" rows.
            wanted = (
                tier_options if tier == "ALL"
                else [t for t in tier_options if tier_label(t) == tier_label(tier)]
                or [tier]
            )

            counted = {}
            for raw in default_rows:
                raw_tier = tier_label(raw.get("tier"))
                if not raw_tier:
                    # Neither the row nor the response declares a tier —
                    # not recordable, and certainly not as "All".
                    continue
                # An explicit --tier run keeps only that tier; with tier=ALL
                # accept whatever the server chose to show for this division.
                if tier != "ALL" and raw_tier != tier_label(tier):
                    continue
                entry = normalize_standings(raw, season, div, raw_tier)
                entry["gameType"] = gt
                results.append(entry)
                counted[raw_tier] = counted.get(raw_tier, 0) + 1

            # Step 2: chain a tier selection for every tier that response did
            # not already hand us. Only that response's ViewState carries the
            # dropdown list the posted tier has to appear in — the page's own
            # still lists just the default division's first tier.
            chain = extract_viewstate(html)
            for t in wanted:
                if tier_label(t) in counted:
                    continue
                page = fetch_standings_page(
                    session,
                    chain,
                    event_id=event_ids[gt],
                    division=div,
                    tier=t,
                    season=season,
                    game_type=gt,
                    event_target="ddlTier",
                )
                chain = extract_viewstate(page)
                event_ids[gt] = extract_event_id(page) or event_ids[gt]
                kept = 0
                # Rows that declare nothing take the tier that was just
                # posted; a row declaring a *different* real tier is an
                # echoed table and is still dropped by the guard below.
                for raw in parse_standings_table(page, context_tier=tier_label(t)):
                    raw_tier = tier_label(raw.get("tier"))
                    # A tier the server does not recognise falls back to its
                    # own selection — never record that as the tier asked for.
                    if raw_tier and raw_tier != tier_label(t):
                        continue
                    entry = normalize_standings(raw, season, div, raw_tier or tier_label(t))
                    entry["gameType"] = gt
                    results.append(entry)
                    kept += 1
                counted[tier_label(t)] = kept
                throttle()
            log.info(
                "Standings %s %s %s (tiers %s): %s",
                season, div, gt, "/".join(wanted),
                ", ".join(f"{k}={v}" for k, v in sorted(counted.items())) or "no rows",
            )

    # One team appears once per tier and game type. A chained response can
    # echo the previous selection and a response can carry more than one
    # repeater table, so dedupe on identity rather than trust either.
    unique, seen = [], set()
    for entry in results:
        key = (
            entry.get("season"), entry.get("division"), entry.get("tier"),
            entry.get("gameType"), entry.get("teamId") or entry.get("name"),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(entry)
    if len(unique) != len(results):
        log.info("Dropped %d duplicate standings rows", len(results) - len(unique))

    log.info("Total standings entries scraped: %d", len(unique))
    return unique


def merge_by_division(existing_rows: list[dict], new_rows: list[dict]) -> list[dict]:
    """
    Keep rows for divisions this run did not scrape, replace the ones it did.

    A --division run has to be additive across runs. The snapshot is written
    wholesale, so without this a U15 scrape followed by the cron's U14 run the
    next morning would silently delete U15. Rows with no division are treated
    as belonging to the new run, since there is nothing to key them on.
    """
    if not new_rows:
        # This run produced nothing for this dataset (e.g. schedule-only) —
        # hold on to what is cached rather than blanking the snapshot.
        return existing_rows
    new_divisions = {r.get("division") for r in new_rows if r.get("division")}
    if not new_divisions:
        return new_rows
    carried = [r for r in existing_rows if r.get("division") not in new_divisions]
    if carried:
        log.info(
            "Carried forward %d rows from divisions not scraped this run: %s",
            len(carried),
            sorted({r.get("division") for r in carried if r.get("division")}),
        )
    return carried + new_rows


def merge_standings(
    existing_rows: list[dict],
    new_rows: list[dict],
    listed_tiers: Optional[dict[tuple[str, str], set[str]]] = None,
) -> list[dict]:
    """
    Keep rows for every (division, tier, game type) this run returned nothing for.

    Division-level merging is too coarse for standings: the site serves each
    tier and each game type as its own table, and one of them can come back
    with no table at all while the others are fine — 25-26 U14 Winter Season
    served six rows one night and nothing the next, during the new-season
    publishing. Replacing the division wholesale would delete rows the run
    never actually looked at, so a slice is only replaced when the run
    produced rows for it. A slice that legitimately empties stays stale until
    the season rolls over to a fresh snapshot — the same bargain the rest of
    the scraper makes: never turn a blank response into fact.

    Carrying such slices on is exactly wrong for one case, though: a tier the
    site does not offer for that game type at all. The 25-26 backfill left WS
    rows under FS labels in nine WS-only pods (U10 Tier 1, U17 Tier 1, … — no
    Fall games exist for them), and because their FS walk correctly returns
    nothing, the fabricated rows were carried forward run after run. When the
    caller passes listed_tiers — what each healthy division step's own tier
    dropdown declared for its (division, game type) — a carried row whose tier
    is not on that list is not "a table that came back empty": it is a table
    the site says does not exist, and it is dropped rather than kept.
    """
    if not new_rows:
        # This run produced no standings at all — hold on to what is cached
        # rather than blanking the file.
        return existing_rows

    def key_of(row):
        return (row.get("division"), row.get("tier"), row.get("gameType"))

    new_slices = {key_of(r) for r in new_rows}
    carried = []
    dropped = []
    for row in existing_rows:
        div, tier, gt = key_of(row)
        listed = listed_tiers.get((div, gt)) if listed_tiers else None
        if listed is not None and tier_label(tier) not in listed:
            dropped.append(row)
            continue
        if key_of(row) not in new_slices:
            carried.append(row)
    if dropped:
        log.info(
            "Dropped %d standings rows for tiers the site does not list for "
            "their (division, game type): %s",
            len(dropped),
            sorted({"/".join(str(p) for p in key_of(r)) for r in dropped}),
        )
    if carried:
        log.info(
            "Carried forward %d standings rows from slices this run returned "
            "nothing for: %s",
            len(carried),
            sorted({"/".join(str(p) for p in key_of(r)) for r in carried}),
        )
    return carried + new_rows


def write_output(
    games: list[dict],
    standings: list[dict],
    metadata: dict,
    season: str,
    dry_run: bool = False,
    write_schedule: bool = True,
    listed_standings_tiers: Optional[dict[tuple[str, str], set[str]]] = None,
):
    """Write normalized JSON to public/data/."""
    # tzinfo stripped so the stamp keeps its plain "…Z" shape (the app parses
    # it with new Date(), which rejects a trailing offset after a Z).
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat() + "Z"

    # Drop standings rows that came back without a team name — the site emits
    # placeholder rows like this before a season has real data in it.
    standings = [s for s in standings if (s.get("name") or "").strip()]

    schedule_payload = {
        "season": season,
        "scrapedAt": now,
        "gameCount": len(games),
        "games": games,
        "metadata": metadata,
    }

    standings_payload = {
        "season": season,
        "scrapedAt": now,
        "teamCount": len(standings),
        "standings": standings,
    }

    if dry_run:
        log.info("Dry run — would write %d games, %d standings entries%s",
                 len(games), len(standings),
                 "" if write_schedule else " (schedule skipped)")
        log.info("Sample game: %s", json.dumps(games[0], indent=2) if games else "none")
        log.info("Sample standing: %s", json.dumps(standings[0], indent=2) if standings else "none")
        return

    # Never let an empty scrape overwrite working data. This is what happens
    # when a new season exists in the dropdown but its schedule hasn't been
    # published yet, and when a scrape silently fails and returns no rows.
    if not games and not standings:
        log.warning(
            "SKIP: Season %s returned no usable data (0 games, 0 standings "
            "rows). The schedule is probably not published yet — leaving all "
            "existing files untouched.",
            season,
        )
        return

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    schedule_path = OUTPUT_DIR / "schedule.json"
    standings_path = OUTPUT_DIR / "standings.json"

    # Keep whatever the default files currently hold as a per-season snapshot
    # before we overwrite them, so completed seasons stay cached locally.
    preserve_existing_snapshots()

    season_schedule_path = OUTPUT_DIR / f"schedule-{season}.json"
    season_standings_path = OUTPUT_DIR / f"standings-{season}.json"

    # Cache this run is being measured against and merged into. Fall back to
    # the default file when it belongs to the same season (it may be newer than
    # a snapshot that has not been written yet).
    existing = read_json(season_schedule_path)
    if existing is None:
        fallback = read_json(schedule_path)
        if fallback and fallback.get("season") == season:
            existing = fallback
    existing_standings = read_json(season_standings_path)
    if existing_standings is None:
        fallback = read_json(standings_path)
        if fallback and fallback.get("season") == season:
            existing_standings = fallback
    existing_games = existing.get("games", []) if existing else []
    existing_standings_rows = existing_standings.get("standings", []) if existing_standings else []

    # Safety: don't overwrite good data with bad. Compare against the snapshot
    # for this same season, and only over divisions the new scrape covers, so a
    # single-division run is never measured against an all-divisions dataset.
    # A rejected schedule must not take standings down with it, so this drops
    # the schedule rather than bailing out of the whole write.
    if write_schedule and existing and existing.get("season") in (None, season):
        new_divisions = {g.get("division") for g in games if g.get("division")}
        comparable = [
            g for g in existing_games
            if not new_divisions or g.get("division") in new_divisions
        ]
        if comparable and len(games) < len(comparable) * 0.5:
            log.warning(
                "SKIP schedule: New scrape has %d games but cached %s has %d "
                "in divisions %s — possible scrape failure. Keeping the cached "
                "schedule and still writing standings.",
                len(games), season, len(comparable), sorted(new_divisions),
            )
            write_schedule = False

    # Merge instead of replace: this run owns only the divisions it scraped
    # and only the dataset it actually returned rows for. When the schedule
    # could not be fetched at all, every schedule file is left as-is rather
    # than recording an empty season as fact — the app reads the snapshot
    # ahead of the default file, so a wrong 0 here would be shown as truth.
    merged_games = existing_games
    if write_schedule:
        merged_games = merge_by_division(existing_games, games)
        schedule_payload["games"] = merged_games
        schedule_payload["gameCount"] = len(merged_games)
    # Standings merge per (division, tier, game type) rather than per
    # division — those are separate tables on the site, and one that comes
    # back empty must not erase the tables that did return rows. The tier
    # lists the walk saw retire rows for tiers the site does not offer.
    merged_standings = merge_standings(
        existing_standings_rows, standings, listed_standings_tiers
    )
    standings_payload["standings"] = merged_standings
    standings_payload["teamCount"] = len(merged_standings)

    # Write the per-season snapshots — these are the long-lived caches.
    if write_schedule:
        with open(season_schedule_path, "w", encoding="utf-8") as f:
            json.dump(schedule_payload, f, indent=2, ensure_ascii=False)
        log.info("Wrote %s (%d games)", season_schedule_path.name, len(merged_games))
    with open(season_standings_path, "w", encoding="utf-8") as f:
        json.dump(standings_payload, f, indent=2, ensure_ascii=False)
    log.info("Wrote %s (%d teams)", season_standings_path.name, len(merged_standings))

    # Mirror into the default files the app falls back to. Each file is guarded
    # separately so a partial scrape (games but no standings, or the other way
    # round) can't blank out half of what the site is already showing.
    is_current = season == current_season()

    if not write_schedule:
        log.info("Default schedule untouched: schedule page was unavailable this run")
    elif is_current or not schedule_path.exists():
        if merged_games:
            with open(schedule_path, "w", encoding="utf-8") as f:
                json.dump(schedule_payload, f, indent=2, ensure_ascii=False)
            log.info("Updated default schedule (%d games)", len(merged_games))
        else:
            log.warning("Default schedule untouched: new scrape has 0 games")
    else:
        log.info(
            "Season %s is not the current season (%s) — default schedule untouched",
            season, current_season(),
        )

    if is_current or not standings_path.exists():
        if merged_standings:
            with open(standings_path, "w", encoding="utf-8") as f:
                json.dump(standings_payload, f, indent=2, ensure_ascii=False)
            log.info("Updated default standings (%d teams)", len(merged_standings))
        else:
            log.warning("Default standings untouched: new scrape has 0 teams")
    else:
        log.info(
            "Season %s is not the current season (%s) — default standings untouched",
            season, current_season(),
        )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="NYHL Schedule & Standings Scraper")
    parser.add_argument("--season", default="current",
                        help="Season e.g. 25-26, or 'current' to auto-detect (default)")
    parser.add_argument("--division", default="ALL", help="Filter to division, e.g. U14")
    parser.add_argument("--tier", default="ALL", help="Filter to tier, e.g. Tier 2")
    parser.add_argument("--club", default="ALL", help="Filter to club name")
    parser.add_argument("--arena", default="ALL", help="Filter to arena")
    parser.add_argument("--team-id", default=None, help="Filter to one team by Agilex data-teamid")
    parser.add_argument("--schedule-only", action="store_true", help="Skip standings scrape")
    parser.add_argument("--standings-only", action="store_true", help="Skip schedule scrape")
    parser.add_argument("--dry-run", action="store_true", help="Parse but don't write files")
    parser.add_argument("--force", action="store_true",
                        help="Scrape even if the season is complete and already cached")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Resolve the season — "current" works it out from today's date.
    if args.season.strip().lower() in ("current", "auto", ""):
        season = current_season()
        log.info("Auto-detected current season: %s", season)
    else:
        season = args.season

    # Completed seasons are scraped once and then served from the local
    # snapshot, so we make zero requests to Agilex for them.
    if not args.force and season_is_complete(season):
        snapshot = OUTPUT_DIR / f"schedule-{season}.json"
        default = read_json(OUTPUT_DIR / "schedule.json")
        cached = snapshot.exists() or (default and default.get("season") == season)
        if cached:
            log.info(
                "Season %s ended %s — cached snapshot present. "
                "Skipping scrape (0 requests to Agilex). Use --force to re-scrape.",
                season, get_season_date_range(season)[1],
            )
            return
        log.info("Season %s has ended but no cached snapshot — scraping once.", season)

    session = create_session()

    # Step 1: GET initial page to harvest ViewState. A standings-only run
    # never posts to the schedule page, so fetching it would only burn the
    # retry budget against a degraded site before any standings work starts.
    # write_schedule is derived from this flag, so skipping here also leaves
    # every schedule file exactly as it is.
    if args.standings_only:
        log.info("Standings-only run — skipping the schedule page fetch.")
        schedule_ok = False
        viewstate = None
        filters = {}
    else:
        log.info("Fetching initial page for ViewState...")
        resp = request_with_retry(
            lambda: session.get(SCHEDULE_URL, timeout=60),
            label="schedule GET",
            healthy=has_full_viewstate,
            fatal=False,
        )
        schedule_ok = resp is not None
        viewstate = None
        filters = {}
        if schedule_ok:
            # DEBUG: dump initial GET response
            debug_path = Path(__file__).resolve().parent / "debug_get.html"
            debug_path.write_text(resp.text, encoding="utf-8")
            log.debug("DEBUG: wrote %s (%d bytes)", debug_path, len(resp.text))
            viewstate = extract_viewstate(resp.text)
            throttle()

            # Step 2: Discover available filters
            log.info("Discovering filter options...")
            filters = discover_filters(resp.text)
            log.info("Available divisions: %s", filters.get("divisions", []))
            log.info("Available tiers: %s", filters.get("tiers", []))
            log.info("Available clubs: %d options", len(filters.get("clubs", [])))
            log.info("Available arenas: %d options", len(filters.get("arenas", [])))
        else:
            log.warning(
                "Schedule page unavailable — standings will still be scraped, and "
                "every schedule file will be left exactly as it is rather than "
                "written as an empty season."
            )

    metadata = {
        "divisions": filters.get("divisions", []),
        "tiers": filters.get("tiers", []),
        "clubs": filters.get("clubs", []),
        "arenas": filters.get("arenas", []),
        "gameTypes": filters.get("gameTypes", []),
    }

    # The standings page doubles as the season list (the schedule page has no
    # ddlSeason), and scrape_standings starts from that same page. Fetch it
    # once here and hand it over; a schedule-only run never needs it. This
    # used to be a second, duplicated standings GET on every run.
    metadata["seasons"] = [season]
    standings_html = None
    if args.schedule_only:
        log.info("Schedule-only run — skipping the standings page fetch.")
    else:
        log.info("Fetching standings page (season list + scrape start)...")
        resolve_standings_event(session)
        try:
            bump_requests()
            standings_resp = session.get(STANDINGS_URL, timeout=60)
            standings_resp.raise_for_status()
            if has_full_viewstate(standings_resp.text):
                standings_html = standings_resp.text
                seasons = extract_select_options(standings_html, "ddlSeason")
                if seasons:
                    metadata["seasons"] = seasons
                    log.info("Available seasons: %s", seasons)
                else:
                    log.info("No seasons dropdown found, using: %s", season)
                throttle()
            else:
                log.warning("Degraded standings page — the scrape will refetch it")
        except Exception as e:
            log.warning(
                "Could not fetch the standings page now (%s) — the scrape will refetch it",
                e,
            )

    log.info("NYHL Scraper — season %s", season)

    games = []
    standings = []
    # Tier lists each healthy division step declared for its (division, game
    # type); the merge uses them to retire rows for tiers the site does not
    # offer. Filled by scrape_standings, empty for a schedule-only run.
    listed_tiers: dict[tuple[str, str], set[str]] = {}

    # Step 3: Scrape schedules
    if not args.standings_only and schedule_ok:
        games = scrape_schedules(
            session,
            viewstate,
            season=season,
            division=args.division,
            club=args.club,
            arena=args.arena,
            tier=args.tier,
        )

    # Step 4: Scrape standings — but only walk divisions the data on hand
    # vouches for. The standings dropdown lists every division the event has
    # (U07..U21, OTH) and probing the empties costs two or more POSTs each,
    # which is the largest request cost in the run. The schedule pass just
    # showed which divisions have games this season, and the cached files
    # cover any whose games are not published yet. scrape_standings falls
    # back to the full walk when this hint comes back empty.
    divisions_hint = None
    if args.division == "ALL":
        hint = {g.get("division", "").strip().lower() for g in games if g.get("division")}
        for kind in ("standings", "schedule"):
            for path in (OUTPUT_DIR / f"{kind}-{season}.json", OUTPUT_DIR / f"{kind}.json"):
                cached = read_json(path)
                if not cached or cached.get("season") != season:
                    continue
                rows = (
                    cached.get("standings", []) if kind == "standings"
                    else cached.get("games", [])
                )
                hint |= {r.get("division", "").strip().lower() for r in rows if r.get("division")}
        divisions_hint = hint or None
        if divisions_hint:
            log.info("Division hint from data on hand: %s", sorted(divisions_hint))
        else:
            log.info("No division hint yet — every division will be probed once")

    if not args.schedule_only:
        standings = scrape_standings(
            session,
            season=season,
            division=args.division,
            tier=args.tier,
            only_divisions=divisions_hint,
            initial_html=standings_html,
            listed_tiers=listed_tiers,
        )

    # Step 5: Collect and download team logos
    all_logo_codes = set()
    for game in games:
        all_logo_codes.add(game.get("awayTeam", {}).get("logo", ""))
        all_logo_codes.add(game.get("homeTeam", {}).get("logo", ""))
    for team in standings:
        all_logo_codes.add(team.get("logo", ""))
    all_logo_codes.discard("")  # remove empty strings

    if all_logo_codes:
        log.info("Found %d unique team logos to download", len(all_logo_codes))
        logo_mapping = download_logos(session, all_logo_codes, dry_run=args.dry_run)
        metadata["logos"] = logo_mapping
    else:
        log.info("No team logos found in scraped data")

    # Step 6: Write output
    write_output(games, standings, metadata, season,
                 dry_run=args.dry_run, write_schedule=schedule_ok,
                 listed_standings_tiers=listed_tiers)

    log.info("Done. — %d requests to Agilex this run", REQUEST_COUNT)


if __name__ == "__main__":
    main()
