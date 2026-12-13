#!/usr/bin/env python3
"""Check a local-homepage-brief bundle against the content-pipeline formats.

Usage: python3 check_bundle.py <bundle folder>

The folder holds brief.md, examples/*.json, brief_templates/*.json,
components.md, matrix-row.csv and research-map.json. Prints one line per
problem and exits 1 if there are any.
"""
import csv
import json
import re
import sys
from pathlib import Path

RANGES = {
    "home-hero": (1, 9), "home-trust": (10, 19), "home-intro": (20, 29),
    "home-projects": (30, 39), "home-services": (40, 59), "home-commercial": (60, 69),
    "home-problems": (70, 79), "home-types": (80, 89), "home-why": (90, 99),
    "home-process": (100, 109), "home-pricing": (110, 119), "home-reviews": (120, 129),
    "home-areas": (130, 139), "home-cta": (140, 149), "home-faq": (150, 179),
}
FIELDS = ("id", "vector", "hierarchy", "structure", "connection")


def rows(brief: str):
    out = []
    for line in brief.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.strip().startswith("|") and cells and cells[0].isdigit():
            out.append(cells)
    return out


def main(folder: Path) -> int:
    errs = []
    brief_p = folder / "brief.md"
    if not brief_p.exists():
        print("missing brief.md")
        return 1
    brief = brief_p.read_text()
    if not re.search(r"^\s*\|\s*Vector_ID\s*\|", brief, re.M):
        errs.append("brief.md: no | Vector_ID | table header")
    for label in ("Page:", "Macro context:", "Components:"):
        if label not in brief:
            errs.append(f"brief.md: missing '{label}' header line")
    table = rows(brief)
    if not table:
        errs.append("brief.md: no vector rows")
    ids, comps = [], []
    for r in table:
        if len(r) != 6:
            errs.append(f"brief.md: vector {r[0]} has {len(r)} cells, expected 6")
            continue
        vid, comp = int(r[0]), r[1].strip("`")
        ids.append(r[0]); comps.append(comp)
        lo_hi = RANGES.get(comp)
        if not lo_hi:
            errs.append(f"brief.md: vector {vid} names unknown component '{comp}'")
        elif not lo_hi[0] <= vid <= lo_hi[1]:
            errs.append(f"brief.md: vector {vid} outside {comp}'s range {lo_hi}")
        if not r[4]:
            errs.append(f"brief.md: vector {vid} has no contextual structure")
        for url in re.findall(r"https?://[^\s<]+", r[5]):
            if url.endswith((".", ",")):
                errs.append(f"brief.md: vector {vid} link ends in punctuation: {url}")
    if len(ids) != len(set(ids)):
        errs.append("brief.md: duplicate Vector_IDs")
    used = list(dict.fromkeys(comps))

    m = re.search(r"Components:\s*(.+?)\s*·\s*Vector IDs:\s*(.+)", brief)
    if m:
        listed = [c.strip() for c in m.group(1).split(",")]
        missing = [c for c in used if c not in listed]
        if missing:
            errs.append(f"brief.md: Components line lacks {missing}")
        hdr_ids = [i.strip() for i in m.group(2).split(",")]
        if set(hdr_ids) != set(ids):
            errs.append("brief.md: Vector IDs line doesn't match the table")

    ex_files = list((folder / "examples").glob("*.json"))
    if not ex_files:
        errs.append("examples/: no example JSON")
    for p in ex_files:
        try:
            ex = json.loads(p.read_text())
        except json.JSONDecodeError as e:
            errs.append(f"{p.name}: invalid JSON ({e})"); continue
        for k in ("name", "components", "enabled", "brief", "copy", "notes"):
            if k not in ex:
                errs.append(f"{p.name}: missing '{k}'")
        if ex.get("brief", "").strip() != brief.strip():
            errs.append(f"{p.name}: brief differs from brief.md")

    tdir = folder / "brief_templates"
    for comp in used:
        p = tdir / f"{comp}.json"
        if not p.exists():
            errs.append(f"brief_templates/: missing {comp}.json"); continue
        try:
            vecs = json.loads(p.read_text()).get("vectors") or []
        except json.JSONDecodeError as e:
            errs.append(f"{p.name}: invalid JSON ({e})"); continue
        for v in vecs:
            for f in FIELDS:
                if f not in v:
                    errs.append(f"{p.name}: vector {v.get('id')} missing '{f}'")
            if not str(v.get("id", "")).isdigit():
                errs.append(f"{p.name}: non-numeric id {v.get('id')!r}")
            if v.get("copy_mode") == "template" and not v.get("copy_template"):
                errs.append(f"{p.name}: vector {v.get('id')} is template mode with no copy_template")

    cm = folder / "components.md"
    if cm.exists():
        text = cm.read_text()
        if not re.search(r"^##\s*(PLP|Page)\s*type.*components matrix", text, re.M | re.I):
            errs.append("components.md: no page-type matrix heading")
        for comp in used:
            if not re.search(rf"^##\s+{re.escape(comp)}\s*$", text, re.M):
                errs.append(f"components.md: no '## {comp}' section")
            if not re.search(rf"\|\s*`{re.escape(comp)}`\s*\|[^\n]*✓", text):
                errs.append(f"components.md: matrix has no ✓ row for {comp}")
    else:
        errs.append("missing components.md")

    mr = folder / "matrix-row.csv"
    if mr.exists():
        with mr.open() as f:
            rdr = list(csv.DictReader(f))
        if len(rdr) != 1:
            errs.append(f"matrix-row.csv: expected 1 row, found {len(rdr)}")
        else:
            row = rdr[0]
            for k in ("Primary target keyword", "PLP type", "URL slug", "H1 tag", "Page title", "Meta description"):
                if not (row.get(k) or "").strip():
                    errs.append(f"matrix-row.csv: empty '{k}'")
            try:
                secs = json.loads(row.get("sections_copy_needed_json") or "[]")
                mods = [s.get("module") for s in secs]
                lack = [c for c in used if c not in mods]
                if lack:
                    errs.append(f"matrix-row.csv: sections_copy_needed_json lacks {lack}")
            except json.JSONDecodeError as e:
                errs.append(f"matrix-row.csv: sections_copy_needed_json invalid ({e})")
            vids = [v.strip() for v in (row.get("vector_ids") or "").split(",") if v.strip()]
            if vids and set(vids) != set(ids):
                errs.append("matrix-row.csv: vector_ids don't match the brief")
    else:
        errs.append("missing matrix-row.csv")

    rm = folder / "research-map.json"
    if rm.exists():
        try:
            entries = json.loads(rm.read_text())
            mapped = {str(e.get("vector_id")) for e in entries if "vector_id" in e}
            lack = [i for i in ids if i not in mapped]
            if lack:
                errs.append(f"research-map.json: no entry for vectors {lack}")
        except json.JSONDecodeError as e:
            errs.append(f"research-map.json: invalid JSON ({e})")
    else:
        errs.append("missing research-map.json")

    for e in errs:
        print(e)
    if not errs:
        print(f"ok: {len(ids)} vectors across {len(used)} components")
    return 1 if errs else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(Path(sys.argv[1])))
