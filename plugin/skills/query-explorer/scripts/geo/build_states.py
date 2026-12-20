"""Build geo/us_states.json — the state outlines the explorer's map draws.

    python3 geo/build_states.py /path/to/states-albers-10m.json

One-time job; the output is committed. Source: us-atlas v3 (ISC licence), built
from US Census Bureau cartographic boundary files, already projected with
d3.geoAlbersUsa().scale(1300).translate([487.5, 305]) onto a 975 x 610 canvas —
the same projection server.py applies to place coordinates.

Output: {"viewBox": [975, 610], "states": {"CA": {"name": …, "d": "<svg path>", "c": [x, y]}}}
"""

import json
import sys
from pathlib import Path

FIPS = {"01": "AL", "02": "AK", "04": "AZ", "05": "AR", "06": "CA", "08": "CO", "09": "CT", "10": "DE",
        "11": "DC", "12": "FL", "13": "GA", "15": "HI", "16": "ID", "17": "IL", "18": "IN", "19": "IA",
        "20": "KS", "21": "KY", "22": "LA", "23": "ME", "24": "MD", "25": "MA", "26": "MI", "27": "MN",
        "28": "MS", "29": "MO", "30": "MT", "31": "NE", "32": "NV", "33": "NH", "34": "NJ", "35": "NM",
        "36": "NY", "37": "NC", "38": "ND", "39": "OH", "40": "OK", "41": "OR", "42": "PA", "44": "RI",
        "45": "SC", "46": "SD", "47": "TN", "48": "TX", "49": "UT", "50": "VT", "51": "VA", "53": "WA",
        "54": "WV", "55": "WI", "56": "WY"}

topo = json.load(open(sys.argv[1]))
sx, sy = topo.get("transform", {}).get("scale", [1, 1])
tx, ty = topo.get("transform", {}).get("translate", [0, 0])
arcs = []
for arc in topo["arcs"]:                      # delta-encoded, quantized
    x = y = 0
    pts = []
    for dx, dy in arc:
        x += dx
        y += dy
        pts.append((x * sx + tx, y * sy + ty))
    arcs.append(pts)


def ring(indexes):
    pts = []
    for i in indexes:
        a = arcs[i] if i >= 0 else arcs[~i][::-1]
        pts += a[1:] if pts else a
    return pts


states = {}
for g in topo["objects"]["states"]["geometries"]:
    abbr = FIPS.get(g["id"])
    if not abbr:
        continue
    polys = g["arcs"] if g["type"] == "MultiPolygon" else [g["arcs"]]
    d, biggest = [], []
    for poly in polys:
        for r in poly:
            pts = ring(r)
            d.append("M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + "Z")
            if len(pts) > len(biggest):
                biggest = pts
    # label point: area centroid of the largest ring (a bounding-box centre lands in the sea for Florida)
    area = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(biggest, biggest[1:] + biggest[:1]):
        f = x0 * y1 - x1 * y0
        area += f
        cx += (x0 + x1) * f
        cy += (y0 + y1) * f
    states[abbr] = {"name": g["properties"]["name"], "d": "".join(d),
                    "c": [round(cx / (3 * area), 1), round(cy / (3 * area), 1)]}

out = Path(__file__).resolve().parent / "us_states.json"
out.write_text(json.dumps({"viewBox": [975, 610], "states": states}, separators=(",", ":")))
print(f"{len(states)} states -> {out.name} ({out.stat().st_size // 1024} KB)")
