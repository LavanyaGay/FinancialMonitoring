# UI Design — Compliance Console

The dashboard is an **analyst workstation**. This records the design decisions
so the look changes deliberately rather than drifting.

## Reference and deviations

Built against a supplied compliance-console reference: light surface, left
sidebar, KPI row with a filled leading card, a cases table with avatars and
status pills, and a right rail carrying a risk donut and a detections feed.

**One deliberate deviation.** The reference shows a long sidebar (Workflow,
Action Trail, Customer, Tag, Work Group, Graph Intelligence, Biometrics Search,
Watchlist, Webhook, Blockchain Screening, …). This console ships **one menu with
two entries**, because those are the only two surfaces that exist. Menu items
that lead nowhere make a prototype feel broken, not complete.

## Palette

Light SaaS surface. Status colours are the validated set and never themed.

| Role | Hex |
|---|---|
| Page plane | `#f6f7f9` |
| Card surface | `#ffffff` |
| Raised / track | `#f3f4f6` |
| Primary ink | `#0f172a` |
| Secondary ink | `#475569` |
| Muted ink | `#94a3b8` |
| Hairline border | `#e8eaee` |
| Brand accent | `#2563eb` |
| Brand wash | `#eff4ff` |

### Status palette

| Decision | Colour | Tint | Icon | Label |
|---|---|---|---|---|
| `APPROVE` | `#0ca30c` | `#e7f8e7` | ● | Cleared |
| `REVIEW` | `#b45309` | `#fef3c7` | ▲ | In review |
| `BLOCK` | `#d03b3b` | `#fdeced` | ■ | Blocked |

**Colour never carries meaning alone** — every status renders as icon + label +
tint. Amber is darkened to `#b45309` for text on a light surface, where the raw
`#fab219` warning step falls below 3:1.

Risk bands match the backend thresholds exactly (`0–39` Low, `40–74` Medium,
`75–100` High) so the UI can never imply a different verdict than the engine
reached. `test_band_boundaries_match_the_decision_thresholds` pins it.

## Layout

```
┌──────────┬────────────────────────────────────────────┬──────────────────┐
│ FraudGuard│ Compliance Overview        ⌕  🔔  New case │                  │
│          ├────────────────────────────────────────────┤  AI Risk Overview│
│ MENU     │ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐        │   ╭───────╮      │
│ Monitoring│ │FILLED│ │ High │ │ Open │ │ Avg  │        │   │ donut │      │
│ Case Queue│ │Scored│ │ risk │ │cases │ │decide│        │   ╰───────╯      │
│        3 │ └──────┘ └──────┘ └──────┘ └──────┘        │  High Med  Low   │
│          ├────────────────────────────────────────────┤──────────────────│
│          │ Cases                                      │ Recent detections│
│          │  CASE  CUSTOMER  AMOUNT  RISK  STATUS      │  ● Account Take… │
│          │  ○ avatar rows with tinted pills           │  ● Card Testing  │
│ Analyst  │ Simulate traffic  [4 scenario buttons]     │  ● 41 auto-clear │
└──────────┴────────────────────────────────────────────┴──────────────────┘
```

### KPI cards

`label · value · optional delta · supporting line`, with a circular glyph top
right. The **leading card is filled with the brand colour** — it carries the
headline figure, matching the reference. Values compact to `₹2.39L` / `₹3.25Cr`
/ `12.9K`; deltas tint green up, red down, grey flat.

The four answer an analyst's opening questions: is traffic flowing, what did we
stop, how much work is waiting, is the engine keeping up.

### Cases table

Five columns — Case, Customer, Amount, Risk, Status. Each row carries a
deterministic initials avatar (colour hashed from the customer id), the merchant
and location as a sub-line, a relative timestamp, and two tinted pills.

### Right rail

A semicircular SVG donut over the High / Medium / Low mix with a three-cell
legend, then the four most recent detections above the auto-cleared count.
Arcs for empty buckets are skipped but their legend cell stays, so the
categories never shift position.

## What changed from the first build

| Before | After |
|---|---|
| Markdown `H1` + README-voice caption | Page header with title, subtitle and action |
| Sidebar of `key: value` debug lines | One menu + collapsed connection settings + analyst footer |
| `st.metric` row | KPI cards, leading one filled |
| Raw dataframe | Cases table with avatars and status pills |
| `2026-12-19T01:57:54.852364` | `4m ago` · `3h ago` · `19 Dec` |
| `₹3317.00` | `₹3,317.00` (Indian grouping) |
| Dark console | Light SaaS surface matching the reference |
| No risk visualisation | Donut with High/Medium/Low legend |

## Where the code lives

| File | Responsibility |
|---|---|
| `frontend/static/console.css` | All styling — a real CSS asset, not a Python string |
| `frontend/theme.py` | Tokens: `STATUS`, `CASE_STATUS`, `BANDS`, avatar colours |
| `frontend/components.py` | Markup builders — nav, KPI cards, donut, table, feeds, verdict |
| `frontend/formatting.py` | INR grouping, relative time, compaction, truncation |
| `frontend/api_client.py` | HTTP + error translation |
| `frontend/scenarios.py` | Demo payload builders |
| `frontend/app.py` | Layout and Streamlit widget state only |

## Security

Merchant, location, device and customer id arrive from request payloads and are
rendered inside custom HTML. Every interpolation goes through `_esc()`
(`html.escape`). Three parametrised tests feed `<img src=x onerror=alert(1)>`
through the cases table and assert it comes out inert.


## Rendering pitfalls these components work around

Three bugs reached a screenshot before being caught. Each is now pinned by a
test or a comment so it does not return.

### A card must be one `st.markdown` call

Streamlit wraps every `st.markdown` in its own DOM element, so an opening
`<div>` emitted by one call is **never** closed by a later one. The original
`card_open()` / `card_close()` pair rendered an empty card shell with the table
sitting outside it.

`card(title, body, …)` now returns the whole card as a single string. Cards whose
body contains Streamlit *widgets* (the simulator, the result list) cannot be one
string, so they use `st.container(border=True)` for the frame plus `card_head()`
for the title row. `test_card_emits_balanced_markup_in_a_single_block` pins it.

### Do not restyle fonts with a blanket attribute selector

`[class*="st-"] { font-family: … }` also matches Streamlit's Material icon
spans. The icon font is replaced, the ligature loses its glyph, and the raw text
renders — producing `arrow_downCustom transaction` overlapping the expander
label. Font rules are now scoped to text elements, with an explicit
`!important` restore for `[data-testid="stIconMaterial"]`.

### Do not collapse the Streamlit header

`header [data-testid="stToolbar"] { height: 0 }` removed the whole header,
which both clipped the page title and deleted the **sidebar expand control** —
leaving no way to reopen the menu once collapsed. Only the menu and deploy
button are hidden now; the header keeps its height and the toggle is restyled
to read against the light plane.


## Fourth review — what the screenshots exposed

Eight issues, all fixed. Several were not cosmetic.

### Alert text was written for a developer, not an analyst

Before:

```
BLOCK - Mule Account Transfer
user_102 · ₹9,00,000.00 · risk 100 · 42m ago · analyst
due scheduled
Risk 100/100 (rules 100, ML 62). Triggered: HIGH_AMOUNT_ANOMALY, NEW_DEVICE,
IMPOSSIBLE_TRAVEL... Flagged at risk score 100/100 by HIGH_AMOUNT_ANOMALY,
NEW_DEVICE, IMPOSSIBLE_TRAVEL...; pattern is consistent with Mule Account
Transfer. Recommended action: ... (mock mode).
```

Five distinct defects in one message:

| Defect | Fix |
|---|---|
| `user_102` — an id, not a person | Customers carry real names; alerts join `users.full_name` |
| trailing `analyst` — person? role? queue? | Now `with Arjun Mehta (ANALYST)`, joined from `analysts` |
| `due scheduled` | `relative_time` returned "scheduled" for a future date. New `time_until()` gives `due in 42m` / `overdue by 2h` |
| rule codes in SCREAMING_SNAKE | `humanise_rule()` maps each to a sentence: `Unusually large for this customer` |
| the same rule list printed twice | The alert body states the reasons; the AI verdict no longer repeats them |
| `(mock mode)` leaked internal state | Removed — the sidebar already reports AI mode |

After:

```
Blocked: ₹4,50,000.00 to Duty Free Dubai

Imran Qureshi (user_103) attempted ₹4,50,000.00 at Duty Free Dubai in Dubai.

Why: Unusually large for this customer; Rapid burst of transactions;
Unrecognised device; Impossible travel between locations; Far above typical
spend for this category.

Risk 100/100 (rules 100, model 62).

Assessment: Consistent with Mule Account Transfer. Recommended action: Hold the
payment and contact the customer on a known-good number before releasing it.
```

The two name lookups are **batched**, not per row — the alert feed is the most
frequently polled endpoint in the console.

### There were two menus

`st.radio` was the real navigation and `nav_menu()` rendered a decorative copy
beneath it. `nav_menu()` is deleted; the radio is now styled *as* the menu
(dots hidden, active row washed in the brand colour, counts in the labels).
There is exactly one menu, and it is the one that works.

### The header icons did nothing

A magnifying glass and a bell, both decorative. The search icon is gone. The
bell is now a real `st.button` carrying the open-alert count that navigates to
the Alert Center, with a tooltip naming the count.

### Diagnostics were shown to analysts

`SQL`, `AI simulated`, `ML on`, `Alerts webhook` are developer state and meant
nothing to an operator. They moved into a **System status** expander alongside
the API URL, as labelled rows rather than bare pills.

### "Past SLA" was unexplained

The alert filters are now clickable tabs with live counts —
`Open (9) · Critical (3) · Past SLA (1) · Closed (5) · All (15)` — above a
caption that defines the term: *the response-time target for the alert's
severity has elapsed and it is still unresolved (Critical 60 min · High 4 h ·
Medium 24 h).*

### `&mdash;` rendered literally

The seeded-account descriptions contained the HTML entity `&mdash;`, which then
passed through `_esc()` and became `&amp;mdash;`. Fixed by using a real `—`
character in the data. A test asserts neither entity form survives.

### The login screen showed the wrong password

It hardcoded `changeme` while `.env` had `SEED_ANALYST_PASSWORD=financial`. The
console now reads the value from the environment — **and only prints it when
the API URL is localhost**, so the same panel on a deployed console is not a
credential leak.

Also: the login form is centred on a painted stage (layered gradients plus an
inline SVG grid as a data URI — no external image to fetch or ship), and the
sidebar toggle carries a CSS tooltip and sits on the same line as the page title.


## Fifth review — the bell crash and the navigation rebuild

### Clicking the bell crashed the app

```
StreamlitWidgetAlreadyInstantiatedError: st.session_state['view'] cannot be
modified after the widget with that key is instantiated.
```

The sidebar's `st.radio(key="view")` **owned** that session key. Writing
`st.session_state["view"] = "Alert Center"` from the bell's click handler was
therefore illegal — and the handler ran *after* the radio had been created.

Two independent fixes, both now pinned by tests:

1. **Navigation state is ours, not a widget's.** `view` is plain session state
   written only through `go_to()`. `test_view_is_never_bound_to_a_widget_key`
   walks the AST of `app.py` and asserts no `key="view"` (or `key="alert_tab"`)
   exists anywhere.
2. **Navigation happens in `on_click` callbacks**, which Streamlit runs *before*
   widgets are instantiated on the next run.

### The radio is gone

Styling a radio to look like navigation still left visible selection circles
and, worse, bound `view` to a widget. The menu is now a column of
`st.button`s — the active one rendered `type="primary"` — so there is no radio
at all and nothing locks the navigation key.

### The alert filter went back to cards

A segmented control replaced the four KPI cards; the cards were better. They
are back, and now each one *is* the filter: the card renders inside a
`.kpi-slot`, and the button that follows is pulled up over it
(`margin-top: -124px; opacity: 0`) so the whole tile is the click target. Focus
remains visible for keyboard users via `:focus-visible`.

| | |
|---|---|
| Tabs | `Open · Critical · Past SLA · Closed`, each showing a live count |
| Active | rendered as the filled accent card |
| Selection | `alert_tab` in session state, set via an `on_click` callback |

### Alignment and the login page

- The page title, the sidebar toggle and the bell now share one line:
  `st.columns(..., vertical_alignment="center")`, the Streamlit header
  collapsed to zero height, and the title indented by `2.9rem` **only when**
  the collapsed-sidebar control is floating over that corner.
- **System status** moved above the profile block in the sidebar.
- The login card was being pushed off-screen by a `min-height: 68vh` spacer
  `<div>` rendered *above* the form. The marker is now zero-height and exists
  solely so the background selector can match; vertical placement comes from
  `padding-top: 9vh` on the block container.

### A side effect worth keeping

`main()` is now behind `if __name__ == "__main__"`. Streamlit executes the file
as `__main__`, so the console is unaffected — but the module is importable, which
is what lets `tests/test_frontend_navigation.py` test the filter logic directly
instead of only through a rendered app.
