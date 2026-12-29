"""PSE map history. Use UTC seconds for interval arithmetic, Pacific time for display."""
from collections import defaultdict
from datetime import datetime, timedelta
from hashlib import sha256
from html import escape
from pathlib import Path
import subprocess
from zoneinfo import ZoneInfo

import folium
import numpy as np
import orjson
import pandas as pd
import shapely as geo

PACIFIC = ZoneInfo("America/Los_Angeles")
ROOT = Path(__file__).parent
CACHE = ROOT / ".cache"
GIT = ["git", "--no-pager", "-C", str(ROOT.parent)]


def local(seconds):
    return datetime.fromtimestamp(seconds, PACIFIC)


def selection(city, kind):
    names = [city] if isinstance(city, str) else city
    if names is not None and (not names or not all(isinstance(s, str) and s.strip() for s in names)):
        raise ValueError("Choose a city, a nonempty list of cities, or None for all areas.")
    if kind not in ("unplanned", "planned", "both"):
        raise ValueError("kind must be 'unplanned', 'planned', or 'both'.")
    return sorted({s.strip().casefold() for s in names}) if names else []


def extract(names, start, end, kind):
    since = (start - timedelta(days=1)).isoformat()
    until = (end + timedelta(days=1)).isoformat()
    CACHE.mkdir(exist_ok=True)
    commits = subprocess.check_output(GIT + [
        "rev-list", "--reverse", f"--since={since}", f"--until={until}",
        "HEAD", "--", "outages.json"]).splitlines()
    if not commits:
        raise ValueError("No local history in range. Check the dates and clone depth.")
    key = sha256(orjson.dumps([names, kind]) + b''.join(commits)).hexdigest()
    cache = CACHE / f"v1-{key}.json"
    if cache.exists():
        return orjson.loads(cache.read_bytes())

    frames, shapes, skipped = {}, {}, []
    with subprocess.Popen(GIT + ["cat-file", "--batch"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as git:
        for sha in commits:
            git.stdin.write(sha + b":outages.json\n")
            git.stdin.flush()
            size = int(git.stdout.readline().split()[2])
            raw = git.stdout.read(size)
            git.stdout.read(1)
            if not raw.strip():
                skipped.append(sha.decode())
                continue
            data = orjson.loads(raw)
            if not data.get("LastUpdated"):
                raise ValueError(f"Unsupported snapshot {sha.decode()}: missing LastUpdated")
            stamp = datetime.fromisoformat(data["LastUpdated"])
            if stamp.tzinfo is None:
                raise ValueError(f"No time zone in snapshot {sha.decode()}")
            rows = []
            for item in data["PseMap"]:
                provider = item["DataProvider"]
                pin = provider["PointOfInterest"]
                planned = pin["PlannedOutage"]
                if names and pin["Title"].casefold() not in names:
                    continue
                if kind != "both" and planned != (kind == "planned"):
                    continue
                attrs = {a.get("RefName") or a["Name"]: a["Value"]
                         for a in provider["Attributes"]}
                ring = tuple((float(p["Longitude"]), float(p["Latitude"]))
                             for p in item["Polygon"])
                if len(ring) < 3:
                    raise ValueError(f"Missing polygon for {pin['Id']} at {stamp}")
                index = shapes.setdefault(ring, len(shapes))
                rows.append([index, pin["Id"], int(attrs["Customers impacted"].replace(",", "")),
                             attrs.get("StartDate") or attrs.get("Start time"), attrs["Cause"],
                             pin["Title"], planned])
            frames[stamp.timestamp()] = [sha.decode(), rows]
        git.stdin.close()
        if git.wait():
            raise RuntimeError("git cat-file failed")
    result = [sorted([t, *frame] for t, frame in frames.items()), list(shapes), skipped]
    cache.write_bytes(orjson.dumps(result))
    return result


def load(city, first, last, kind="unplanned"):
    start = datetime.strptime(first, "%Y-%m-%d").replace(tzinfo=PACIFIC)
    end = datetime.strptime(last, "%Y-%m-%d").replace(tzinfo=PACIFIC) + timedelta(days=1)
    if end <= start:
        raise ValueError("The end date must be on or after the start date.")
    frames, shapes, skipped = extract(selection(city, kind), start, end, kind)
    lo, hi = start.timestamp(), end.timestamp()
    times = np.array([f[0] for f in frames])
    if not len(times) or times[0] > lo or times[-1] < hi:
        raise ValueError("Need local history on both sides of the period. Update the clone or select completed days.")
    midpoints = (times[1:] + times[:-1]) / 2
    gaps = np.diff(times)[(times[:-1] < hi) & (times[1:] > lo)] / 60
    print(f"Snapshot gaps (minutes): median {np.median(gaps):.1f} | "
          f"95th percentile {np.percentile(gaps, 95):.1f} | max {max(gaps):.1f}")
    if skipped:
        print("Empty commits skipped (including buffer):", ", ".join(skipped))
    # Assign timestamps to the nearest :09, :29 or :49 check, allowing scheduling jitter.
    slots = np.floor((times - 9 * 60 + 600) / 1200)
    missing = np.diff(slots) > 1
    boundaries = np.where(missing, times[:-1], midpoints)
    history, records, rings = [], [], {}
    for i, (t, sha, rows) in enumerate(frames):
        left = max(lo, boundaries[i-1]) if i else lo
        right = min(hi, boundaries[i]) if i < len(boundaries) else hi
        if right <= left:
            continue
        gap = max(0, min(t, right) - left) if i and missing[i-1] else 0
        estimated = 0
        if gap:
            applicable = []
            for row in rows:
                start_time = reported_time(row[3], local(t))
                covered = max(0, left + gap - max(left, start_time)) if start_time is not None else 0
                estimated += covered * row[2] / 3600
                if t < hi or covered:
                    applicable.append(row)
            rows = applicable
        history.append([local(t), left, right, sum(x[2] for x in rows), len(rows), sha,
                        gap, estimated])
        for shape, oid, count, reported, cause, label, planned in rows:
            index = rings.setdefault(shape, len(rings))
            records.append([len(history)-1, local(t), index, oid, count, reported, cause, sha, label, planned])
    timeline = pd.DataFrame(history, columns=["time", "left", "right", "customers", "ids", "commit",
                                              "gap_seconds", "estimated_gap_customer_hours"])
    timeline.attrs["gaps"] = [(r.left, r.left + r.gap_seconds)
                              for r in timeline.itertuples() if r.gap_seconds]
    if not np.isclose((timeline.right - timeline.left).sum(), hi-lo):
        raise ValueError("Not enough snapshots outside the date boundaries.")
    events = pd.DataFrame(records, columns=["frame", "time", "polygon", "id", "customers",
                                            "reported_start", "cause", "commit", "city", "planned"])
    polygons = [geo.make_valid(geo.Polygon(shapes[k])) for k in rings]
    if any(not p.area for p in polygons):
        raise ValueError("A reported polygon has no area.")
    if city is not None:
        missing = set(selection(city, kind)) - {s.casefold() for s in events.city}
        if missing:
            print("No matching outage records (check city spelling and type):", ", ".join(sorted(missing)))
    return timeline, events, polygons


def intervals(active, timeline):
    """Join adjacent covered snapshots, even when their outage IDs differ."""
    indices = np.flatnonzero(active)
    if not len(indices):
        return ()
    split = (np.diff(indices) > 1) | (timeline.gap_seconds.to_numpy()[indices[1:]] > 0)
    runs = np.split(indices, np.flatnonzero(split) + 1)
    return tuple((timeline.left.iat[r[0]], timeline.right.iat[r[-1]]) for r in runs)


def overlay(timeline, events, polygons):
    if not polygons:
        return [], 0
    counts = np.zeros((len(polygons), len(timeline)), dtype=float)
    np.add.at(counts, (events.polygon.to_numpy(), events.frame.to_numpy()), events.customers)
    # Cut once at each distinct boundary, not once per observation.
    edges = geo.union_all([p.boundary for p in polygons])
    pieces = geo.get_parts(geo.polygonize(geo.get_parts(edges)))
    tree = geo.STRtree(polygons)
    areas = geo.area(polygons)
    groups = defaultdict(list)
    estimated = 0.0
    for piece in pieces:
        ids = tree.query(piece.representative_point(), predicate="within")
        if not len(ids):
            continue
        # Uniform density within each polygon. Take simultaneous peaks, not a sum of peaks.
        load = (piece.area / areas[ids]) @ counts[ids]
        estimated += load.max()
        # Preserve which records covered the point, even when two timelines match.
        groups[tuple(sorted(ids))].append(piece)
    regions = []
    for ids, parts in groups.items():
        runs = intervals(counts[list(ids)].sum(axis=0) > 0, timeline)
        if not runs:
            continue
        for area in geo.get_parts(geo.union_all(parts)):
            regions.append((area, runs, ids))
    return regions, estimated


def duration(seconds):
    hours, minutes = divmod(round(seconds / 60), 60)
    return f"{hours}h {minutes:02d}m"


def reported_time(text, observed):
    """PSE omits the year. Resolve New Year without treating future times as last year."""
    if not text:
        return None
    for year in (observed.year, observed.year - 1):
        try:
            stamp = datetime.strptime(f"{year} {text}", "%Y %m/%d %I:%M %p").replace(tzinfo=PACIFIC)
        except ValueError:
            continue
        if stamp.utcoffset() != stamp.replace(fold=1).utcoffset():
            continue
        if abs(observed.timestamp() - stamp.timestamp()) < 183 * 86400:
            return stamp.timestamp()
    return None


def reconstruct(runs, rows, timeline):
    frames = defaultdict(list)
    for row in rows:
        frames[row.frame].append(row)
    periods, notes = [], []
    for start, end in runs:
        first = timeline.left.searchsorted(start)
        last = timeline.right.searchsorted(end)
        if periods:
            begin, prev = periods[-1]
            if first == prev + 1:
                starts = [reported_time(r.reported_start, r.time) for r in frames[first]]
                if any(s is not None and s <= start for s in starts):
                    periods[-1] = (begin, last)
                    continue
            old = {(r.id, r.reported_start) for r in frames[prev]
                   if reported_time(r.reported_start, r.time) is not None}
            match = next((r for r in frames[first] if (r.id, r.reported_start) in old), None)
            if match:
                notes.append(f"{escape(match.id)}: same PSE ID and start before and after "
                             f"{first-prev-1} snapshots without coverage here. Counted once.")
                periods[-1] = (begin, last)
                continue
        periods.append((first, last))

    observed, corrected = [], []
    for first, last in periods:
        # A replacement ID must not reset an already continuous location history.
        initial_ids = {r.id for r in frames[first]}
        latest = {}
        for i in range(first, last + 1):
            for r in frames[i]:
                if r.id in initial_ids:
                    latest[r.id] = r
        seen = timeline.time.iat[first].timestamp()
        end = timeline.right.iat[last]
        lower = observed[-1][1] if observed else timeline.left.iat[0]
        starts = [reported_time(r.reported_start, r.time) for r in latest.values()]
        start = min((s for s in starts if s is not None), default=None)
        if start is None or start >= end or (observed and start <= lower):
            notes.append("No usable PSE start for this period. Using the first covering snapshot.")
            start = min(seen, end)
        start = max(start, lower)
        observed.append((start, end))
        adjusted = start
        if start > max(seen, lower):
            original = [reported_time(r.reported_start, r.time) for r in frames[first]]
            adjusted = max(lower, min((s for s in original if s is not None and s <= seen),
                                      default=seen))
            notes.append(f"PSE's latest start ({local(start):%b %d %H:%M}) is later than "
                         f"the snapshot showing this location at {local(seen):%b %d %H:%M}.")
        corrected.append((adjusted, end))
    return observed, corrected, notes


def unknown_intervals(gaps, outages):
    """Only the part of a missing interval not explained by outage records is unknown."""
    for left, right in gaps:
        for start, end in outages:
            if start >= right:
                break
            if start > left:
                yield left, start
            left = max(left, end)
            if left >= right:
                break
        if left < right:
            yield left, right


def timeline_html(label, runs, span):
    total = sum(b-a for a, b in runs)
    rows = "".join(f"<tr><td>{local(a):%b %d %H:%M}</td><td>{local(b):%b %d %H:%M}</td>"
                   f"<td>{duration(b-a)}</td></tr>" for a, b in runs)
    return (f"<b>{label} &middot; {duration(total)} ({total/span:.1%})</b>"
            f"<br>{len(runs)} period(s) &middot; Longest: {duration(max(b-a for a,b in runs))}"
            "<table style='width:100%;text-align:left'><tr><th>From (PT)</th><th>Until (PT)</th>"
            f"<th>Duration</th></tr>{rows}</table>")


def popup(observed, corrected, notes, rows, timeline):
    span = timeline.right.iat[-1] - timeline.left.iat[0]
    info = timeline_html("Observed (PSE starts)", observed, span)
    if corrected != observed:
        info += "<hr style='margin:8px 0'>" + timeline_html("Reconstructed", corrected, span)
    unknown = list(unknown_intervals(timeline.attrs["gaps"], corrected))
    if unknown:
        info += (f"<details><summary>Unknown: {duration(sum(b-a for a,b in unknown))}"
                 " (missing snapshots)</summary>" +
                 "<br>".join(f"{local(a):%b %d %H:%M} - {local(b):%b %d %H:%M} PT"
                             for a, b in unknown) + "</details>")
    if any(b == left for _, b in corrected for left, _ in timeline.attrs["gaps"]):
        info += "<br>Time counted up to the last snapshot before a gap is not a restoration time."
    if notes:
        info += "<p style='background:#fff4dc;padding:6px'>" + "<br>".join(notes) + "</p>"
    info += "<b>PSE records covering this point</b>"
    for oid in dict.fromkeys(r.id for r in rows):
        records = [r for r in rows if r.id == oid]
        counts = [r.customers for r in records]
        count = f"{min(counts):,}" if min(counts) == max(counts) else f"{min(counts):,}-{max(counts):,}"
        starts = [str(records[0].reported_start or "unknown")]
        for before, after in zip(records, records[1:]):
            if before.reported_start != after.reported_start:
                starts.append(f"{after.reported_start} (changed by {after.time:%b %d %H:%M})")
        info += (f"<div>{escape(oid)} &middot; {count} customers<br>"
                 f"PSE start: {' &rarr; '.join(map(escape, starts))}</div>")
    return (info + "<small>Counts cover entire PSE outages. End times are estimated from snapshots. "
            "Times are clipped to the selection. Map colors include any start corrections.</small>")


def add_playback(m, timeline, events, polygons):
    frames = [[t.strftime("%b %d %H:%M %Z"), t.timestamp(), []] for t in timeline.time]
    for r in events.itertuples():
        frames[r.frame][2].append([r.polygon, r.id, r.city, r.customers, r.planned, r.reported_start])
    # Boundary snapshots may contribute minutes to the heatmap but fall outside playback.
    frames = [f for f in frames if timeline.left.iat[0] <= f[1] < timeline.right.iat[-1]]
    if not frames:
        return
    layer = folium.FeatureGroup(name="Playback", overlay=False, show=False).add_to(m)
    geometry = [geo.geometry.mapping(p) for p in polygons]
    payload = orjson.dumps([geometry, frames]).decode().replace("<", "\\u003c")
    script = (ROOT / "playback.js").read_text(encoding="utf-8")
    m.get_root().script.add_child(folium.Element(
        f"document.addEventListener('DOMContentLoaded', () => ({script})"
        f"({m.get_name()}, {layer.get_name()}, {payload}));"))


def heatmap(title, timeline, regions, polygons, events):
    if not regions:
        raise ValueError("No unplanned polygons to map in the selected region.")
    by_polygon = defaultdict(list)
    for row in events.itertuples():
        if row.customers > 0:
            by_polygon[row.polygon].append(row)
    m = folium.Map(tiles=None, max_zoom=20, control_scale=True)
    folium.TileLayer("OpenStreetMap", control=False, max_zoom=20, max_native_zoom=19).add_to(m)
    bounds = geo.total_bounds(polygons)
    m.fit_bounds([[bounds[1], bounds[0]], [bounds[3], bounds[2]]])
    colors = ["#168475", "#d5b229", "#ed8624", "#d94a45", "#8538a8", "#321950"]
    modes = [("Hours", [1, 6, 24, 48, 72]), ("Outages", [2, 3, 4, 5, 6])]
    features = []
    for area, runs, ids in regions:
        rows = sorted((r for i in ids for r in by_polygon[i]), key=lambda r: r.frame)
        observed, corrected, notes = reconstruct(runs, rows, timeline)
        total = sum(b-a for a, b in corrected)
        info = popup(observed, corrected, notes, rows, timeline)
        features.append({"type": "Feature", "geometry": geo.geometry.mapping(area),
                         "properties": {"Hours": total/3600, "Outages": len(corrected), "info": info}})
    for mode, breaks in modes:
        layer = folium.FeatureGroup(name=mode, overlay=False, show=mode == "Hours").add_to(m)
        def style(feature, mode=mode, breaks=breaks):
            color = colors[sum(feature["properties"][mode] >= b for b in breaks)]
            return {"fillColor": color, "fillOpacity": .68, "weight": .4, "color": color}
        folium.GeoJson({"type": "FeatureCollection", "features": features},
                       style_function=style, smooth_factor=0,
                       highlight_function=lambda f: {"color": "#112337", "weight": 3},
                       popup=folium.GeoJsonPopup(fields=["info"], labels=False,
                                                 min_width=335, max_width=490,
                                                 auto_pan_padding_top_left=[56, 12])).add_to(layer)
    m.get_root().header.add_child(folium.Element("""
    <style>
      .leaflet-popup-content {
        overflow: auto;
        max-width: calc(100vw - 110px);
        max-height: calc(100vh - 100px);
      }
      .outage-resize {
        position: absolute; top: 2px; left: 3px; width: 22px; height: 22px;
        color: #375768; cursor: nw-resize; font: bold 18px/22px Arial;
        text-align: center; touch-action: none; user-select: none;
      }
    </style>"""))
    # Leaflet anchors popups at the bottom, so grow upwards from the top left.
    m.get_root().script.add_child(folium.Element("document.addEventListener('DOMContentLoaded', () => " + m.get_name() + """
    .on('popupopen', ({popup}) => {
      const box = popup.getElement();
      const content = box.querySelector('.leaflet-popup-content');
      const handle = document.createElement('span');
      handle.className = 'outage-resize';
      handle.title = 'Drag to resize';
      handle.textContent = '↖';
      box.append(handle);
      handle.onpointerdown = event => {
        event.preventDefault();
        event.stopPropagation();
        handle.setPointerCapture(event.pointerId);
        const width = content.offsetWidth, height = content.offsetHeight;
        const bounds = box.getBoundingClientRect();
        const margin = parseFloat(box.style.marginLeft) || 0;
        handle.onpointermove = e => {
          const dx = Math.min(width - 280, Math.max(56 - bounds.left, e.clientX - event.clientX));
          const dy = Math.min(height - 120, Math.max(8 - bounds.top, e.clientY - event.clientY));
          content.style.width = width - dx + 'px';
          content.style.height = height - dy + 'px';
          box.style.marginLeft = margin + dx + 'px';
        };
        handle.onlostpointercapture = () => { handle.onpointermove = null; };
      };
      popup.once('remove', () => {
        handle.remove();
        box.style.marginLeft = '';
      });
    }));"""))
    outlines = folium.FeatureGroup(name="Original PSE boundaries", show=False).add_to(m)
    folium.GeoJson(geo.geometry.mapping(geo.GeometryCollection(polygons)), interactive=False,
                   style_function=lambda f: {"fill": False, "weight": 1, "color": "#21344a"}).add_to(outlines)
    add_playback(m, timeline, events, polygons)
    folium.LayerControl(collapsed=False).add_to(m)
    labels = ["<1 / 1", "1-6 / 2", "6-24 / 3", "24-48 / 4", "48-72 / 5", "72+ / 6+"]
    legend = "".join(f"<div><span style='color:{c}'>&#9632;</span> {v}</div>"
                     for c, v in zip(colors, labels))
    if timeline.attrs["gaps"]:
        legend += "<b>Missing snapshots</b><br>Unexplained time is unknown.<br>"
    m.get_root().html.add_child(folium.Element(
        "<div class='outage-legend' style='position:fixed;bottom:32px;left:12px;background:white;padding:12px;"
        "border-radius:8px;z-index:800;font:13px/1.5 Arial;box-shadow:0 1px 9px #0003'>"
        f"<b>{escape(title)}</b><br>Hours / Outages{legend}Click a colored area<br>Drag ↖ to resize</div>"))
    return m
