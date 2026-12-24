# Standings

## Purpose

Provide a clear, modern standings experience using the information available from the NYHL/Agilex source.

The experience should be substantially easier to scan than the existing table while retaining useful hockey statistics.

---

# 1. Context

Standings can be entered from:

* Home
* Main navigation
* Team context
* League exploration

When entered from a team context, retain that context.

Example:

```text
U14 Vaughan Rangers
Standings
```

The user's team should be visually identifiable.

---

# 2. Competition Context

The top of the standings should clearly identify:

```text
2026–27
U14 · Tier 2
```

If applicable, also display:

* Division
* Tier
* Game type
* Relevant grouping

The user should never have to infer which standings they are viewing.

---

# 3. Standings Table

Desktop should provide a rich standings table.

Recommended columns:

| # | Team | GP |  W |  L |  T | PTS | P% | GF | GA | DIFF | L10 | Streak |
| - | ---- | -: | -: | -: | -: | --: | -: | -: | -: | ---: | --- | ------ |

The exact fields displayed should be based on validated Agilex data.

---

# 4. Team Row

Example:

```text
2
Vaughan Rangers

8 GP · 6–2–0 · 12 pts · .750

GF 31 · GA 19 · +12

Last 5: W W L W W
Won 2
```

The row should make the important information immediately scannable.

---

# 5. User's Team

When the user has a saved/focused team, visually identify it.

Example:

```text
★ Vaughan Rangers
```

or equivalent visual treatment.

The UI must not change the ordering of teams merely to highlight the user's team.

Standings remain standings.

---

# 6. Sorting

The default ordering should follow the source league standings.

Do not invent an alternate ranking methodology.

If sortable columns are provided, sorting should be clearly identified as a viewing operation rather than an official league ranking.

Potential sortable fields:

* Points
* Win %
* GF
* GA
* Goal differential
* GP

---

# 7. Mobile Presentation

A full 13-column table is inappropriate for a narrow phone screen.

Use compact team rows.

Example:

```text
2 · Vaughan Rangers

8 GP · 6–2–0 · 12 pts · .750
GF 31 · GA 19 · +12

W W L W W · Won 2
```

Selecting the row expands additional information.

---

# 8. Expanded Team Details

Expanded details may include:

```text
Season
6–2–0

Points
12

Win %
.750

Goals
31–19

Goal Differential
+12

Home
3–1–0

Away
3–1–0

Last 5
W W L W W

Streak
Won 2

PIM
...
```

Only display statistics confirmed to exist and be reliable in the normalized data.

---

# 9. Team Navigation

Selecting a team should open its team context.

Example:

```text
Vaughan Rangers
```

From there the user can navigate to:

```text
Overview
Schedule
Standings
```

This should work even when the selected team is not one of the user's saved teams.

---

# 10. Saved Team Context

If the standings were opened from:

```text
My Teams → Jake → Vaughan Rangers
```

then the standings should remain scoped to the relevant competition.

Returning to Schedule should restore the corresponding schedule context.

---

# 11. Season Selection

Historical seasons may be available.

The season selector should support the seasons present in the normalized dataset.

Example:

```text
2026–27 ▾
2025–26
2024–25
2023–24
2022–23
```

Changing season should reset or revalidate filters that are not applicable to the selected season.

---

# 12. Filters

Where multiple competitions exist, standings should support relevant filters such as:

* Division
* Tier
* Club/team
* Game type
* Season

Filters should be context-aware.

Do not expose irrelevant schedule-only filters such as arena unless there is a demonstrated standings use case.

---

# 13. Persistence

Standings context should integrate with the global application state.

Example:

```text
Division: U14
Tier: Tier 2
Season: 2026–27
```

Switching between Schedule and Standings should preserve the relevant shared context.

---

# 14. Official Data

The application should present standings as sourced league data.

Do not calculate or invent an alternative league ranking.

If a statistic is ambiguous, unavailable, or inconsistently supplied by Agilex, omit it rather than presenting a potentially misleading derived value.

---

# 15. Empty / Unavailable State

If standings are unavailable:

```text
Standings aren't available for this competition yet.
```

If no teams match the selected criteria:

```text
No standings found.

Try changing your filters.
```

---

# 16. Data Freshness

Where useful, show:

```text
Updated Sep 19, 2026 · 7:15 AM
```

The application should distinguish between:

* Data timestamp
* Game date
* Season

These are different concepts.

---

# 17. Non-Goals

Standings does not provide:

* Predictions
* Power rankings
* Team ratings
* Player rankings unless later supported by reliable data
* Subjective team assessments
* Artificial league rankings

The purpose is to present the league's standings clearly and faithfully.

---

# Implementation Notes (Current App)

* **Quick Team Filter**: Shares the horizontal **My teams** chip bar (`TeamQuickFilter.jsx`) with Schedule for one-tap jumps to any saved team's competition.
* **Exact Team-Instance Highlighting**: The star highlight matches the exact saved team instance (name + season + division + tier), not just any row sharing a name across divisions.
* **Game Type Selector**: Supports `FS` (Fall Season), `WS` (Winter Season), `PO` (Playoff Round Robin), and `PB` (Playoff Elimination). Shared with Schedule through `effectiveGameType` in `useData.jsx` so Home cards always match the table they link to.
* **Competition Gating**: Requires both **Division** and **Tier** to be selected before rendering a table.
* **Pre-Season Zero-Table Fallback**: When a division/tier has **no published standings rows of any game type** AND **no started/scored games in its schedule**, the UI renders a display-only 0-0-0 table derived from the schedule so every active slice stays browsable pre-season. This never fires for finished seasons or slices with real gaps.
* **Mobile Summary Line**: Compact mobile rows include `GF/GA` right on the summary line alongside GP, record, points, and win%; tapping expands full details.
* **Deep Links**:
  * Arriving from a Home card (`/standings?season=…&division=…&tier=…&gameType=…`) consumes those parameters once and hands control back to the filter selects.
  * Clicking a team row navigates to `/schedule?team=…&division=…&tier=…&season=…`.
* **Seasons**: Snapshots are currently committed for `2026–27`, `2025–26`, and `2024–25`.
* **Freshness Stamp**: Displayed once in the shared footer (`Updated … ⟳ Refresh`).
