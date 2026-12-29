# Proposal: Explore PSE outage history in a browser

## Goal

Let residents explore PSE outage history in a browser without cloning the
repository or installing Python. Residents could select a date range and
one or more cities to answer these questions:

- Which areas had the most outages? Which had the most total hours without power?
- At a specific location, how many outages occurred and how long did each last?
- What did PSE report for each outage, including incident IDs, start times
  and the number of customers affected?
- In each city, how long did affected customers go without power on average,
  based on our estimates?

The website would bring the notebook's interactive heatmap and outage playback
to the browser. GitHub Pages would host the site, and GitHub Actions would
update it automatically. The existing data collector would stay unchanged,
and no separate application server would be needed.

## What visitors would see

```
PSE Outage History

Cities   [Sammamish ×] [Kirkland ×] [+ Add city ▼]

From     [12/20/2026 📅]    To [12/25/2026 📅]

         [Last 7 days] [Last 30 days] [Last year]

         ☑ Unplanned outages   ☐ Planned outages

         [Show outages]

┌────────────────────────────────────────────────┐
│                                                │
│            Interactive heatmap                 │
│                                                │
│         Hours | Outages | Playback             │
│                                                │
└────────────────────────────────────────────────┘

City summary     Avg. hours per affected customer   % of time
Sammamish                       ...                    ...
Kirkland                        ...                    ...

[Share this view]   [Download CSV]
```

"Playback" takes the idea from Billy's code.

For example, the above selects **Sammamish and Kirkland**, **Dec 20-25, 2026**, and
**unplanned outages**. The map would show both cities for those Pacific dates.
Visitors could also choose planned outages, both types, or the entire region.

| View | What it shows |
|---|---|
| Hours | How long each location was without power |
| Outages | How many times each location lost power, regardless of changes to PSE's outage IDs |
| Playback | How outages unfolded over time |

All three are based on PSE's reported map coverage. See [how the heatmap is created](#how-the-heatmap-is-created).

Click a location to see PSE's reports and any conflicting start times.
Show when the data was last updated. Let visitors share the selected view
by URL or download a CSV.

## How the site would work

The site would use OpenStreetMap for the street map, just like the prototype.
It would credit OpenStreetMap contributors on the map and let browsers reuse
downloaded map images, following [OpenStreetMap's usage policy](https://operations.osmfoundation.org/policies/tiles/).

```mermaid
flowchart LR
    A[Existing collector] --> B[main: outages.json history]
    B --> C[New GitHub Actions workflow]
    C --> D[gh-pages: website, data and processing state]
    D --> E[GitHub Pages]
    E --> F[Browser loads selected cities and months]
```

Keep the website source, Python generator and workflow on `main` for normal
review. Only the publisher writes generated files to `gh-pages`, so it never
competes with the collector for a push to `main`. Configure **Settings > Pages >
Source > GitHub Actions**. The workflow deploys the complete site from that
branch at `https://richardsondev.github.io/pse-outages/`.

### New repo structure

```
main
├── outages.json
├── visualization/          ← New Python code and notebook
├── website/                ← New HTML, CSS and JavaScript source
└── .github/workflows/
    ├── scrape-outages.yml
    └── publish-history.yml

gh-pages                    ← Automatically generated
├── index.html
├── map.js
├── style.css
├── state.json
└── data/
    |── 2026-11/
    |   ├── index.json.gz
    |   ├── sammamish.json.gz
    |   └── kirkland.json.gz
    └── 2026-12/
```
### Updates

1. **First run:** Read the available Git history once, in monthly batches.
   Validate older formats and translated field names before publishing each
   month. Mark unsupported periods unavailable rather than showing zero outages.
2. **Routine runs:** Save the last processed source commit in `state.json`.
   List newer commits affecting `outages.json` up to a fixed revision of
   `main`. Fetch only the new raw snapshots, in order, and update the affected
   monthly files. Carry open outages across runs and month boundaries.
3. **Publish safely:** Run one publisher at a time. Validate the output, then
   commit the changed files and bookmark together on `gh-pages`. Deploy that
   revision. If deployment fails, retry it even if no new snapshots arrived.
   A manual full rebuild remains available for corrections or format changes.

**Proposed schedule:** Check hourly. Publish daily in quiet periods, hourly
when PSE reports at least 10,000 customers out across the region, and hourly
for 24 hours after the last such observation. Skip unchanged data unless a
deployment needs a retry or the site code changed. Allow manual publication
at any time. These are publishing targets, not a live outage feed.

### What gets downloaded

For the example above, the browser needs one monthly index and two city files:

```text
data/2026-12/index.json.gz
data/2026-12/sammamish.json.gz
data/2026-12/kirkland.json.gz
```

The index lists available cities and snapshot timestamps. Each city file
stores each distinct polygon once and combines consecutive identical records
into intervals. It retains changes to customer counts, boundaries, planned
status, causes and reported starts. The browser decompresses the files,
filters by date and calculates the map locally. It never reads Git history.

**Measured across all cities**, including the monthly index, using a prototype
encoder and both outage types:

| Period | Original snapshot JSON | Compact JSON + gzip | Compact binary + gzip |
| --- | ---: | ---: | ---: |
| Nov 2024, bomb cyclone | 1.52 GB | 815 KB | 838 KB |
| Aug 2026, summer comparison | 69.9 MB | 145 KB | 148 KB |
| Dec 1-28, 2026, through 10:14 AM PT | 2.65 GB | 795 KB | 806 KB |

"Original snapshot JSON" concatenates the full contents of outages.json from each valid snapshot during that month.

Compressed JSON was smaller in all three samples and needs no custom binary
decoder. The original sizes sum the snapshot files, not Git's disk usage.
Measure the full archive and test large selections on phones before launch.
[GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)
include a 1 GB published site and a soft 100 GB monthly bandwidth limit.

## How to interpret the numbers

### How the heatmap is created

[richardsondev/pse-outages](https://github.com/richardsondev/pse-outages)
has archived snapshots of PSE's outage map since March 2021. The collector
currently checks about every 20 minutes. Each snapshot includes the outlines
of affected areas (polygons), outage IDs, reported start times and customer counts.

We overlay all the polygons from the selected period and track each location
from one snapshot to the next. **We follow the location, not the outage ID.**

- If two polygons cover the same location at the same time, we count that time only once.
- If a polygon shrinks, expands or splits, each location keeps its own history.
  When a boundary shrinks, the clock keeps running only for locations still covered.
- **If PSE moves the reported start time forward or assigns a new outage ID,
  the clock does not reset** as long as the location stays covered.

The map colors show either **Hours** (total time covered) or **Outages**
(how many separate times the location was covered).

**Example 1: Three outage IDs, but only two outages at the selected location.**

PSE reports the **same polygon** under IDs A, B and C. The location you
clicked is inside that polygon. Here's what the snapshots show:

| Snapshot time | Outage ID | Polygon | Start reported by PSE |
| --- | --- | --- | --- |
| 8:00 AM | A | P | 8:00 AM |
| 10:40 AM | A | P | 8:00 AM |
| 11:00 AM | B | P | 8:00 AM |
| 1:40 PM | B | P | 8:00 AM |
| 2:00 PM | None | None | - |
| 2:40 PM | None | None | - |
| 3:00 PM | C | P | 3:00 PM |

**11 AM is when ID B first appears, not when the outage starts.** Both A
and B report 8 AM. Here's the same example in whole hours, with each
letter representing one hour:

```text
PSE outage ID    A A A B B B . C C C C
Map coverage     +---------+   +-----+
                   6 hours   ^ 4 hours
                             |
                    1 hour with no polygon covering this location
```

The area stays on PSE's map when the outage ID changes from A to B,
so we count **one** outage starting at 8 AM.
After an hour off the map, the polygon returns under ID **C**, not **B**.
That counts as a **second** outage. The map shows **Hours: 10** (6 + 4)
and **Outages: 2**.

**Example 2: PSE changes the start to noon. Our heatmap keeps 8 AM.**

PSE shows the same polygon and outage ID in every snapshot from 8 AM to
4 PM. At noon, PSE changes the start time from 8 AM to noon.

```text
Snapshot taken   Outage ID   Polygon   Start shown by PSE
 8:00 AM         A           P         8 AM
11:40 AM         A           P         8 AM
12:00 PM         A           P         Noon  <-- start moved forward
 4:00 PM         A           P         Noon

At 4 PM, how long has this location been on the outage map?

PSE's latest report    Noon to 4 PM   |####|       4 hours
Our heatmap            8 AM to 4 PM   |########|   8 hours
```

The location never disappeared from the map. We count the four hours before
noon as well as the four after it: **Hours: 8**, **Outages: 1**.

### What the popup shows

Click a location to see three things:

- **Outage summary:** The number of outages, the longest outage and the total
  time without power at that spot. For example, 4 hours in a 24-hour day
  appears as **4 hours (16.7%)**, regardless of how many customers lost power.
- **Outage timeline:** The start, estimated end and duration of each outage.
  - **Observed** uses PSE's reported start, even if the outage first appears
    in a later snapshot.
  - **Reconstructed** appears only when PSE's latest start conflicts with an
    earlier snapshot. The popup shows both starts and explains why the
    heatmap uses the earlier one.
- **PSE records:** The outage IDs, customer counts and any changes PSE made
  to the reported start times.

The [city summary below the map](#city-summary-below-the-map) shows the
average for affected customers in each city, not just the location you clicked.

#### When does the popup show a reconstructed timeline?

| What PSE reports at the selected location | What the map counts | Does the popup show **Reconstructed**? |
| --- | --- | --- |
| First seen at 8:20 AM, reported start 7:45 AM | 1 outage starting at 7:45 AM | No. We use PSE's start, not the snapshot time. |
| At 10:40 AM, PSE lists outage ID A. At 11 AM, PSE lists ID B for the same area. Both reports give the same 8 AM start. | 1 outage starting at 8 AM | No. Only the ID changed. |
| B disappears from the map and returns with the same ID and 8 AM start. | 1 continuous outage starting at 8 AM | No. PSE is still reporting the same incident. |
| B ends at 2 PM. C starts at 3 PM (Example 1). | 2 separate outages | No. B and C are different incidents. |
| A stays on the map, but PSE changes its start from 8 AM to noon (Example 2). | 1 outage starting at 8 AM | **Yes.** The 8 AM snapshot already showed A with an 8 AM start. We keep that start instead of noon, restoring four hours to the total. |

**How do we estimate when an outage ended?** If B last appears at 1:50 PM
and the next scheduled snapshot at 2:10 PM no longer shows it, we use the
midpoint, **2 PM**. We don't use this rule across missing snapshots.

#### What if a scheduled snapshot is missing?

The collector checks about every 20 minutes but only saves changes. If an
expected snapshot is missing, use what PSE's reports tell us **at each
location**. Mark any time the reports don't account for as **unknown**.

Suppose we have snapshots at 8 AM and 9 AM, but none at 8:20 or 8:40.

| What PSE reports at this location | How we show 8-9 AM |
| --- | --- |
| At 9 AM, PSE reports an ongoing outage. | Count the part of the hour covered by the reported outage. Any earlier time not covered by another report is unknown. |
| The outage shown at 8 AM is gone by 9 AM. No report tells us when it ended. | Unknown. We don't assume it ended at 8:30 AM. |
| Neither snapshot shows an outage. | Unknown. An outage could have started and ended between snapshots. |

Unknown time counts as neither power on nor power off.

#### How many customers do we count when snapshots are missing?

For each outage in the next available snapshot, **assume the reported
customer count stayed the same for the entire time that outage covered
within the missing interval**.

- **Example:** The 9 AM snapshot shows 100 customers without power and an
  8:40 AM start. We use 100 for all 20 minutes from 8:40 to 9 AM, giving
  an estimated **100 x 20/60 = 33.3 customer-hours lost**.
- **Unknown time:** If no report covers the first 40 minutes, we exclude
  them from the total and flag it as incomplete.

### City summary below the map

Each city's row answers: **Among customers who lost power, how long was
each without power on average?**

Suppose we look at one 24-hour day. Two neighborhoods lose power at different
times, and no customer is in both groups.

| Neighborhood | Customers affected | Hours without power | Customer-hours lost |
| --- | ---: | ---: | ---: |
| North, 8 AM to noon | 100 | 4 | 100 x 4 = 400 |
| South, 1 PM to 9 PM | 300 | 8 | 300 x 8 = 2,400 |
| Total | 400 | | 2,800 |

- **Average time without power:** 2,800 customer-hours / 400 affected customers
  = **7 hours**. South counts three times as much as North because three times
  as many customers lost power there.
- **Percentage of time without power:** 7 hours / 24 hours = **29.2%**.
  This is the share of the day the average affected customer lost power,
  not the percentage of customers who lost power.
- **Peak customers without power at the same time:** The highest citywide
  total PSE reported in any one snapshot. Here the peak was **300** because
  the outages didn't overlap. If a snapshot had shown both outages at once,
  the peak would have been **400** (100 in North + 300 in South).

**How do we count customers without counting the same people repeatedly?**
PSE reports counts, not customer identities. If one area shows 100 customers
without power for two hours, then 40 for one hour, we estimate **100 affected
customers** (the highest count) and **240 customer-hours** (100 x 2 + 40 x 1).

When polygons overlap, we split them along their boundaries, assume customers
are evenly distributed inside each polygon and add up the highest count for
each piece. This is an estimate: we can't tell whether two outages in the
same area affected the same people.

## Decisions before launch for Billy

- **Outage data:** Has PSE given the repository permission to collect and
  share outage records? If so, does it cover the proposed map and CSV downloads?
  [PSE's Web and App Terms of Use](https://www.pse.com/en/pages/terms-of-use)
  define “Services” as PSE's websites and mobile apps. The **Prohibited Conduct**
  section introduces the following examples with **“For example, you will not:”**

  - **Automated collection:** Use data mining, robots or similar methods
    “designed to scrape or extract data from the Services”.
  - **Public display and redistribution:** “Copy, reproduce, distribute, publicly perform or publicly display all or portions of the Services, except as expressly permitted by us or our licensors;”
  - **Derivative works:** “make any derivative works based upon the Services”

  The existing collector downloads records from PSE. The proposed website
  would read the GitHub archive, not contact PSE. PSE's terms don't explicitly
  say whether we can use historical outage data to create our own heatmap
  and calculate outage statistics.

- Agree on the separate `gh-pages` branch for the website and the publish schedule.
