# Home / My Teams

## Purpose

Define the primary home experience after a user has configured one or more teams.

The home screen should answer:

1. What teams am I following?
2. When is the next game?
3. How is the team doing?
4. What happened most recently?
5. Where can I go next?

---

## Header

Display:

```text
🏒 NYHL
```

Show the current season:

```text
2026–27
```

Provide access to settings/preferences.

---

## Primary Section

```text
My Teams
```

Display the user's saved teams.

The home screen should prioritize the 2–3 most relevant teams rather than becoming a complete league dashboard.

If additional teams exist:

```text
+ 2 more teams
```

or:

```text
View all teams
```

---

## Team Card

Each team card represents one saved team.

Example:

```text
🏒 Jake · U14
Vaughan Rangers

NEXT GAME
Sat Sep 26 · 4:20 PM

Vaughan Rangers
vs
Toronto Aeros

Al Palladini Arena

2nd · 12 pts
6–2–0 · +12

Last result
Vaughan Rangers 4–2 Markham
```

---

## Team Card Information

A team card should contain, where data is available:

### Identity

* User-defined label/name, if provided
* Division
* Team name

Example:

```text
Jake · U14
Vaughan Rangers
```

### Next game

Prioritize:

* Date
* Time
* Home/away
* Opponent
* Arena

The next game should be the dominant piece of information.

### Standings summary

Show a compact summary:

* Position
* Points
* Record
* Goal differential

Example:

```text
2nd · 12 pts
6–2–0 · +12
```

### Recent result

Show the most recent completed game when available.

Example:

```text
Last result
Vaughan Rangers 4–2 Markham
```

---

## Team Context

Selecting a team card opens that team's context.

The team becomes the active context for the subsequent experience.

Example:

```text
U14 Vaughan Rangers
```

The team context should provide navigation to:

```text
Overview
Schedule
Standings
```

---

## Context Persistence

Once a team is selected, subsequent screens should retain that context.

Example:

```text
Home
  ↓
U14 Vaughan Rangers
  ↓
Schedule
  ↓
Standings
  ↓
Schedule
```

The user should remain within the Vaughan Rangers context.

Switching to another team must be an explicit action.

---

## Saved Team vs Active Team

These are separate concepts.

### Saved teams

Teams the user follows.

### Active team

The team currently being explored.

Exploring another team must not remove or replace the user's saved teams.

---

## Quick Access

Home should provide simple league-wide navigation.

Recommended actions:

```text
📅 All games
📊 All standings
```

These allow the user to leave their personal team context and explore the league.

---

## Navigation

Bottom tab bar (mobile-first, shared across main routes):

```text
Home (/home)
Schedule (/schedule)
Standings (/standings)
Teams (/settings)
```

The top header displays the NYHL logo link and, when an active team is set, the active team name so context stays visible between pages.

The **Teams** tab (`/settings`) manages saved teams (including labelled **Remove** with confirmation and **+ Add another team**), Appearance (light/dark mode toggle), About info (including current refresh cadence and anonymous GoatCounter analytics notice), and **Clear All Data**.

---

## Mobile Behaviour

The application should be designed as a mobile-first application.

The home screen must not simply be a desktop dashboard compressed onto a phone.

Team cards should remain readable and scannable.

Important information hierarchy:

```text
Team
↓
Next game
↓
Opponent / arena
↓
Standing position / record
↓
Recent result
```

---

## Empty / Missing Data

The UI must gracefully handle missing data.

Examples:

If no upcoming game exists:

```text
No upcoming games scheduled
```

If standings are unavailable:

```text
Standings unavailable
```

If there is no previous result:

Do not display an empty result section.

---

## Home Screen Principle

> Home is an overview, not the entire league.

The screen should give users enough information to know what matters next and provide clear paths into Schedule and Standings without duplicating those full experiences.

---

## Non-Goals

Home does not provide:

* Team management
* Roster editing
* Parent communication
* Attendance
* Team registration
* Chat
* Payments
* TeamSnap functionality

The application remains a league-following and information-browsing companion.

---

## Implementation Notes (Current App)

* Displays up to **3** saved team cards; additional saved teams link to `/settings` (`+ N more teams`).
* Each card shows the team logo (plus subtle watermark), an **Active** badge on the active team, division · tier (or season fallback), clickable standings record block, next game block, and last result block.
* Tapping anywhere on a card sets that team as active.
* Tapping the **standings record** navigates to `/standings?season=…&division=…&tier=…&gameType=…` so the table opens on the exact competition the card displayed.
* Tapping the **next game** or **last result** opens the shared drag-to-dismiss `GameDetail` bottom sheet (`src/components/GameDetail.jsx`), including the **Watch** link to LiveBarn when available.
* The **Schedule** button on a card links to `/schedule?team=…&division=…&tier=…&season=…`, pinning that team inside its own competition.
* Data freshness is rendered once in the shared footer (`Updated … ⟳ Refresh`), which re-reads snapshot JSON and checks for a pending service worker update (it does not trigger a remote scrape).
