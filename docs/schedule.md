# Schedule

## Purpose

Provide a significantly better way to browse NYHL games than the existing Game Centre experience.

The schedule must support both:

1. Following a specific team.
2. Exploring the league broadly.

The experience should retain context and filters so users do not repeatedly configure the same information.

---

## Core Principle

> The schedule remembers how you use it.

If a user is viewing:

```text
U14
Tier 2
Vaughan Rangers
```

and moves between Schedule and Standings, that context should remain available.

The user should never need to repeatedly select the same division, tier, game type, team, or sort preference.

---

# 1. Team Context

When entering Schedule from a team context, display the active team prominently.

Example:

```text
U14 Vaughan Rangers
Schedule
```

Provide an obvious team switcher:

```text
U14 Vaughan Rangers ▾
```

Selecting it allows the user to switch between saved teams.

The active team should not be confused with the user's saved teams.

---

# 2. League-Wide Schedule

Users must also be able to browse all games.

Example:

```text
All NYHL Games
```

This is a separate browsing mode from a specific team schedule.

The user should be able to switch between:

```text
My Team
All Games
```

without losing their saved team.

---

# 3. Schedule Views

The primary schedule should use a chronological list.

Recommended grouping:

```text
SEPTEMBER 2026

Sat Sep 19

4:20 PM
Vaughan Rangers
vs
Toronto Aeros

Al Palladini Arena
```

Games should be grouped by month.

Possible future alternative:

* Calendar view

Calendar view is not required for v1.

---

# 4. Game Card

Each game should expose the information users actually care about.

### Required

* Date
* Time
* Home team
* Away team
* Opponent
* Arena
* Game status

### When available

* Score
* Final/result status
* Division
* Tier
* Game type

Example:

```text
SAT SEP 26 · 4:20 PM

Vaughan Rangers
vs
Toronto Aeros

Al Palladini Arena
```

Completed:

```text
SAT SEP 19 · 4:20 PM

Vaughan Rangers   4
Toronto Aeros     2

Al Palladini Arena
FINAL
```

---

# 5. Upcoming / Completed

Provide a simple filter or segmented control:

```text
All
Upcoming
Completed
```

Default behaviour when inside a team context should favour upcoming games.

League-wide browsing may default to All.

The user's preference can be remembered.

---

# 6. Date Navigation

Users should be able to move through the schedule chronologically.

Provide:

```text
‹ Previous
Today
Next ›
```

where useful.

The schedule should avoid forcing users to select an exact date range for normal browsing.

A date-range filter can remain available for advanced filtering.

---

# 7. Filters

Provide a filter control rather than displaying a large wall of dropdowns.

Example:

```text
Filters
```

Opening it exposes:

* Season
* Division
* Tier
* Team / Club
* Arena
* Game Type
* Date range

---

# 8. Smart Filtering

Filters should narrow one another where possible.

Example:

```text
Division
U14
```

should narrow the available tiers/teams to relevant U14 values.

Selecting:

```text
Tier 2
```

should narrow teams accordingly.

The application should avoid presenting impossible combinations.

---

# 9. Team Filter

The team filter should support:

* Saved teams
* Search
* League teams

Example:

```text
Teams

My Teams
✓ Vaughan Rangers

Other Teams
Toronto Aeros
Markham...
```

This provides a fast path for users who primarily follow their own teams.

---

# 10. Filter Persistence

Filters should persist during navigation.

Example:

```text
Schedule
  U14 / Tier 2 / Vaughan Rangers

→ Standings

→ Schedule
  U14 / Tier 2 / Vaughan Rangers
```

The user should return to the same schedule context.

Filters should also persist between sessions where appropriate.

---

# 11. Active Filter Indicator

When filters are active, make that visible.

Example:

```text
Schedule
U14 · Tier 2 · Vaughan Rangers

Filters (3)
```

Do not make the user open a filter drawer to understand why the displayed results are limited.

---

# 12. Reset

Provide:

```text
Clear filters
```

This should restore the league-wide default state.

Clearing filters must not delete saved teams.

---

# 13. Empty Results

If no games match the current criteria:

```text
No games found

Try changing your filters or date range.
```

Provide:

```text
Clear filters
```

where appropriate.

---

# 14. Game Details

A game can be selected to view additional information.

Potential details:

* Full date/time
* Home/away
* Score
* Arena
* Division
* Tier
* Game type
* Status

Additional functionality should only be added if supported by reliable source data.

---

# 15. Mobile UX

On mobile, schedule cards should be compact and highly scannable.

Recommended hierarchy:

```text
Date / Time
Home vs Away
Arena
Status / Score
```

Avoid displaying every available Agilex field by default.

Advanced information can be accessed through game details.

---

# 16. Desktop UX

Desktop may use a denser list/table presentation.

However, the same information hierarchy should apply.

The desktop experience should not become a separate product.

---

# 17. Performance

Schedule browsing should operate entirely against the application's normalized snapshot data.

The browser must not make runtime requests to Agilex.

Filtering and sorting should happen client-side.

---

# 18. Data Freshness

The UI should not imply that schedule information is real-time unless the underlying snapshot supports that guarantee.

If useful, display a subtle data timestamp:

```text
Updated Sep 19, 2026 · 7:15 AM
```

This is especially useful when the source schedule can change.

---

# 19. Non-Goals

Schedule does not provide:

* TeamSnap synchronization
* Team management
* Attendance
* Parent communication
* Roster management
* Game registration
* Calendar ownership

The schedule is an information-browsing experience.

---

# Implementation Notes (Current App)

* **Browse vs. Pin**:
  * While browsing normally, the active saved team **highlights** its games in the competition list instead of hiding other teams.
  * Clicking a team link from a Home card or Standings row opens `/schedule?team=…&division=…&tier=…&season=…`, which **pins** the list to that team inside its division/tier with a removable chip.
* **Quick Team Filter**: A horizontal scrollable **My teams** chip bar (`TeamQuickFilter.jsx`) sits below the filters on both Schedule and Standings for one-tap return to any saved team. Duplicate team names across seasons display their season suffix (e.g., `· 25-26`). The highlighted chip replaces the older redundant `"Showing X's games"` pill.
* **Competition Gating**: Unless a team is explicitly pinned, both **Division** and **Tier** must be chosen before games render, preventing meaningless league-wide stacks.
* **Game Type Filter & Badges**: A game-type select (`FS` Fall Season, `WS` Winter Season, `PO` Playoff Round Robin, `PB` Playoff Elimination) only offers types present in the selected division/tier. Every game row carries a type badge.
* **Sort Order**: A remembered toggle (`scheduleSort` in `nyhl-preferences`: `asc` oldest-first / `desc` newest-first) lets users flip the chronological order of the schedule/results list.
* **Game Detail Overlay**: Tapping a game opens `GameDetail.jsx` (drag-to-dismiss bottom sheet) with full date/time, scores, arena, division/tier, game type, status, and a validated **LiveBarn Watch** link when the source supplies one.
* **Freshness Stamp**: Displayed once in the shared footer (`Updated … ⟳ Refresh`).
