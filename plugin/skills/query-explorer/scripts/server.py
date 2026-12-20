# /// script
# requires-python = ">=3.10"
# dependencies = ["duckdb", "fastapi", "uvicorn"]
# ///
"""Query Explorer — the local app over a Query Explorer project.

    uv run server.py [--dir query-explorer] [--port 8095]

A generic engine. It knows the columns every project has (queries, sources,
clusters, low-competition flags, geography) and adds one field, one view and
one distribution per label in the project's taxonomy.json. Filtering, sorting,
aggregation and export are DuckDB queries, so every row stays queryable.

The project database is copied into memory at start, so the pipeline can keep
writing to it while the app is open; the Reload button picks up new data.
"""

import argparse
import csv
import gzip
import io
import json
import math
import sys
from pathlib import Path

import duckdb
import uvicorn
from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--dir", default="query-explorer")
ap.add_argument("--port", type=int, default=8095)
ARGS, _ = ap.parse_known_args()
ROOT = Path(ARGS.dir).resolve()
DB_PATH = ROOT / "data" / "queries.duckdb"
if not DB_PATH.exists():
    sys.exit(f"{DB_PATH} not found — run the pipeline first (qe.py init, add, …)")

# ---- geography for the map: the same Albers USA projection as geo/us_states.json ----

def _conic(p0: float, p1: float):
    p0, p1 = math.radians(p0), math.radians(p1)
    n = (math.sin(p0) + math.sin(p1)) / 2
    c = 1 + math.sin(p0) * (2 * n - math.sin(p0))
    r0 = math.sqrt(c) / n

    def raw(lam, phi):
        r = math.sqrt(max(c - 2 * n * math.sin(phi), 0)) / n
        return r * math.sin(n * lam), r0 - r * math.cos(n * lam)
    return raw


def _projection(parallels, rotate, center, k, tx, ty):
    raw = _conic(*parallels)
    cx, cy = raw(math.radians(center[0]), math.radians(center[1]))

    def project(lon, lat):
        x, y = raw(math.radians(lon + rotate), math.radians(lat))
        return round(tx + k * (x - cx), 1), round(ty - k * (y - cy), 1)
    return project


_K, _TX, _TY = 1300, 487.5, 305          # d3.geoAlbersUsa().scale(1300).translate([487.5, 305])
_LOWER48 = _projection((29.5, 45.5), 96, (-0.6, 38.7), _K, _TX, _TY)
_ALASKA = _projection((55, 65), 154, (-2, 58.5), _K * 0.35, _TX - 0.307 * _K, _TY + 0.201 * _K)
_HAWAII = _projection((8, 18), 157, (-3, 19.9), _K, _TX - 0.205 * _K, _TY + 0.212 * _K)
CITY_XY: dict = {}     # (city, state) -> (x, y)
METRO_XY: dict = {}    # metro title -> (x, y) of its largest place


def _load_places() -> None:
    best = {}
    with gzip.open(HERE / "geo" / "us_places.csv.gz", "rt", encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["kind"] != "city" or not r["lat"]:
                continue
            proj = {"AK": _ALASKA, "HI": _HAWAII}.get(r["state"], _LOWER48)
            xy = proj(float(r["lng"]), float(r["lat"]))
            CITY_XY[(r["name"], r["state"])] = xy
            pop = int(r["population"]) if r["population"] else 0
            if r["cbsa_title"] and pop >= best.get(r["cbsa_title"], (-1,))[0]:
                best[r["cbsa_title"]] = (pop, xy)
    METRO_XY.update({k: v[1] for k, v in best.items()})


_load_places()

app = FastAPI(title="Query Explorer")
con = duckdb.connect()
S: dict = {}          # the schema in force, rebuilt on every load


def load() -> None:
    """Copy the project into memory as one wide `rows` table and derive the schema."""
    tax_path = ROOT / "taxonomy.json"
    tax = json.loads(tax_path.read_text()) if tax_path.exists() else {"fields": []}
    label_fields = [f for f in tax.get("fields", []) if f.get("key")]
    expanded = []
    for f in label_fields:
        f.setdefault("label", f["key"].replace("_", " ").capitalize())
        f.setdefault("type", "enum")
        expanded.append(f)
        if f["type"] == "enum" and any(isinstance(v, dict) and v.get("subcategories") for v in f.get("values", [])):
            f["tree"] = True
            expanded.append({"key": f["key"] + "_sub", "label": f.get("sub_label", "Subcategory"),
                             "type": "enum", "sub_of": f["key"]})
    label_fields = expanded

    con.execute(f"ATTACH '{DB_PATH}' AS src (READ_ONLY)")
    try:
        # A project built by an older version of the pipeline may lack newer tables or
        # columns. Stand in an empty one so the app still opens.
        have = {}
        for t, c in con.execute("SELECT table_name, column_name FROM duckdb_columns() WHERE database_name = 'src'").fetchall():
            have.setdefault(t, set()).add(c)

        def table(name: str, cols: list) -> str:
            if name in have and all(c in have[name] for c in cols):
                return f"src.{name}"
            got = have.get(name, set())
            sel = ", ".join(c if c in got else f"NULL::VARCHAR AS {c}" for c in cols)
            return f"(SELECT {sel} FROM src.{name})" if name in have else \
                   "(SELECT " + ", ".join(f"NULL::VARCHAR AS {c}" for c in cols) + " WHERE false)"

        extras = table("serp_extras", ["query", "paa", "related", "local_pack", "ai_overview", "ai_sources"])
        # a project whose needs table is still keyed by "topic" (not yet opened by qe.py since the rename)
        need_cols = ["cluster", "nudge", "motivation", "friction", "task"]
        if "topic" in have.get("needs", set()):
            got = have["needs"]
            sel = ", ".join(c if c in got else f"NULL::VARCHAR AS {c}" for c in need_cols[1:])
            needs = f"(SELECT topic AS cluster, {sel} FROM src.needs)"
        else:
            needs = table("needs", need_cols)
        pivots = "".join(f", max(value) FILTER (field = '{f['key']}') AS {f['key']}" for f in label_fields)
        label_cols = "".join(f", l.{f['key']}" for f in label_fields)
        con.execute(f"""
            CREATE OR REPLACE TABLE rows AS
            WITH s AS (
                SELECT query, string_agg(DISTINCT source, '+' ORDER BY source) AS sources,
                       string_agg(DISTINCT nullif(seed, ''), ' | ' ORDER BY nullif(seed, '')) AS seeds
                FROM src.query_sources GROUP BY 1),
            t AS (
                SELECT query, string_agg(domain, ', ' ORDER BY position) FILTER (position <= 5) AS top_domains
                FROM src.serp_organic GROUP BY 1),
            l AS (SELECT query{pivots} FROM src.labels GROUP BY 1)
            SELECT q.query, q.status, q.cut_reason, q.volume, q.difficulty, q.cpc,
                   s.sources, s.seeds,
                   c.cluster, c.cluster_size,
                   -- the cluster is named after its top query, so that query is the primary one
                   CASE WHEN c.cluster IS NULL THEN NULL
                        WHEN q.query = c.cluster THEN 'primary' ELSE 'secondary' END AS role,
                   sp.query IS NOT NULL AS serp_fetched,
                   lc.low_competition, lc.low_competition_vetted, lc.low_competition_domains,
                   cc.low_competition AS cluster_low_competition,
                   sp.has_ai_overview, sp.has_local_pack, sp.paa_count, sp.ads_count,
                   sp.features AS serp_features, t.top_domains,
                   x.paa AS people_also_ask, x.related AS related_searches,
                   x.ai_overview AS ai_overview_text, x.ai_sources AS ai_overview_sources,
                   n.nudge, n.motivation, n.friction, n.task,
                   g.place_raw AS place, g.city, g.state, g.county, g.metro,
                   g.city_population, g.metro_population, g.geo_match, g.location_class
                   {label_cols}
            FROM src.queries q
            LEFT JOIN s USING (query) LEFT JOIN src.clusters c USING (query)
            LEFT JOIN src.serps sp USING (query) LEFT JOIN t USING (query)
            LEFT JOIN {extras} x USING (query)
            LEFT JOIN src.low_competition lc USING (query)
            LEFT JOIN src.cluster_competition cc ON cc.cluster = c.cluster
            LEFT JOIN src.geo g USING (query) LEFT JOIN l USING (query)
            LEFT JOIN {needs} n ON n.cluster = coalesce(c.cluster, q.query)
        """)
        con.execute("""
            CREATE OR REPLACE TABLE ranks AS
            SELECT o.query, o.position AS rank_position, o.site, d.age_years AS site_age
            FROM src.serp_organic o LEFT JOIN src.domains d ON d.domain = o.site
            WHERE o.position <= 10 AND o.site <> ''""")
    finally:
        con.execute("DETACH src")

    has = lambda col: con.execute(f"SELECT count({col}) FROM rows").fetchone()[0] > 0   # noqa: E731
    lab = [(f["key"], f["label"], f["key"], "enum" if f["type"] == "enum" else "text") for f in label_fields]
    multi = [f for f in label_fields if f["type"] == "multi"]
    # the taxonomy view draws the first enum label as a tree: category > subcategory > cluster
    tree_field = next((f for f in label_fields if f.get("tree")), None) or \
        next((f for f in label_fields if f["type"] == "enum" and not f.get("sub_of")), None)
    # filterable fields: (key, label, sql column, type)
    fields = [("query", "Query", "query", "text")] + lab + [
        ("low_competition", "Low competition", "low_competition", "bool"),
        ("cluster_low_competition", "Low-competition cluster", "cluster_low_competition", "bool"),
        ("low_competition_vetted", "Low competition (vetted domain)", "low_competition_vetted", "bool"),
        ("low_competition_domains", "Low-competition domains", "low_competition_domains", "text"),
        # several statements per cluster ("a | b"), so these filter by "contains", like a multi-value label
        ("motivation", "Motivation / user need", "motivation", "text"),
        ("nudge", "Intrinsic nudge", "nudge", "text"),
        ("friction", "Friction", "friction", "text"),
        ("task", "Task", "task", "text"),
        ("status", "Status", "status", "enum"),
        ("cut_reason", "Cut reason", "cut_reason", "enum"),
        ("sources", "Found by", "sources", "enum"),
        ("seeds", "Seed", "seeds", "text"),
        ("volume", "Volume / mo", "volume", "num"),
        ("kd", "Keyword difficulty", "difficulty", "num"),
        ("cpc", "Cost per click", "cpc", "num"),
        ("cluster", "Cluster", "cluster", "text"),
        ("role", "Role in cluster", "role", "enum"),
        ("cluster_size", "Cluster size", "cluster_size", "num"),
        ("serp_fetched", "SERP fetched", "serp_fetched", "bool"),
        ("top_domains", "Top domains", "top_domains", "text"),
        ("serp_features", "SERP features", "serp_features", "text"),
        ("ai_overview_text", "AI Overview text", "ai_overview_text", "text"),
        ("ai_overview_sources", "AI Overview sources", "ai_overview_sources", "text"),
        ("people_also_ask", "People also ask", "people_also_ask", "text"),
        ("related_searches", "Related searches", "related_searches", "text"),
        ("ai_overview", "AI Overview", "has_ai_overview", "bool"),
        ("local_pack", "Local pack", "has_local_pack", "bool"),
        ("paa_count", "People-also-ask count", "paa_count", "num"),
        ("ads_count", "Ads count", "ads_count", "num"),
        ("location_class", "Location type", "location_class", "enum"),
        ("place", "Place named", "place", "text"),
        ("city", "City", "city", "text"),
        ("state", "State", "state", "enum"),
        ("county", "County", "county", "text"),
        ("metro", "Metro", "metro", "text"),
        ("city_population", "City population", "city_population", "num"),
        ("metro_population", "Metro population", "metro_population", "num"),
        ("geo_match", "Geo match type", "geo_match", "enum"),
    ]
    geo = has("geo_match") or has("city") or has("state")
    # query view columns: (key, label, sql, format, tooltip sql)
    qcols = [("query", "Query", "query", "text", None), ("cluster", "Cluster", "cluster", "dim", None),
             ("role", "Role", "role", "dim", None)]
    qcols += [(k, label, k, "dim", None) for k, label, _, _ in lab[:4]]
    if geo:
        qcols.append(("metro", "Metro", "coalesce(metro, state)", "dim", "place || ' — ' || geo_match"))
    # where each query was found stays a filter and a view; it is not worth a column on every row
    qcols += [("volume", "Searches / mo", "volume", "vol", None),
              ("kd", "Difficulty", "difficulty", "kd", None),
              ("cpc", "Cost / click", "cpc", "money", None),
              ("low_competition", "Competition", "low_competition", "flag", "low_competition_domains"),
              ("serp", "SERP", "serp_fetched", "bool",
               "'Top: ' || top_domains || coalesce(' · Features: ' || nullif(serp_features, ''), '')"
               " || coalesce(' · People also ask: ' || people_also_ask, '')")]

    views = [("cluster", "Clusters", [("coalesce(cluster, '(no SERP yet)')", "cluster", "Cluster")])]
    for f in label_fields:
        k, label = f["key"], f["label"]
        if f.get("sub_of"):
            continue                                     # shown beside its category, not alone
        if f.get("tree"):
            sub = next(x for x in label_fields if x.get("sub_of") == k)
            views.append((k, label, [(f"coalesce({k}, '(unlabeled)')", k, label)]))
            views.append((f"{k}_tree", f"{label} › {sub['label']}",
                          [(f"coalesce({k}, '(unlabeled)')", k, label),
                           (f"coalesce({sub['key']}, '')", sub["key"], sub["label"])]))
        elif f["type"] == "enum":
            views.append((k, label, [(f"coalesce({k}, '(unlabeled)')", k, label)]))
    # A multi-value label holds several values per query ("a | b"). Its view counts a query
    # once under each value it carries, so the rows add up to more than the total.
    view_sources = {}
    for f in multi:
        k = f["key"]
        views.append((k, f["label"], [(f"{k}__item", k, f["label"])]))
        view_sources[k] = (f"(SELECT *, unnest(string_split({k}, ' | ')) AS {k}__item FROM rows {{where}})", None)
    # Who ranks: read straight off the stored results, no labeling involved.
    if has("serp_features") or con.execute("SELECT count(*) FROM ranks").fetchone()[0]:
        views.append(("site", "Ranking sites", [("site", "site", "Site")]))
        view_sources["site"] = (
            "(SELECT r.*, k.site, k.rank_position, k.site_age FROM rows r JOIN ranks k USING (query) {where})",
            [("n", "Queries it ranks for", "count(DISTINCT query)", "num", "true"),
             ("clusters", "Clusters", "count(DISTINCT cluster)", "num", None),
             ("position", "Avg position", "round(avg(rank_position), 1)", "num1", None),
             ("volume", "Searches / mo of those", "sum(volume)", "vol", None),
             ("age", "Site age (years)", "max(site_age)", "num1", None),
             ("top_query", "Top query", "arg_max(query, coalesce(volume, 0))", "text", None)])
    known = {k: (label, col) for k, label, col, _ in fields}
    for combo in tax.get("views", []):                       # project-defined cross views
        if all(k in known for k in combo):
            views.append(("_".join(combo), " × ".join(known[k][0] for k in combo),
                          [(f"coalesce(CAST({known[k][1]} AS VARCHAR), '(none)')", k, known[k][0]) for k in combo]))
    if has("motivation") or has("nudge") or has("friction") or has("task"):
        # The stack ranks. One search is rarely one need, so a cluster can carry several statements of a
        # kind ("a | b", most-served first); each view counts a query under every statement it carries.
        def exploded(kinds: list) -> str:
            src = "rows {where}"
            for kd in kinds:
                src = (f"(SELECT *, unnest(string_split(coalesce({kd}, '(none)'), ' | ')) AS {kd}__item FROM {src})")
            return src
        need_views = [("motivation", "Motivations", "Motivation / user need"), ("nudge", "Nudges", "Intrinsic nudge"),
                      ("friction", "Frictions", "Friction")] + ([("task", "Tasks", "Task")] if has("task") else [])
        for k, plural, label in need_views:
            views.append((k, plural, [(f"{k}__item", k, label)]))
            view_sources[k] = (exploded([k]), None)
        if has("task"):
            views.append(("motivation_task", "Motivation × Task", [("motivation__item", "motivation", "Motivation / user need"),
                                                                   ("task__item", "task", "Task")]))
            view_sources["motivation_task"] = (exploded(["motivation", "task"]), None)
        views.append(("cluster_needs", "Clusters with needs",
                      [("coalesce(cluster, query)", "cluster", "Cluster"),
                       ("coalesce(nudge, '')", "nudge", "Intrinsic nudge"),
                       ("coalesce(motivation, '')", "motivation", "Motivation / user need"),
                       ("coalesce(friction, '')", "friction", "Friction"),
                       *([("coalesce(task, '')", "task", "Task")] if has("task") else [])]))
    if geo:
        views.append(("metro", "Metros", [("coalesce(metro, state, '(' || location_class || ')')", "metro", "Metro")]))
    views.append(("sources", "Found by", [("sources", "sources", "Found by")]))

    label_keys = {k for k, _, _, _ in lab}
    view_groups = {}
    for key, _, keys in views:
        aliases = {alias for _, alias, _ in keys}
        view_groups[key] = ("needs" if aliases & {"motivation", "nudge", "friction", "task"} else
                            "serp" if aliases & {"site"} else
                            "places" if aliases & {"metro", "city", "state"} else
                            "labels" if aliases & label_keys else "core")

    # a view whose rows are places also gets a map
    view_maps = {}
    for key, _, keys in views:
        aliases = [alias for _, alias, _ in keys]
        kind = next((k for k in ("metro", "city", "state") if k in aliases), None)
        if kind and geo:
            view_maps[key] = kind

    S.clear()
    S.update(
        view_maps=view_maps, view_groups=view_groups, view_sources=view_sources, tree_field=tree_field,
        fields_raw=label_fields,
        title=tax.get("title") or f"Query Explorer — {ROOT.parent.name}",
        fields=fields, field_map={k: (col, kind) for k, _, col, kind in fields},
        labels={k: label for k, label, _, _ in fields},
        query_columns=qcols, views=views, view_map={k: keys for k, _, keys in views},
        # aggregate columns: (key, label, sql, format, filter for the hover list)
        aggregates=[
            ("n", "Queries", "count(*)", "num", "true"),
            ("volume", "Searches / mo", "sum(volume)", "vol", None),
            ("share", "Share of volume", "round(100.0 * sum(volume) / nullif(sum(sum(volume)) OVER (), 0), 1)", "pct1", None),
            *([("clusters", "Clusters", "count(DISTINCT coalesce(cluster, query))", "num", None)] if has("motivation") or has("task") else []),
            ("kd", "Typical difficulty", "median(difficulty)", "kd", None),
            ("cpc", "Avg cost / click", "round(avg(cpc), 2)", "money", None),
            ("serps", "SERPs", "count(*) FILTER (serp_fetched)", "num", None),
            ("low_competition", "Low competition", "count(*) FILTER (low_competition)", "num", "low_competition"),
            ("low_competition_pct", "Low-comp %",
             "round(100.0 * count(*) FILTER (low_competition) / nullif(count(low_competition), 0))", "pct", None),
            ("top_query", "Top query", "arg_max(query, coalesce(volume, 0))", "text", None),
        ],
        summary=[
            ("queries", "count(*)", "num"),
            ("searches / mo", "coalesce(sum(volume), 0)", "vol"),
            ("clusters", "count(DISTINCT cluster)", "num"),
            ("SERPs fetched", "count(*) FILTER (serp_fetched)", "num"),
            ("low competition", "count(*) FILTER (low_competition)", "num"),
            ("low-competition clusters", "count(DISTINCT cluster) FILTER (cluster_low_competition)", "num"),
            ("typical difficulty", "median(difficulty)", "kd"),
            ("average cost per click", "round(avg(cpc), 2)", "money"),
        ],
        distributions=[(k, 6) for k, _, _, kind in lab if kind == "enum"][:5]
                      + [("sources", 5)] + ([("location_class", 5)] if geo else [])
                      + [("status", 3)],
        default_rules=[{"field": "status", "op": "is", "value": "active"}],
        # one-click toggles above the rule list
        quick_filters=[{"label": "Low competition", "field": "low_competition", "op": "is_true", "value": ""},
                       {"label": "Low-competition clusters", "field": "cluster_low_competition", "op": "is_true", "value": ""},
                       {"label": "Primary queries only", "field": "role", "op": "is", "value": "primary"}],
    )


load()

TEXT_OPS = {
    "contains":      lambda c: (f"lower({c}) LIKE ?", lambda v: [f"%{v.lower()}%"]),
    "not_contains":  lambda c: (f"(lower({c}) NOT LIKE ? OR {c} IS NULL)", lambda v: [f"%{v.lower()}%"]),
    "is":            lambda c: (f"lower({c}) = ?", lambda v: [v.lower()]),
    "is_not":        lambda c: (f"(lower({c}) <> ? OR {c} IS NULL)", lambda v: [v.lower()]),
    "starts_with":   lambda c: (f"lower({c}) LIKE ?", lambda v: [f"{v.lower()}%"]),
    "ends_with":     lambda c: (f"lower({c}) LIKE ?", lambda v: [f"%{v.lower()}"]),
    "regex":         lambda c: (f"regexp_matches(lower({c}), ?)", lambda v: [v.lower()]),
    "not_regex":     lambda c: (f"NOT regexp_matches(lower(coalesce({c},'')), ?)", lambda v: [v.lower()]),
}
NUM_OPS = {"eq": "=", "neq": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


def rule_sql(rule: dict) -> tuple[str, list]:
    """Compile one {field, op, value} rule into SQL + bound args."""
    field = S["field_map"].get(rule.get("field"))
    if not field:
        return "", []
    col, kind = field
    op, val = rule.get("op") or "", rule.get("value")

    if kind == "bool":
        return {"is_true": (col, []), "is_false": (f"NOT coalesce({col}, false)", [])}.get(op, ("", []))
    if op == "is_empty":
        return (f"{col} IS NULL", []) if kind == "num" else (f"({col} IS NULL OR {col} = '')", [])
    if op == "is_not_empty":
        return (f"{col} IS NOT NULL", []) if kind == "num" else (f"({col} IS NOT NULL AND {col} <> '')", [])
    if kind == "num":
        try:
            if op == "between":
                return f"({col} >= ? AND {col} <= ?)", [float(val[0]), float(val[1])]
            return (f"{col} {NUM_OPS[op]} ?", [float(val)]) if op in NUM_OPS else ("", [])
        except (TypeError, ValueError, IndexError):
            return "", []
    if kind == "enum" and op in ("is_any_of", "is_none_of"):
        if not isinstance(val, list) or not val:
            return "", []
        marks = ", ".join("?" for _ in val)
        if op == "is_any_of":
            return f"{col} IN ({marks})", list(val)
        return f"({col} NOT IN ({marks}) OR {col} IS NULL)", list(val)
    builder = TEXT_OPS.get(op)     # text ops also serve enums for is / is_not
    if not builder or val in (None, ""):
        return "", []
    clause, argfn = builder(col)
    return clause, argfn(str(val))


def build_where(params: dict) -> tuple[str, list]:
    try:
        spec = json.loads(params.get("filters") or "{}")
    except (json.JSONDecodeError, TypeError):
        return "", []
    joiner = " OR " if spec.get("match") == "any" else " AND "
    parts, args = [], []
    for r in spec.get("rules") or []:
        clause, a = rule_sql(r)
        if clause:
            parts.append(f"({clause})")
            args += a
    return (" WHERE " + joiner.join(parts), args) if parts else ("", [])


def source_for(group: str, where: str) -> tuple[str, str]:
    """-> (FROM target, WHERE clause) for a view. Most views read `rows`; a view with its own
    source (an exploded multi-value label, ranking sites) applies the filter inside it."""
    src = S["view_sources"].get(group, (None, None))[0]
    return (src.format(where=where), "") if src else ("rows", where)


def tip_list(cond: str) -> str:
    """SQL for the top-20 queries (by volume) matching `cond`, as hover text."""
    lst = f"list(query ORDER BY volume DESC NULLS LAST) FILTER ({cond})"
    return (f"CASE WHEN count(*) FILTER ({cond}) > 20 "
            f"THEN array_to_string(({lst})[1:20], ', ') || ' … +' || (count(*) FILTER ({cond}) - 20) || ' more' "
            f"ELSE array_to_string({lst}, ', ') END")


def select_for(group: str, tips: bool = True):
    """-> (select list, column specs, group-by clause, sortable map)."""
    cols, parts, sortable = [], [], {}
    if not group:
        for key, label, sql, fmt, tip in S["query_columns"]:
            spec = {"key": key, "label": label, "fmt": fmt}
            parts.append(f"{sql} AS c_{key}")
            sortable[key] = sql
            cols.append(spec)
            if tip and tips:
                spec["tip"] = f"{key}__tip"
                cols.append({"key": f"{key}__tip", "hidden": True})
                parts.append(f"{tip} AS t_{key}")
        return ", ".join(parts), cols, "", sortable
    keys = S["view_map"][group]
    for sql, alias, label in keys:
        cols.append({"key": alias, "label": label, "fmt": "text"})
        parts.append(f"{sql} AS g_{alias}")
        sortable[alias] = f"g_{alias}"
    for key, label, sql, fmt, tip in (S["view_sources"].get(group, (None, None))[1] or S["aggregates"]):
        spec = {"key": key, "label": label, "fmt": fmt}
        parts.append(f"{sql} AS a_{key}")
        sortable[key] = f"a_{key}"
        cols.append(spec)
        if tip and tips:
            spec["tip"] = f"{key}__tip"
            cols.append({"key": f"{key}__tip", "hidden": True})
            parts.append(f"{tip_list(tip)} AS t_{key}")
    gb = " GROUP BY " + ", ".join(str(i + 1) for i in range(len(keys)))
    return ", ".join(parts), cols, gb, sortable


@app.get("/api/schema")
def get_schema():
    fields = []
    for key, label, col, kind in S["fields"]:
        f = {"key": key, "label": label, "type": kind}
        if kind == "enum":
            f["values"] = [r[0] for r in con.execute(
                f"SELECT {col} FROM rows WHERE {col} IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC").fetchall()]
        fields.append(f)
    return {"title": S["title"], "fields": fields,
            "views": [{"key": k, "label": label, "map": S["view_maps"].get(k), "group": S["view_groups"].get(k)}
                      for k, label, _ in S["views"]],
            "default_rules": S["default_rules"], "quick_filters": S["quick_filters"],
            "taxonomy": bool(S["tree_field"]),
            "total": con.execute("SELECT count(*) FROM rows").fetchone()[0]}


@app.post("/api/reload")
def reload():
    load()
    return get_schema()


@app.get("/api/query")
def query(request: Request, limit: int = Query(100, le=1000), offset: int = 0,
          sort: str = "volume", dir: str = "desc", group: str = ""):
    if group and group not in S["view_map"]:
        return JSONResponse({"error": f"unknown view '{group}'"}, status_code=400)
    where, args = build_where(dict(request.query_params))
    direction = "ASC" if dir == "asc" else "DESC"
    select, cols, gb, sortable = select_for(group)
    order = sortable.get(sort) or sortable.get("volume") or sortable.get("n")
    src, w = source_for(group, where)
    rows = con.execute(
        f"SELECT {select} FROM {src} {w}{gb} ORDER BY {order} {direction} NULLS LAST, 1 LIMIT ? OFFSET ?",
        args + [limit, offset]).fetchall()
    if group:
        keysql = ", ".join(sql for sql, _, _ in S["view_map"][group])
        total = con.execute(f"SELECT count(*) FROM (SELECT {keysql} FROM {src} {w}{gb})", args).fetchone()[0]
    else:
        total = con.execute(f"SELECT count(*) FROM rows {where}", args).fetchone()[0]
    srow = con.execute("SELECT " + ", ".join(sql for _, sql, _ in S["summary"]) + f" FROM rows {where}", args).fetchone()
    return {"columns": cols, "rows": [list(r) for r in rows], "total": total,
            "summary": [{"label": label, "value": v, "fmt": fmt} for (label, _, fmt), v in zip(S["summary"], srow)],
            "distributions": distributions(where, args)}


@app.get("/api/tree")
def tree(request: Request):
    """The taxonomy as a tree over the filtered set: category > subcategory > cluster.
    Every category and subcategory in taxonomy.json is returned, empty ones included."""
    f = S["tree_field"]
    if not f:
        return JSONResponse({"error": "this project has no taxonomy yet"}, status_code=400)
    k = f["key"]
    sub = f"{k}_sub" if f.get("tree") else None
    where, args = build_where(dict(request.query_params))
    rows = con.execute(f"""
        SELECT coalesce({k}, ''), {f"coalesce({sub}, '')" if sub else "''"}, coalesce(cluster, query),
               count(*), coalesce(sum(volume), 0), count(*) FILTER (low_competition), count(low_competition)
        FROM rows {where} GROUP BY 1, 2, 3""", args).fetchall()

    def blank(name, description=""):
        return {"name": name, "description": description, "n": 0, "clusters": 0, "volume": 0,
                "low": 0, "assessed": 0, "items": [], "children": []}

    nodes, index = [], {}
    for v in f.get("values", []):
        v = v if isinstance(v, dict) else {"value": v}
        node = blank(v["value"], v.get("description", ""))
        for x in v.get("subcategories", []) or []:
            x = x if isinstance(x, dict) else {"value": x}
            child = blank(x["value"], x.get("description", ""))
            node["children"].append(child)
            index[(v["value"], x["value"])] = child
        nodes.append(node)
        index[(v["value"], "")] = node
    for cat, sb, cluster, n, vol, low, assessed in rows:
        if (cat, "") not in index:                       # unlabeled, or a value no longer in the taxonomy
            index[(cat, "")] = blank(cat or "(unlabeled)")
            nodes.append(index[(cat, "")])
        top = index[(cat, "")]
        leaf = index.get((cat, sb))
        if leaf is None:
            leaf = blank(sb)
            top["children"].append(leaf)
            index[(cat, sb)] = leaf
        for node in ([top] if leaf is top else [top, leaf]):
            node["n"] += n
            node["clusters"] += 1
            node["volume"] += vol
            node["low"] += low
            node["assessed"] += assessed
        leaf["items"].append({"name": cluster, "n": n, "volume": vol, "low": low})
    for node in index.values():
        node["items"].sort(key=lambda i: (-i["volume"], -i["n"], i["name"]))
        node["more"] = max(0, len(node["items"]) - 25)
        node["items"] = node["items"][:25]
    return {"field": k, "sub_field": sub, "label": f["label"],
            "sub_label": next((x["label"] for x in S["fields_raw"] if x.get("sub_of") == k), "Subcategory"),
            "total_volume": sum(n["volume"] for n in nodes), "total_n": sum(n["n"] for n in nodes), "nodes": nodes}


@app.get("/api/states")
def states():
    return FileResponse(HERE / "geo" / "us_states.json", media_type="application/json")


@app.get("/api/map")
def map_data(request: Request, group: str = ""):
    """The filtered set aggregated by place, with map coordinates. States come back as
    regions to shade; metros and cities as points to size."""
    kind = S["view_maps"].get(group)
    if not kind:
        return JSONResponse({"error": "this view has no map"}, status_code=400)
    where, args = build_where(dict(request.query_params))
    place = {"state": "state", "metro": "metro", "city": "city"}[kind]
    keys = "city, state" if kind == "city" else place
    cond = f"{place} IS NOT NULL" if not where else f"({where[7:]}) AND {place} IS NOT NULL"
    rows = con.execute(f"""
        SELECT {keys}, count(*) AS n, coalesce(sum(volume), 0) AS volume,
               count(*) FILTER (low_competition) AS low, count(low_competition) AS assessed
        FROM rows WHERE {cond} GROUP BY {keys} ORDER BY volume DESC, n DESC""", args).fetchall()
    total = con.execute(f"SELECT count(*), coalesce(sum(volume), 0) FROM rows {where}", args).fetchone()
    items, unplaced = [], 0
    for r in rows:
        if kind == "city":
            (city, st), rest = r[:2], r[2:]
            label, value, xy = f"{city}, {st}", city, CITY_XY.get((city, st))
        else:
            label, rest = r[0], r[1:]
            value, xy = label, (METRO_XY.get(label) if kind == "metro" else None)
        item = {"label": label, "value": value, "n": rest[0], "volume": rest[1],
                "low": rest[2], "assessed": rest[3]}
        if kind != "state":
            if not xy:
                unplaced += 1
                continue
            item["x"], item["y"] = xy
        items.append(item)
    placed_n = sum(i["n"] for i in items)
    return {"kind": kind, "field": place, "items": items[:600], "more": max(0, len(items) - 600),
            "unplaced": unplaced, "placed_queries": placed_n, "total_queries": total[0],
            "placed_volume": sum(i["volume"] for i in items), "total_volume": total[1]}


def distributions(where: str, args: list) -> list:
    """Top-N breakdown per dimension over the filtered set, plus an 'other' bucket."""
    out = []
    for key, topn in S["distributions"]:
        col = S["field_map"][key][0]
        rows_ = con.execute(f"SELECT coalesce({col}, '(none)'), count(*), sum(volume) FROM rows {where} "
                            "GROUP BY 1 ORDER BY 2 DESC, 1", args).fetchall()
        items = [{"k": r[0], "n": r[1], "vol": r[2] or 0} for r in rows_[:topn]]
        if len(rows_) > topn:
            items.append({"k": f"{len(rows_) - topn} other", "other": True,
                          "n": sum(r[1] for r in rows_[topn:]), "vol": sum((r[2] or 0) for r in rows_[topn:])})
        out.append({"field": key, "label": S["labels"][key], "total": sum(r[1] for r in rows_),
                    "distinct": len(rows_), "items": items})
    return out


@app.get("/api/queries")
def queries_text(request: Request, sort: str = "volume", dir: str = "desc"):
    """The full filtered query list as plain text — feeds the copy button."""
    where, args = build_where(dict(request.query_params))
    _, _, _, sortable = select_for("")
    direction = "ASC" if dir == "asc" else "DESC"
    rows_ = con.execute(f"SELECT query FROM rows {where} ORDER BY {sortable.get(sort, 'volume')} "
                        f"{direction} NULLS LAST, 1", args).fetchall()
    return PlainTextResponse("\n".join(r[0] for r in rows_))


@app.get("/api/export")
def export(request: Request, sort: str = "volume", dir: str = "desc", group: str = ""):
    """The full filtered set as CSV — not just the visible page."""
    if group and group not in S["view_map"]:
        return JSONResponse({"error": f"unknown view '{group}'"}, status_code=400)
    where, args = build_where(dict(request.query_params))
    direction = "ASC" if dir == "asc" else "DESC"
    select, cols, gb, sortable = select_for(group, tips=False)
    if group:
        src, w = source_for(group, where)
        sql = f"SELECT {select} FROM {src} {w}{gb} ORDER BY {sortable.get(sort, 'a_volume')} {direction} NULLS LAST, 1"
        header = [c["key"] for c in cols]
    else:
        sql = f"SELECT * FROM rows {where} ORDER BY {sortable.get(sort, 'volume')} {direction} NULLS LAST, 1"
        header = None
    rel = con.execute(sql, args)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header or [d[0] for d in rel.description])
    w.writerows(rel.fetchall())
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="queries_{group or "all"}.csv"'})


@app.get("/")
def index():
    return FileResponse(HERE / "index.html")


if __name__ == "__main__":
    n = con.execute("SELECT count(*) FROM rows").fetchone()[0]
    print(f"\n  {S['title']} — {n:,} queries\n  http://127.0.0.1:{ARGS.port}\n")
    uvicorn.run(app, host="127.0.0.1", port=ARGS.port, log_level="warning")
