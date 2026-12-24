\# Technical Findings \& Constraints



\## Purpose



Capture the technical discoveries made while investigating the existing NYHL Game Centre and Agilex SSP implementation.



This document records \*\*facts and constraints\*\*, not proposed product behaviour.



\---



\## 1. Existing NYHL Game Centre



\*\*NYHL Game Centre\*\*



https://nyhl.on.ca/game-centre/



The NYHL Game Centre embeds an Agilex SSP application using an iframe.



The NYHL experience is therefore primarily a presentation layer around the Agilex Hockey application.



\---



\## 2. Agilex SSP



The embedded application is an ASP.NET WebForms application hosted by Agilex.



Observed characteristics:



\* ASP.NET WebForms

\* IIS 8.5

\* Agilex/2023 server identification

\* Server-rendered HTML

\* WebForms postbacks

\* ViewState-based form state

\* No usable public REST API discovered

\* CORS is not enabled for cross-origin browser requests



Relevant Agilex schedule endpoint:



https://www.agilex.ca/SSP/Hockey/schedules.aspx?event=176



\---



\## 3. Event Identifiers



The Agilex JavaScript/event configuration exposes NYHL event identifiers.



Known identifiers:



| Function  | Event ID |

| --------- | -------: |

| Standings |      171 |

| Schedules |      176 |

| Playoffs  |      176 |



These IDs should be retained in the scraper configuration rather than hard-coded throughout application code.



\---



\## 4. API Investigation



A HAR/network investigation was performed.



Approximately 66 network entries were examined.



No conventional JSON REST API was found for schedules or standings.



Schedule requests are WebForms POST requests returning complete HTML pages.



Example behaviour:



```text

POST schedules.aspx?event=176

Content-Type: application/x-www-form-urlencoded

Response: text/html

```



The application therefore cannot simply consume a browser-friendly Agilex API.



\---



\## 5. CORS



Agilex does not provide the required `Access-Control-Allow-Origin` response header.



Therefore:



```text

Browser → Agilex

```



cannot be used as the application's primary data architecture.



The browser should not directly query Agilex.



Instead:



```text

Agilex

&#x20;  ↓

Server-side scraper

&#x20;  ↓

Normalized snapshot data

&#x20;  ↓

Static application

```



\---



\## 6. WebForms Scraping



The Agilex application can be replayed programmatically.



A GET request provides the required WebForms state, including:



\* `\_\_VIEWSTATE`

\* `\_\_VIEWSTATEGENERATOR`



Observed `\_\_VIEWSTATEGENERATOR`:



```text

EBDC8456

```



No meaningful `\_\_EVENTVALIDATION` requirement was observed.



The scraper can therefore:



1\. GET the page.

2\. Extract WebForms state.

3\. Submit the appropriate form values.

4\. Receive the rendered HTML.

5\. Parse the resulting tables.



\---



\## 7. Schedule Filters



The schedule form exposes the following fields:



\### Division



```text

ALL

U07

U08

...

U21

OTH

```



\### Tier



```text

ALL

Tier 1

Tier 2

Tier 3

Tier 4

Tier E

```



\### Game Type



```text

ALL

FS

```



\### Club



`ALL` plus approximately 60 clubs.



\### Arena



`ALL` plus approximately 24 arenas.



\### Date range



```text

dpFrom

dpTo

```



Dates are submitted using:



```text

dd-MMM-yyyy

```



\### WebForms event targets



Observed event targets include:



```text

ddlDiv

dpFrom

dpTo

ddlClub

ddlArena

ddlTier

ddlType

```



\---



\## 8. Schedule Data



The schedule table contains 13 columns:



1\. Date

2\. Time

3\. Away team

4\. Away team identifier/name field

5\. Score

6\. Home team

7\. Home team identifier/name field

8\. Division/category

9\. Division/tier

10\. Game type

11\. Arena

12\. Status

13\. Additional rendered/action information as applicable



The exact normalized schema should be defined independently of this HTML representation.



\---



\## 9. Team Identity



Team rows expose structured attributes including:



```text

data-teamid

data-season

data

```



The `data` attribute includes pipe-delimited information such as:



```text

||26-27|U07|SL

```



The application's canonical team identity should use the Agilex `data-teamid` rather than the displayed team name.



Reason:



\* Team names may change.

\* Display names may contain formatting differences.

\* The underlying identifier provides a more stable relationship between records.



The normalized model should preserve the Agilex identifiers while keeping the frontend independent of the Agilex HTML structure.



\---



\## 10. Standings



The standings page also uses server-rendered HTML.



Known endpoint:



```text

Standings.aspx

```



Standings expose 16 columns.



Observed statistical fields include:



\* GP

\* W

\* L

\* T

\* Points

\* Win %

\* Goals For Average

\* Goals Against Average

\* Home record

\* Away record

\* Last 10

\* Streak

\* PIM



Historical season selection is also available.



Observed seasons extend back to at least:



```text

2022–23

```



Exact field mapping should be captured in the normalized standings schema once populated production rows have been parsed.



\---



\## 11. Data Architecture



The application should not expose Agilex directly to the browser.



Recommended architecture:



```text

&#x20;            Agilex SSP

&#x20;                │

&#x20;                ▼

&#x20;       Scheduled Scraper

&#x20;                │

&#x20;                ▼

&#x20;      Raw Agilex Capture

&#x20;                │

&#x20;                ▼

&#x20;      Normalized JSON Data

&#x20;                │

&#x20;                ▼

&#x20;         React / PWA

&#x20;                │

&#x20;                ▼

&#x20;         GitHub Pages

```



The scraper is a data-ingestion concern.



The frontend should consume a stable, application-owned data model.



\---



\## 12. Snapshot Strategy



The initial implementation should use scheduled snapshots rather than a live proxy.



Recommended flow:



```text

GitHub Actions

&#x20;     ↓

Run scraper

&#x20;     ↓

Validate data

&#x20;     ↓

Write normalized JSON

&#x20;     ↓

Commit changes

&#x20;     ↓

Build application

&#x20;     ↓

Deploy GitHub Pages

```



Benefits:



\* No browser CORS problem.

\* No runtime dependency on Agilex.

\* Very low load on the league's existing infrastructure.

\* Fast frontend.

\* Static hosting is sufficient.

\* Last known good data can remain available if Agilex is temporarily unavailable.

\* No application database is required for v1.



\---



\## 13. Scraping Behaviour



The scraper should be conservative.



Requirements:



\* Use a descriptive User-Agent containing a real contact address.

\* Throttle requests.

\* Target approximately 2 seconds between requests.

\* Avoid unnecessary repeated requests.

\* Cache/reuse data where possible.

\* Validate results before replacing the existing snapshot.

\* Preserve the previous valid snapshot if scraping fails.



A whole-season scrape is expected to require only a relatively small number of requests.



\---



\## 14. Frontend Storage



The application does not require user accounts for the initial product.



User-specific preferences can be stored locally in the browser.



Candidate local state:



\* Saved teams

\* Active team

\* Season

\* Division

\* Tier

\* Club

\* Arena

\* Game type

\* Date range

\* View preference

\* Sort preference

\* Last visited page



Possible implementation:



```text

localStorage

```



or IndexedDB if the state becomes more complex.



\---



\## 15. Separation of Concerns



The system should have three distinct models:



\### Agilex source model



Represents the scraped HTML/source structure.



\### Normalized application model



Represents NYHL hockey data in a stable application-specific format.



\### User preference model



Represents the user's saved teams and browsing preferences.



These models should not be tightly coupled.



\---



\## 16. Future Backend



A conventional application backend/database is \*\*not required for v1\*\*.



A backend may become useful later for:



\* User accounts

\* Cross-device synchronization

\* Push notifications

\* User-submitted corrections

\* Analytics

\* Community features



These are explicitly outside the initial architecture.



\---



\## 17. Core Technical Principle



> Agilex is the source of truth for league data, but the frontend must never depend directly on Agilex's HTML or runtime availability.



The application owns the normalized data contract between the scraper and the frontend.

---

## 18. Scraper Implementation Findings (Live Testing)

The following were discovered by building and running the scraper against the live Agilex site.

---

### 18.1 POST URL Must Include Query String

The form action on `schedules.aspx` is `./schedules.aspx?event=176` (with the query string). The POST request must include the query string — omitting it returns:

```html
<div style='...'>The requested URL is invalid.</div>
```

This applies to both endpoints:

| Endpoint | Correct POST URL |
|----------|-----------------|
| Schedule | `schedules.aspx?event=176` |
| Standings | `Standings.aspx?event=171` |

---

### 18.2 Standings Page Has Its Own ViewState

The standings page returns a **different** `__VIEWSTATEGENERATOR` than the schedule page. Observed values:

| Page | `__VIEWSTATEGENERATOR` |
|------|----------------------|
| schedules.aspx | `EBDC8456` |
| Standings.aspx | `7A997BE5` |

The scraper must GET each page independently to harvest its ViewState. Do not share ViewState between endpoints.

---

### 18.3 Standings `lbEventID` Is 185, Not 171

The JavaScript `event.js` exposes `Standings: 171` as the event ID. However, the standings page's hidden form field `lbEventID` actually contains `185`. The `171` value is the navigation/routing ID, while `185` is the value the form expects to be posted back.

Additionally, the standings form includes a hidden `lbGameType` field with value `FS`.

---

### 18.4 Actual Schedule Table Column Layout

The schedule table (`sche_repeater`) has **12 columns**, not 13. The column layout differs significantly from the initial assumption:

| Index | Header | Content | Notes |
|-------|--------|---------|-------|
| 0 | Date | `26-Oct-2025 Sun` | `data` attribute contains ISO date: `2025-10-26` |
| 1 | Time | `4:50 PM` | 12-hour format |
| 2 | Away (logo) | `<img>` | `data-alt='XX'` has team code |
| 3 | Away (team) | `<a>` link | Team name as link text |
| 4 | Score | `2 : 1` | Spaces around colon. Empty if no score yet |
| 5 | Home (logo) | `<img>` | `data-alt='XX'` has team code |
| 6 | Home (team) | `<a>` link | Team name as link text |
| 7 | Div/Cat | `U14 / Tier 3` | **Combined** in one column |
| 8 | Type | `FS` | Game type |
| 9 | Arena | `Heron Park 1` | |
| 10 | Status | (often empty) | Empty for completed games |
| 11 | Extra | LiveBarn link or empty | `<a>` with stream URL |

Key differences from original assumptions:

- Division and tier are **combined** in column 7 as `U14 / Tier 3` — must be split on ` / `
- Score format is `2 : 1` (with spaces), not `2-1`
- The `data` attribute on column 0's `<td>` provides a clean ISO date (`2025-10-26`)
- Team links do **not** have `data-teamid` attributes on the schedule page
- There is no separate `<tbody>` — `<tr>` elements are direct children of `<table>`

---

### 18.5 Actual Standings Table Column Layout

The standings table (`st_tblRepeater`) has **16 columns**:

| Index | Header | Content | Notes |
|-------|--------|---------|-------|
| 0 | (logo) | `<img>` | `data` attribute: `3250\|TEAM\|25-26\|U14\|SL` |
| 1 | Team | Team name | `data` attr has name. `<a>` has `data-teamid` and `data="id\|NAME\|SEASON\|DIV\|TIER"` |
| 2 | GP | `10` | Games played |
| 3 | W-L-T | `9-0-1` | **Combined** record — must split on `-` |
| 4 | PTS | `19` | Points |
| 5 | WIN% | `.950` | |
| 6 | GFA | `4.20` | Goals for average |
| 7 | GAA | `2.00` | Goals against average |
| 8 | GF | `42` | Goals for (total) |
| 9 | GA | `20` | Goals against (total) |
| 10 | GF/GA | `0.68` | Ratio |
| 11 | Home | `4-0-1` | Home record |
| 12 | Away | `5-0-0` | Away record |
| 13 | P10 | `9-0-1` | Past 10 games |
| 14 | Streak | `Won 7` | |
| 15 | PIM | `40` | Penalty minutes |

Key differences from original assumptions:

- W-L-T is **combined** in one column, not three separate columns
- Team identity is in the pipe-delimited `data` attribute on the `<a>` tag: `3250|TEAM NAME|25-26|U14|Tier 1`
- The tier value in the logo's `data` attribute (e.g., `SL`) may differ from the tier in the team link's `data` attribute (e.g., `Tier 1`). Use the link's value.

---

### 18.6 Standings Tier Dropdown Loads Dynamically

The tier dropdown (`ddlTier`) on the standings page is **empty** in the initial page load. Tiers are populated dynamically after a division is selected via postback. The scraper must first POST with `__EVENTTARGET=ddlDiv` to trigger the tier population, then POST again with the desired tier.

For the initial implementation, posting `ddlTier=ALL` after setting the division works to retrieve all tiers.

---

### 18.7 Date Parsing

Schedule dates are available in two formats from the HTML:

1. **Display text**: `26-Oct-2025 Sun` (on the `<td>` text content)
2. **ISO attribute**: `2025-10-26` (on the `data` attribute of the `<td>`)

The `data` attribute is preferred as it avoids parsing ambiguity.

Times are in 12-hour format (`4:50 PM`) and should be converted to 24-hour (`16:50`) for the normalized schema.

---

### 18.8 Score Parsing

Scores are formatted as `2 : 1` (with spaces around the colon). The normalized schema uses:

```json
{
  "score": { "away": 2, "home": 1 }
}
```

Note: The first number is the **away** team score, the second is **home** — matching the column layout (away column is left of the score, home is right).

---

### 18.9 Status Handling

The status column (index 10) is often **empty** for completed games. The scraper should infer status:

- If a score is present → `"final"`
- If status text contains `cancelled`/`canceled` → `"cancelled"`
- If status text contains `postponed`/`ppd` → `"postponed"`
- Otherwise → `"scheduled"`

---

### 18.10 Session and Cookie Handling

The `requests.Session()` object automatically handles cookies across requests. No explicit cookie management is needed. The ViewState from the initial GET request is valid for subsequent POST requests within the same session.

---

### 18.11 Rate Limiting

Observed response times during testing:

- Initial GET: ~200ms
- POST with data: ~1-3s (depends on date range and data volume)

A 2-second throttle between requests is conservative and appropriate. The full season scrape (8 chunks) completes in approximately 20 seconds.

---

### 18.12 Standings Request Requires Division Selection

If the standings page is requested without specifying a division, it defaults to **U07** (the first division in the list), which typically has no data. The scraper must always specify a division.

When scraping all standings, use `ddlDiv=ALL` — however, this may return a very large result set. Consider scraping division-by-division for better control and error isolation.

---

## 19. Operational & Architecture Updates (Oct–Dec 2026)

### 19.1 Dynamic Standings Event ID Resolution

Agilex/NYHL recreates the standings event ID between seasons and during mid-season rebuilds (observed sequence: `162 → 171 → 185 → 189`). On 2026-10-05, the pinned ID `171` began returning pages with no standings table at all.

The scraper now calls `resolve_standings_event()` against `https://www.agilex.ca/SSP/Hockey/Event.js` before walking standings, keeping `171` only as a fallback. Covered by `tests/nyhl_eventid_test.py`.

### 19.2 Late-November 2026 `SL` Placeholder Tier Redesign

In late November 2026, a source redesign put the placeholder `SL` in every standings row's tier slot, causing fresh tables to be filed under a bogus `Sl` tier while real `Tier N` slices remained frozen.

Fix (`c6c2672`): the parser reads the tier from the **response context** (selected `ddlTier` option / requested tier) rather than trusting the row placeholder, while preserving the echo guard. Covered by `tests/fixtures/standings_u15_ws_tier3_20261201.html`.

### 19.3 December 11–15, 2026 WS/FS Outage & CI Gate Fix

* **Upstream**: While setting up Winter Season (WS) on event `185`, Agilex served Fall Season (FS) tables in response to WS requests for ~4 days (241 of 246 WS rows were copies of FS records). By Dec 15, the site moved to event `189`, which serves both game types correctly.
* **CI gate bug**: In `.github/workflows/scrape.yml`, the `tests` job checked out `needs.scrape.outputs.sha` but was missing `needs: [scrape]`, so it ran in parallel with the scrape and judged the *previous* snapshot while `build` shipped the *fresh* one.
* **Fix** (`5a7f93b`): Added `needs: [scrape]` to the `tests` job so `nyhl_fullcheck.py` and unit tests always gate the exact commit produced by that scrape.

### 19.4 Page-Health Predicates & Safe Merging

Agilex degrades with HTTP 200 in two ways:
1. A ~253-byte `"The requested URL is invalid."` stub.
2. A full-size page whose `__VIEWSTATE` collapsed to a few hundred bytes.

`scraper/nyhl_scrape.py` guards against both (tested in `tests/nyhl_health_test.py`). Slice merging (`tests/nyhl_merge_test.py`) replaces walked slices wholesale, retires stale tiers omitted by `listed_tiers`, preserves un-walked slices, and uses shrink/empty-run guards before overwriting snapshots.

### 19.5 Polite Scraping Policy

`www.agilex.ca/robots.txt` returned 404 (checked 2026-09-26). The scraper identifies itself with:

```text
NYHL-GameCentre/1.0 (+https://github.com/mdicesare/nyhl-game-centre; polite scraper, 2s between requests) python-requests
```

It waits `2.0s` (`THROTTLE_SECONDS`) between requests, honours `Retry-After`, and prints total request count at the end of each run.

### 19.6 Scheduled Scrape Cadence (`.github/workflows/scrape.yml`)

Seven daily runs in UTC (pinned for EST; ~1 hour later during EDT):

| UTC | EST | Mode | Purpose |
| --- | --- | --- | --- |
| `01:00` | 8 PM | `full` | First evening wave into standings |
| `03:00` | 10 PM | `full` | Middle evening waves |
| `05:00` | midnight | `full` | Late tail sweep |
| `14:00` | 9 AM | `full` | Morning refresh + standings catch-up |
| `17:00` | noon | `schedule` | Schedule-only (~9 requests) |
| `20:00` | 3 PM | `schedule` | Schedule-only (~9 requests) |
| `23:00` | 6 PM | `schedule` | Pre-evening schedule-only (~9 requests) |

Manual `workflow_dispatch` runs accept `season`, `division`, and `mode`, and upload `scraper/debug_*.html` as a `source-dump` artifact for diagnosing upstream HTML changes.

### 19.7 PWA Updates, Caching & GitHub Pages Routing

* **Data JSONs are NOT precached**: Workbox uses `globIgnores: ['**/data/*.json']` and a `NetworkFirst` runtime cache (`nyhl-data`, 5 s timeout, `cache: 'no-cache'`, 24 h max age) so fresh snapshots appear when online while staying offline-capable.
* **Service worker updates (`src/lib/pwa.js`)**: Custom registration passes `updateViaCache: 'none'`, triggers `reg.update()` on `visibilitychange` and hourly, and reloads once on `controllerchange` (after initial install).
* **Previous assets & boot watchdog**: `scripts/keep-previous-assets.sh` carries forward the previous deployment's assets during deploys, and an inline watchdog in `index.html` detects missing bundles or thrown boot errors and auto-heals once.
* **SPA deep-link shim**: `public/404.html` saves unknown `/nyhl-game-centre/...` paths in `sessionStorage` and redirects to the app root, where `index.html` restores the URL before React Router mounts.

### 19.8 Analytics & Security Hardening

* **Analytics (`src/lib/analytics.js`)**: Anonymous page-view counting via GoatCounter (`nyhlcustom.goatcounter.com`), injected only on the production hostname (`mdicesare.github.io`), sending pathname only (`no_onload: true`).
* **Security**: Pinned scraper dependencies (`scraper/requirements.txt`), gated LiveBarn `href` validation, and `workflow_dispatch` inputs passed via environment variables (`env:`) rather than interpolated into shell scripts. Both GitHub Actions workflows use the built-in `GITHUB_TOKEN` (no personal access token required).

### 19.9 Known Upstream Source Quirks

The following mismatches are confirmed Agilex/NYHL source behaviour rather than scraper bugs:
* **Mid-season tier promotions**: Standings can re-attribute a moved team's earlier games into its new tier while the schedule retains the original tier listing.
* **Casing differences**: Minor club/team casing variations between schedule and standings feeds (e.g., `Vaughan JCC` vs `Vaughan Jcc`).
* **Standings-only games**: Rarely, the standings table counts a game that the schedule page never lists.

### 19.10 CI Testing & Failure Notifications

* Every push to `main` (`deploy.yml`) and every scrape (`scrape.yml`) runs:
  * `python tests/nyhl_merge_test.py`
  * `python tests/nyhl_health_test.py`
  * `python tests/nyhl_eventid_test.py`
  * `python tests/nyhl_fullcheck.py`
* On scrape failure, `scrape.yml` keeps `continue-on-error: true` on the `scrape` job so `tests`, `build`, and `deploy` continue serving the last known good snapshot. A separate `notify-on-scrape-failure` job checks `needs.scrape.outputs.scrape_outcome == 'failure'` and exits `1`, turning the overall workflow run red so GitHub sends its built-in failure email.



