# Explore PSE outage history

[Outages.ipynb](Outages.ipynb) builds a clickable map, replays the storm, and
exports a chart's source data and start-time revisions. No web server is needed.

## Run locally

Use a Git clone with `outages.json` history, not a ZIP download. From the
repository root with Git and Python (tested with 3.12):

```bat
cd visualization
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

On macOS or Linux use `python3` and `.venv/bin/python` instead. Open the notebook
in VS Code with the Python and Jupyter extensions, select that environment as
the kernel, edit the first code cell and **Run All**.

```python
city = 'Sammamish'  # or ['Kirkland', 'Bellevue'] or None for all areas
first = '2026-12-20'
last = '2026-12-25'
kind = 'unplanned'  # or 'planned' or 'both'
```

Dates include both days in Pacific time. City names match PSE's labels, not
city limits. Multiple cities produce a combined map and totals. Start with
one day for all areas: large storms can require substantial memory.

Open the map under `exports/` in a browser if the notebook blocks scripts.
The HTML includes the selected data but loads JavaScript and street tiles
online. See the [data terms](../LICENSE.md) before sharing it.

## Explore the map

| Mode | What you see |
| --- | --- |
| Hours | Total outage time using PSE starts and any corrections shown in the popup |
| Outages | Outages at a location, counting the same returning incident once |
| Playback | Actual snapshots with a Pacific clock, active records and customer totals |

Click a colored area for details. Playback opens at the first snapshot with
outages. Drag the slider left to see earlier snapshots. If streets are
missing, try **Retry** or open the exported HTML in a browser.
Press Play, step between
snapshots or drag the slider. Speed follows elapsed time, not commit count.
Choose `kind = 'both'` to toggle planned (blue) and unplanned (red) records
during playback. These toggles do not change the historical heatmap or CSVs.

## How it works

- The notebook reads `HEAD` using `git cat-file --batch`. It never clones,
  pulls or checks out commits. Update the checkout separately for newer data.
  Results in `.cache/` are keyed by selection and commit history.
- Snapshot times come from PSE's `LastUpdated`. Choose completed days with
  snapshots on either side. Older formats without this field aren't supported.
  Empty files are reported and skipped. We match each timestamp to the
  nearest scheduled check (:09, :29, :49). A skipped check means a snapshot
  is missing, not necessarily that the collector failed.
- **Observed:** use PSE's reported start, not the time we first saw the record.
  The same ID returning with the same start counts once. The popup notes
  missing appearances. Estimate the end halfway between the last appearance
  and the next snapshot only for consecutive checks. When snapshots are
  missing, the popup marks time not covered by reports as **unknown**.
  Percentages use the full selection; the remainder isn't necessarily time
  with power. These are not individual meter readings.
- **Missing customer counts:** For each outage in the next available snapshot,
  assume the reported count stayed the same for the entire time that outage
  covered within the missing interval. The chart marks missing snapshots
  in gray; the estimates are separate in `snapshots.csv` and never set the peak.
- **Reconstructed:** if PSE moves the start past an earlier snapshot showing
  the outage, the popup also shows the earlier start used by the heatmap.
  Overlapping polygons and continuous ID changes do not double-count time.
- Customer-hours use the reported customer counts over time. To estimate
  affected customers, distribute counts evenly within each polygon and sum
  the peak counts of the resulting pieces. Overlap, sparse areas and repeat
  interruptions can bias this estimate. It is not a count of unique meters.

Playback was inspired by [Billy Richardson's outage video](https://gist.github.com/richardsondev/bf66a4a0e531dbea0a73de9e1b69bdb2).
