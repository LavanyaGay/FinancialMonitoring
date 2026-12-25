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
