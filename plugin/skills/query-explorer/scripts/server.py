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
import io
import json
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

app = FastAPI(title="Query Explorer")
con = duckdb.connect()
S: dict = {}          # the schema in force, rebuilt on every load


def load() -> None:
    """Copy the project into memory as one wide `rows` table and derive the schema."""
    tax_path = ROOT / "taxonomy.json"
    tax = json.loads(tax_path.read_text()) if tax_path.exists() else {"fields": []}
    label_fields = [f for f in tax.get("fields", []) if f.get("key")]
    for f in label_fields:
        f.setdefault("label", f["key"].replace("_", " ").capitalize())
        f.setdefault("type", "enum")

    con.execute(f"ATTACH '{DB_PATH}' AS src (READ_ONLY)")
    try:
        meta = dict(con.execute("SELECT key, value FROM src.meta").fetchall())
        by = meta.get("needs_by", "cluster")
        valid = by == "cluster" or by in {f["key"] for f in label_fields}
        topic = "coalesce(c.cluster, q.query)" if by == "cluster" or not valid else f"l.{by}"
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
                   sp.query IS NOT NULL AS serp_fetched,
                   lc.low_competition, lc.low_competition_vetted, lc.low_competition_domains,
                   cc.low_competition AS cluster_low_competition,
                   sp.has_ai_overview, sp.has_local_pack, sp.paa_count, sp.ads_count,
                   sp.features AS serp_features, t.top_domains,
                   x.paa AS people_also_ask, x.related AS related_searches,
                   x.ai_overview AS ai_overview_text, x.ai_sources AS ai_overview_sources,
                   {topic} AS topic, n.nudge, n.motivation, n.friction,
                   g.place_raw AS place, g.city, g.state, g.county, g.metro,
                   g.city_population, g.metro_population, g.geo_match, g.location_class
                   {label_cols}
            FROM src.queries q
            LEFT JOIN s USING (query) LEFT JOIN src.clusters c USING (query)
            LEFT JOIN src.serps sp USING (query) LEFT JOIN t USING (query)
            LEFT JOIN src.serp_extras x USING (query)
            LEFT JOIN src.low_competition lc USING (query)
            LEFT JOIN src.cluster_competition cc ON cc.cluster = c.cluster
            LEFT JOIN src.geo g USING (query) LEFT JOIN l USING (query)
            LEFT JOIN src.needs n ON n.topic = {topic}
        """)
    finally:
        con.execute("DETACH src")

    has = lambda col: con.execute(f"SELECT count({col}) FROM rows").fetchone()[0] > 0   # noqa: E731
    lab = [(f["key"], f["label"], f["key"], "enum" if f["type"] == "enum" else "text") for f in label_fields]
    # filterable fields: (key, label, sql column, type)
    fields = [("query", "Query", "query", "text")] + lab + [
        ("low_competition", "Low competition", "low_competition", "bool"),
        ("cluster_low_competition", "Low-competition cluster", "cluster_low_competition", "bool"),
        ("low_competition_vetted", "Low competition (vetted domain)", "low_competition_vetted", "bool"),
        ("low_competition_domains", "Low-competition domains", "low_competition_domains", "text"),
        ("motivation", "Motivation / user need", "motivation", "enum"),
        ("nudge", "Intrinsic nudge", "nudge", "enum"),
        ("friction", "Friction", "friction", "enum"),
        ("topic", "Topic", "topic", "text"),
        ("status", "Status", "status", "enum"),
        ("cut_reason", "Cut reason", "cut_reason", "enum"),
        ("sources", "Found by", "sources", "enum"),
        ("seeds", "Seed", "seeds", "text"),
        ("volume", "Volume / mo", "volume", "num"),
        ("kd", "Difficulty", "difficulty", "num"),
        ("cpc", "CPC", "cpc", "num"),
        ("cluster", "Cluster", "cluster", "text"),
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
    qcols = [("query", "Query", "query", "text", None), ("cluster", "Cluster", "cluster", "dim", None)]
    qcols += [(k, label, k, "dim", None) for k, label, _, _ in lab[:4]]
    if geo:
        qcols.append(("metro", "Metro", "coalesce(metro, state)", "dim", "place || ' — ' || geo_match"))
    qcols += [("sources", "Found by", "sources", "dim", "seeds"),
              ("volume", "Volume / mo", "volume", "vol", None),
              ("kd", "KD", "difficulty", "kd", None),
              ("cpc", "CPC", "cpc", "money", None),
              ("low_competition", "Low comp", "low_competition", "bool", "low_competition_domains"),
              ("serp", "SERP", "serp_fetched", "bool",
               "'Top: ' || top_domains || coalesce(' · Features: ' || nullif(serp_features, ''), '')"
               " || coalesce(' · People also ask: ' || people_also_ask, '')")]

    views = [("cluster", "Clusters", [("coalesce(cluster, '(no SERP yet)')", "cluster", "Cluster")])]
    views += [(k, label, [(f"coalesce({k}, '(unlabeled)')", k, label)]) for k, label, _, kind in lab if kind == "enum"]
    known = {k: (label, col) for k, label, col, _ in fields}
    for combo in tax.get("views", []):                       # project-defined cross views
        if all(k in known for k in combo):
            views.append(("_".join(combo), " × ".join(known[k][0] for k in combo),
                          [(f"coalesce(CAST({known[k][1]} AS VARCHAR), '(none)')", k, known[k][0]) for k in combo]))
    if has("motivation") or has("nudge") or has("friction"):
        # the stack ranks: each view sorts by monthly search volume, biggest first
        views += [
            ("motivation", "Motivations", [("coalesce(motivation, '(none)')", "motivation", "Motivation / user need")]),
            ("nudge", "Nudges", [("coalesce(nudge, '(none)')", "nudge", "Intrinsic nudge")]),
            ("friction", "Frictions", [("coalesce(friction, '(none)')", "friction", "Friction")]),
            ("topic", "Topics", [("topic", "topic", "Topic"),
                                 ("coalesce(nudge, '')", "nudge", "Intrinsic nudge"),
                                 ("coalesce(motivation, '')", "motivation", "Motivation / user need"),
                                 ("coalesce(friction, '')", "friction", "Friction")]),
        ]
    if geo:
        views.append(("metro", "Metros", [("coalesce(metro, state, '(' || location_class || ')')", "metro", "Metro")]))
    views.append(("sources", "Found by", [("sources", "sources", "Found by")]))

    S.clear()
    S.update(
        title=tax.get("title") or f"Query Explorer — {ROOT.parent.name}",
        fields=fields, field_map={k: (col, kind) for k, _, col, kind in fields},
        labels={k: label for k, label, _, _ in fields},
        query_columns=qcols, views=views, view_map={k: keys for k, _, keys in views},
        # aggregate columns: (key, label, sql, format, filter for the hover list)
        aggregates=[
            ("n", "Queries", "count(*)", "num", "true"),
            ("volume", "Volume / mo", "sum(volume)", "vol", None),
            ("share", "Share of volume", "round(100.0 * sum(volume) / nullif(sum(sum(volume)) OVER (), 0), 1)", "pct1", None),
            ("topics", "Topics", "count(DISTINCT topic)", "num", None),
            ("kd", "Median KD", "median(difficulty)", "kd", None),
            ("cpc", "Mean CPC", "round(avg(cpc), 2)", "money", None),
            ("serps", "SERPs", "count(*) FILTER (serp_fetched)", "num", None),
            ("assessed", "Assessed", "count(low_competition)", "num", None),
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
            ("median KD", "median(difficulty)", "kd"),
            ("mean CPC", "round(avg(cpc), 2)", "money"),
        ],
        distributions=[(k, 6) for k, _, _, kind in lab if kind == "enum"][:5]
                      + [("sources", 5)] + ([("location_class", 5)] if geo else [])
                      + [("status", 3)],
        default_rules=[{"field": "status", "op": "is", "value": "active"}],
        # one-click toggles above the rule list
        quick_filters=[{"label": "Low competition", "field": "low_competition"},
                       {"label": "Low-competition clusters", "field": "cluster_low_competition"}],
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
    for key, label, sql, fmt, tip in S["aggregates"]:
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
            "views": [{"key": k, "label": label} for k, label, _ in S["views"]],
            "default_rules": S["default_rules"], "quick_filters": S["quick_filters"],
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
    order = sortable.get(sort) or sortable["volume"]
    rows = con.execute(
        f"SELECT {select} FROM rows {where}{gb} ORDER BY {order} {direction} NULLS LAST, 1 LIMIT ? OFFSET ?",
        args + [limit, offset]).fetchall()
    if group:
        keysql = ", ".join(sql for sql, _, _ in S["view_map"][group])
        total = con.execute(f"SELECT count(*) FROM (SELECT {keysql} FROM rows {where}{gb})", args).fetchone()[0]
    else:
        total = con.execute(f"SELECT count(*) FROM rows {where}", args).fetchone()[0]
    srow = con.execute("SELECT " + ", ".join(sql for _, sql, _ in S["summary"]) + f" FROM rows {where}", args).fetchone()
    return {"columns": cols, "rows": [list(r) for r in rows], "total": total,
            "summary": [{"label": label, "value": v, "fmt": fmt} for (label, _, fmt), v in zip(S["summary"], srow)],
            "distributions": distributions(where, args)}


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
        sql = f"SELECT {select} FROM rows {where}{gb} ORDER BY {sortable.get(sort, 'a_volume')} {direction} NULLS LAST, 1"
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
