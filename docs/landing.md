# Landing / First Visit

## Purpose

Define the initial experience for a user who has not yet configured any teams.

The experience should make the application immediately understandable while avoiding account creation or unnecessary setup.

---

## Product Positioning

The application is a modern companion to the NYHL Game Centre.

It does **not** attempt to replace TeamSnap or team-management functionality.

Primary value:

* Easier schedule browsing
* Easier standings browsing
* Better mobile experience (installable PWA with dark/light mode)
* Persistent team context
* Remembered preferences
* Direct LiveBarn watch links when provided by the source

Core product statement:

> A better way to follow your NYHL teams.

---

## First Visit

When no saved teams exist, display the landing/setup experience.

### Header

```text
🏒 NYHL Game Centre
```

### Supporting message

```text
A better way to follow your NYHL teams.

Schedules · Standings · Results
```

---

## Primary Action

Display:

```text
Find your team
```

The user should be guided through team selection progressively.

---

## Team Selection

Selection order:

```text
Season
   ↓
Division
   ↓
Tier
   ↓
Team
```

Example:

```text
Season
2026–27

Division
U14

Tier
Tier 2

Team
Vaughan Rangers
```

Each subsequent selection should be narrowed based on previous selections. Tiers are strictly scoped to the chosen division so impossible combinations are not offered.

Supported seasons currently come from committed snapshots: `2026–27` (default), `2025–26`, and `2024–25`.

Do not present a single giant dropdown containing every team in the league.

---

## Add Team

After selecting a team:

```text
Add team
```

The selected team is saved locally.

Example confirmation:

```text
You're following:

🏒 U14 Vaughan Rangers
```

---

## Multiple Teams

After adding a team, provide:

```text
Add another team
```

The user may follow multiple teams.

There should be no artificial low limit on the number of saved teams.

The home screen may prioritize only the most relevant 2–3 teams.

---

## Search Alternative

Provide an alternative for users who do not know the exact division/tier:

```text
Can't find your team?
Search teams
```

Example:

```text
Search:
Vaughan Rangers
```

Results should distinguish teams where necessary:

```text
Vaughan Rangers
U14 · Tier 2

Vaughan Rangers
U16 · Tier 1
```

---

## Continue

Once the user has at least one saved team:

```text
Continue →
```

The user is taken to Home.

---

## Explore Without Setup

The user must be able to browse the application without selecting a team.

Provide:

```text
Explore NYHL
```

This opens league-wide Schedule / Standings functionality.

Team selection should enhance the experience, not be a mandatory gate.

---

## Returning Users

If saved teams already exist, the landing/setup screen should not be shown by default.

The user should go directly to:

```text
Home / My Teams
```

Their previous selections should be restored automatically.

No login should be required.

---

## Persistence

Saved teams and preferences are stored locally in the browser (`localStorage` under `nyhl-preferences`).

Each saved team is keyed by season, division, tier, and team name (`teamId`), so the same team name can be followed across multiple seasons or age groups without collision. Teams saved before `season` was added are automatically stamped with the current season on load.

Users can remove saved teams or clear all local data from the **Teams** tab (`/settings`).

A user should not repeatedly have to select:

```text
Division → Tier → Team
```

after the initial setup.

---

## UX Principle

> Never make the user tell us something twice.

If the application already knows the user's team context, use it.

The user can explicitly switch context when desired.

---

## Non-Goals

The landing experience must not introduce:

* Team management
* Team registration
* Parent communication
* Messaging
* Payments
* Roster management
* Attendance
* TeamSnap replacement functionality

These remain outside the scope of the application.

---

## Implementation Notes (Current App)

* Route: `/` (`src/pages/Landing.jsx`) using the shared `TeamFinder` component (`src/components/TeamFinder.jsx`).
* Returning users with at least one saved team are routed directly to `/home`.
* The shared footer (`Updated … ⟳ Refresh` + source credit) appears at the bottom of Landing and all app routes.
* Deep links and page refreshes are handled on GitHub Pages via `public/404.html` and the inline restore script in `index.html`.
