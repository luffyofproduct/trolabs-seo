# /// script
# requires-python = ">=3.10"
# dependencies = ["duckdb", "fastapi", "uvicorn", "gw-dsl-parser==0.1.49.1"]
# ///
"""Query Explorer — the local app over a Query Explorer project.

    uv run server.py [--dir query-explorer] [--port 8095]

A generic engine. It knows the columns every project has (queries, sources,
clusters, low-competition flags, geography) and adds one field, one view and
one distribution per label in the project's taxonomy.json. Filtering, sorting,
aggregation and export are DuckDB queries, so every row stays queryable.

The project is copied into a temporary DuckDB file at start (compressed on disk,
read through DuckDB's buffer cache), so the pipeline can keep writing to its own
database while the app is open; the Reload button picks up new data.

A project can hold millions of queries. The browser never receives them: every
sort, filter, search and aggregate runs here, one block of rows at a time.
"""

import argparse
import atexit
import csv
import gzip
import io
import json
import math
import os
import re
import shutil
import signal
import sys
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path

import duckdb
import uvicorn
from fastapi import FastAPI, Query, Request
from fastapi.concurrency import run_in_threadpool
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

# ---- limits: what one response may carry, whatever the size of the project ----
MAX_BLOCK = 1000          # rows per /api/query response
VALUES_CAP = 200          # values listed per enum field; past it the picker searches the server
COPY_CAP = 20_000         # queries the copy button puts on the clipboard
CHART_CAP = 5000          # rows one chart query may return
LONG_TEXT = 60            # a text column averaging more characters than this is prose, not a label
GROUP_CACHE = 12          # grouped results kept ready for paging



def _running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


# The copy can be large, so it must not outlive the app. A server that was killed outright could
# not remove its own; the folder carries its process id, and the next server to start removes it.
for old in Path(tempfile.gettempdir()).glob("query-explorer-*-*"):
    pid = old.name.split("-")[2]
    if pid.isdigit() and not _running(int(pid)):
        shutil.rmtree(old, ignore_errors=True)
TMP = tempfile.mkdtemp(prefix=f"query-explorer-{os.getpid()}-")
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))      # so that the cleanup below runs on a plain kill too
con = duckdb.connect(str(Path(TMP) / "rows.duckdb"))
# The only file DuckDB may open is this project's database.
con.execute("SET allowed_paths = [{}]".format(", ".join(
    "'" + str(p).replace("'", "''") + "'" for p in (DB_PATH, f"{DB_PATH}.wal"))))
con.execute("SET enable_external_access = false")


@atexit.register
def _cleanup() -> None:
    con.close()
    shutil.rmtree(TMP, ignore_errors=True)


def cur():
    """A connection for one request. Requests run in parallel and must not share one."""
    return con.cursor()


# What each built-in column means, shown when the pointer rests on its heading. A label's meaning
# comes from the project's taxonomy.json instead, so nothing here names a project.
FIELD_DESC = {
    "query": "The search query, as people type it.",
    "cluster": "Queries whose results share ranking pages form one cluster, named after its highest-volume query.",
    "role": "primary: the query the cluster is named after, its highest-volume one. secondary: every other query in the cluster.",
    "low_competition": "Low: a domain registered less than three years ago ranks on page 1 for this query, so a new "
                       "site got there. Majors, institutions and domains that rank everywhere don't count. "
                       "Hover a flag for the domains.",
    "cluster_low_competition": "Yes when any query in this query's cluster is low competition.",
    "low_competition_vetted": "Low competition, and the new domain behind the flag was confirmed as a real site.",
    "low_competition_domains": "The new domains behind the low-competition flag.",
    "motivation": "The outcome the searcher is after: the reason they would act at all. A cluster can have several, "
                  "the one its results page serves most first.",
    "nudge": "What makes the searcher look now rather than later: a realisation, a habit or a rule they set themselves.",
    "friction": "Something in the way of the searcher acting on their motivation.",
    "task": "The action the searcher wants to take with this search, worded without its subject, such as "
            "finding out what something costs.",
    "status": "active: kept. proposed cut: suggested for removal, not yet confirmed. cut: removed in cleaning; "
              "Cut reason says why.",
    "cut_reason": "Why the query was removed in cleaning.",
    "sources": "Where the query was found. Several sources are joined with +.",
    "seeds": "The seed phrase or phrases the query was found from.",
    "volume": "Average Google searches a month, from the keyword source. Blank when the source gave no figure.",
    "kd": "Keyword difficulty from the keyword source, 0 to 100: how hard it is to reach the top 10. Higher is harder.",
    "cpc": "What advertisers pay for a click on this query, from the keyword source.",
    "cluster_size": "How many queries are in this query's cluster.",
    "serp": "✓ when this query's Google results have been fetched. Hover a tick for the top domains, "
            "SERP features and People also ask.",
    "serp_fetched": "Yes when this query's Google results have been fetched.",
    "top_domains": "The domains of the top five organic results, in order.",
    "serp_features": "The special blocks on the results page, such as an AI Overview, People also ask or a local pack.",
    "ai_overview_text": "The full text of Google's AI Overview for this query.",
    "ai_overview_sources": "The pages the AI Overview cites.",
    "people_also_ask": "The questions in the results page's People also ask box.",
    "related_searches": "The related searches Google lists below the results.",
    "ai_overview": "Yes when the results page shows an AI Overview.",
    "local_pack": "Yes when the results page shows a local pack: the map with a short list of businesses.",
    "paa_count": "How many questions the People also ask box shows.",
    "ads_count": "How many ads the results page shows.",
    "location_class": "What kind of place the query names. national: none. us matched: a US place, county or state "
                      "found in the place table. us region: a region such as the Midwest. foreign: outside the US. "
                      "unresolved: a place that could not be found.",
    "place": "The place name as it is written in the query.",
    "city": "The city the place named in the query was matched to.",
    "state": "The US state of the place named in the query.",
    "county": "The county of the place named in the query.",
    "metro": "The metro area of the place named in the query, or its state when it has none. "
             "Hover a value for the place as written and how it was matched.",
    "city_population": "Population of the matched city, from the place table.",
    "metro_population": "Population of the matched metro area, from the place table.",
    "geo_match": "How the place was matched. name state: its name and state are both in the query. unique name: "
                 "only one US place has that name. county or state: the query names one. largest same name, "
                 "largest same county: a guess, the largest of several places with that name.",
    "site": "A site ranking in the top 10 for at least one query in what is filtered.",
}
# the columns of a grouped view, where each row is many queries
AGG_DESC = {
    "n": "How many queries are in this row. Where a query carries several values, it counts under each.",
    "volume": "Total Google searches a month of the queries in this row.",
    "share": "This row's share of the searches a month across every row of this view.",
    "clusters": "How many different clusters the queries in this row belong to.",
    "kd": "The median keyword difficulty of the queries in this row.",
    "cpc": "The average cost per click of the queries in this row.",
    "serps": "How many queries in this row have their Google results fetched.",
    "low_competition": "How many queries in this row are low competition: a domain under three years old ranks on page 1.",
    "low_competition_pct": "Low-competition queries as a share of this row's queries whose results were checked.",
    "top_query": "The highest-volume query in this row.",
}
SITE_DESC = {
    "n": "How many of the filtered queries this site ranks in the top 10 for.",
    "clusters": "How many different clusters those queries belong to.",
    "position": "The site's average position across those queries, counting the top 10 only.",
    "volume": "Total Google searches a month of those queries.",
    "age": "How old the site's domain is, in years, where known.",
    "top_query": "The highest-volume query the site ranks for.",
}


def label_desc(f: dict) -> str:
    """A label's meaning, from the taxonomy: its description, then what each value means when there are few."""
    text = (f.get("description") or "").strip()
    vals = [v for v in f.get("values", []) if v]
    named = [v for v in vals if isinstance(v, dict) and v.get("description")]
    if vals and len(vals) <= 6 and len(named) == len(vals):
        text += "".join(f"\n• {str(v['value']).replace('_', ' ')}: {v['description'].strip()}" for v in vals)
    elif vals:
        names = [str(v["value"] if isinstance(v, dict) else v).replace("_", " ") for v in vals]
        text += ("\n" if text else "") + "Values: " + ", ".join(names) + "."
    return text.strip()


S: dict = {}          # the schema in force, rebuilt on every load
LOCK = threading.RLock()                       # guards loading and the grouped-result cache
GROUPED: OrderedDict = OrderedDict()           # (view, where, args) -> table holding that grouped result


def load() -> None:
    with LOCK:
        _load()


def _load() -> None:
    """Copy the project into one wide `rows` table and derive the schema."""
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
            CREATE OR REPLACE TABLE rows_new AS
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
            -- stored in the app's default order, so rowid breaks ties and the default view needs no sort
            ORDER BY q.volume DESC NULLS LAST, q.query
        """)
        con.execute("""
            CREATE OR REPLACE TABLE ranks AS
            SELECT o.query, o.position AS rank_position, o.site, d.age_years AS site_age
            FROM src.serp_organic o LEFT JOIN src.domains d ON d.domain = o.site
            WHERE o.position <= 10 AND o.site <> ''""")
    finally:
        con.execute("DETACH src")

    probe = ["serp_features", "geo_match", "city", "state", "motivation", "nudge", "friction", "task"]
    filled = dict(zip(probe, con.execute("SELECT " + ", ".join(f"count({c})" for c in probe) + " FROM rows_new").fetchone()))
    has = lambda col: filled[col] > 0   # noqa: E731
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
    texts = [(k, col) for k, _, col, kind in fields if kind == "text"]
    avg_len = con.execute("SELECT " + ", ".join(f"coalesce(avg(length({c})), 0)" for _, c in texts) + " FROM rows_new").fetchone()
    long_text = {k for (k, _), n in zip(texts, avg_len) if n > LONG_TEXT}
    # One lower-cased column for the search box: every field that holds words, except the long prose ones.
    words = [col for k, _, col, kind in fields if kind in ("text", "enum") and k not in long_text]
    con.execute(f"""CREATE OR REPLACE TABLE rows AS
        SELECT *, lower(replace(concat_ws(chr(10), {", ".join(words)}), '_', ' ')) AS _search FROM rows_new""")
    con.execute("DROP TABLE rows_new")
    for name in GROUPED.values():
        con.execute(f"DROP TABLE IF EXISTS {name}")
    GROUPED.clear()
    con.execute("CHECKPOINT")
    # what the rule builder offers for an enum field: its commonest values, up to the cap
    values = {}
    for k, _, col, kind in fields:
        if kind == "enum":
            got = [r[0] for r in con.execute(f"SELECT {col} FROM rows WHERE {col} IS NOT NULL GROUP BY 1 "
                                             f"ORDER BY count(*) DESC, 1 LIMIT {VALUES_CAP + 1}").fetchall()]
            values[k] = (got[:VALUES_CAP], len(got) > VALUES_CAP)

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
    default_columns = [c[0] for c in qcols]
    # every other field is there too, hidden until asked for
    shown = {c[0] for c in qcols} | {c[2] for c in qcols}
    qcols += [(k, label, col, {"num": "num", "bool": "bool"}.get(kind, "dim"), None)
              for k, label, col, kind in fields if k not in shown and col not in shown]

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

    descs = dict(FIELD_DESC)
    for f in label_fields:
        if f.get("sub_of"):
            parent = next((x for x in label_fields if x["key"] == f["sub_of"]), {})
            descs[f["key"]] = f"The narrower subject within the {parent.get('label', 'category').lower()}."
        else:
            descs[f["key"]] = label_desc(f)

    schema = dict(
        descs=descs,
        long_text=long_text, values=values, default_columns=default_columns,
        total=con.execute("SELECT count(*) FROM rows").fetchone()[0],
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
    S.clear()
    S.update(schema)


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


def rule_sql(rule: dict, field_map: dict) -> tuple[str, list]:
    """Compile one {field, op, value} rule into SQL + bound args. A rule may also be a
    group of its own, {match, rules}."""
    if "rules" in rule:
        return group_sql(rule, field_map)
    field = field_map.get(rule.get("field"))
    if not field:
        return "", []
    col, kind = field
    op, val = rule.get("op") or "", rule.get("value")

    if kind == "bool":
        return {"is_true": (col, []), "is_false": (f"NOT coalesce({col}, false)", []),
                "is_empty": (f"{col} IS NULL", []), "is_not_empty": (f"{col} IS NOT NULL", [])}.get(op, ("", []))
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


def group_sql(spec: dict, field_map: dict) -> tuple[str, list]:
    """Compile {match: all|any, rules: [...]} into SQL + bound args."""
    joiner = " OR " if spec.get("match") == "any" else " AND "
    parts, args = [], []
    for r in spec.get("rules") or []:
        clause, a = rule_sql(r, field_map)
        if clause:
            parts.append(f"({clause})")
            args += a
    return joiner.join(parts), args


# the table's column filters, in the names AG Grid gives them -> this app's operators
GRID_OPS = {"contains": "contains", "notContains": "not_contains", "startsWith": "starts_with", "endsWith": "ends_with",
            "blank": "is_empty", "notBlank": "is_not_empty", "is_true": "is_true", "is_false": "is_false"}
GRID_TEXT_OPS = {**GRID_OPS, "equals": "is", "notEqual": "is_not"}
GRID_NUM_OPS = {**GRID_OPS, "equals": "eq", "notEqual": "neq", "lessThan": "lt", "lessThanOrEqual": "lte",
                "greaterThan": "gt", "greaterThanOrEqual": "gte", "inRange": "between"}


def grid_rules(model: dict) -> dict:
    """The table's filter model -> a rule group. Columns are ANDed; a column may hold several conditions."""
    def one(key, f):
        if f.get("conditions"):
            return {"match": "any" if f.get("operator") == "OR" else "all", "rules": [one(key, c) for c in f["conditions"]]}
        if f.get("filterType") == "number":
            value = [f.get("filter"), f.get("filterTo")] if f.get("type") == "inRange" else f.get("filter")
            return {"field": key, "op": GRID_NUM_OPS.get(f.get("type")), "value": value}
        # labels are shown with spaces for underscores, so that is what people type
        return {"field": key, "op": GRID_TEXT_OPS.get(f.get("type")), "value": str(f.get("filter") or "").replace("_", " ")}
    return {"match": "all", "rules": [one(k, f) for k, f in model.items() if isinstance(f, dict)]}


def grid_fields(cols: list) -> dict:
    """[(key, sql, format)] -> the field map the table's filters compile against: what the cell shows."""
    out = {}
    for key, sql, fmt in cols:
        kind = "num" if fmt in NUM_FORMATS else "bool" if fmt in ("bool", "flag") else "text"
        out[key] = (f"replace({sql}, '_', ' ')" if kind == "text" else sql, kind)
    return out


NUM_FORMATS = {"vol", "num", "kd", "money", "pct", "pct1", "num1"}


def _json(text) -> dict:
    try:
        v = json.loads(text or "{}")
    except (json.JSONDecodeError, TypeError):
        return {}
    return v if isinstance(v, dict) else {}


def build_where(params: dict, table: bool = True) -> tuple[str, list]:
    """The one WHERE clause over `rows`: the rule builder, and (unless table=False) the filters and
    search box of the Queries table, which narrow everything else the app shows."""
    groups = [group_sql(_json(params.get("filters")), S["field_map"])]
    if table:
        groups.append(group_sql(grid_rules(_json(params.get("grid"))),
                                grid_fields([(k, sql, fmt) for k, _, sql, fmt, _ in S["query_columns"]])))
        groups.append(group_sql({"rules": [{"field": "_search", "op": "contains", "value": w.replace("_", " ")}
                                           for w in (params.get("q") or "").split()]}, {"_search": ("_search", "text")}))
    groups = [g for g in groups if g[0]]
    return (" WHERE " + " AND ".join(f"({c})" for c, _ in groups), [x for _, a in groups for x in a]) if groups else ("", [])


def build_group_where(params: dict, group: str) -> tuple[str, list]:
    """The filters and search box of a grouped view's table, over the grouped result."""
    cols = [(alias, f"g_{alias}", "text") for _, alias, _ in S["view_map"][group]] + \
           [(key, f"a_{key}", fmt) for key, _, _, fmt, _ in group_aggregates(group)]
    fmap = grid_fields(cols)
    groups = [group_sql(grid_rules(_json(params.get("ggrid"))), fmap)]
    texts = [k for k, (_, kind) in fmap.items() if kind == "text"]
    for word in (params.get("gq") or "").split():
        groups.append(group_sql({"match": "any", "rules": [{"field": k, "op": "contains", "value": word.replace("_", " ")}
                                                           for k in texts]}, fmap))
    groups = [g for g in groups if g[0]]
    return (" WHERE " + " AND ".join(f"({c})" for c, _ in groups), [x for _, a in groups for x in a]) if groups else ("", [])


def source_for(group: str, where: str) -> tuple[str, str]:
    """-> (FROM target, WHERE clause) for a view. Most views read `rows`; a view with its own
    source (an exploded multi-value label, ranking sites) applies the filter inside it."""
    src = S["view_sources"].get(group, (None, None))[0]
    return (src.format(where=where), "") if src else ("rows", where)


def tip_list(cond: str) -> str:
    """SQL for the top-20 queries (by volume) matching `cond`, as hover text."""
    return (f"array_to_string(arg_max(query, coalesce(volume, -1), 20) FILTER ({cond}), ', ')"
            f" || CASE WHEN count(*) FILTER ({cond}) > 20 THEN ' … +' || (count(*) FILTER ({cond}) - 20) || ' more' ELSE '' END")


def group_aggregates(group: str) -> list:
    return S["view_sources"].get(group, (None, None))[1] or S["aggregates"]


def column_specs(group: str) -> list:
    """What the table needs to know about each column of a view, before any row arrives."""
    d = S["descs"]
    if not group:
        return [{"key": key, "label": label, "fmt": fmt, "default": key in S["default_columns"], "id": key == "query",
                 "desc": d.get(key, ""), **({"tip": f"{key}__tip"} if tip else {})}
                for key, label, _, fmt, tip in S["query_columns"]]
    agg_desc = SITE_DESC if group == "site" else AGG_DESC
    return [{"key": alias, "label": label, "fmt": "text", "default": True, "id": True, "desc": d.get(alias, "")}
            for _, alias, label in S["view_map"][group]] + \
           [{"key": key, "label": label, "fmt": fmt, "default": True, "id": False, "desc": agg_desc.get(key, ""),
             **({"tip": f"{key}__tip"} if tip else {})}
            for key, label, _, fmt, tip in group_aggregates(group)]


def with_tips(specs: list) -> list:
    """The columns of a response: each column, followed by the hidden one that holds its hover text."""
    out = []
    for c in specs:
        out.append({k: v for k, v in c.items() if k in ("key", "label", "fmt", "tip")})
        if c.get("tip"):
            out.append({"key": c["tip"], "hidden": True})
    return out


def query_order(sort: str, direction: str) -> str:
    """ORDER BY for the Queries view. `rows` is stored by volume, highest first, then by name."""
    sql = next((c[2] for c in S["query_columns"] if c[0] == sort), "volume")
    return "ORDER BY rowid" if (sql, direction) == ("volume", "DESC") else f"ORDER BY {sql} {direction} NULLS LAST, rowid"


def query_page(c, where: str, args: list, keys: list, sort: str, direction: str, limit: int, offset: int):
    """One block of the Queries view. The sort runs over row ids only, so a block deep in a large
    table costs the same as the first; the columns are then read for just those rows."""
    cols = [x for x in S["query_columns"] if x[0] == "query" or x[0] in keys]
    specs = with_tips([x for x in column_specs("") if x["key"] in {y[0] for y in cols}])
    parts = []
    for _, _, sql, _, tip in cols:
        parts.append(sql)
        if tip:
            parts.append(tip)
    ids = [r[0] for r in c.execute(f"SELECT rowid FROM rows {where} {query_order(sort, direction)} LIMIT ? OFFSET ?",
                                   args + [limit, offset]).fetchall()]
    if not ids:
        return specs, []
    got = {r[0]: list(r[1:]) for r in c.execute(
        f"SELECT rowid, {', '.join(parts)} FROM rows WHERE rowid IN ({', '.join(map(str, ids))})").fetchall()}
    return specs, [got[i] for i in ids]


def grouped_table(c, group: str, where: str, args: list) -> str:
    """The grouped result of a view over the filtered set, kept as a table so that paging, sorting
    and filtering it never repeats the aggregation. Call with LOCK held."""
    key = (group, where, json.dumps(args))
    if key in GROUPED:
        GROUPED.move_to_end(key)
        return GROUPED[key]
    keys = S["view_map"][group]
    nums = ", ".join(str(i + 1) for i in range(len(keys)))
    select = ", ".join([f"{sql} AS g_{alias}" for sql, alias, _ in keys] +
                       [f"{sql} AS a_{k}" for k, _, sql, _, _ in group_aggregates(group)])
    src, w = source_for(group, where)
    S["grouped_n"] = S.get("grouped_n", 0) + 1
    name = f"grouped_{id(S['views'])}_{S['grouped_n']}"
    c.execute(f"CREATE TABLE {name} AS SELECT {select} FROM {src} {w} GROUP BY {nums} ORDER BY {nums}", args)
    GROUPED[key] = name
    while len(GROUPED) > GROUP_CACHE:
        c.execute(f"DROP TABLE {GROUPED.popitem(last=False)[1]}")
    return name


def grouped_order(group: str, sort: str, direction: str) -> str:
    cols = {alias: f"g_{alias}" for _, alias, _ in S["view_map"][group]} | {k: f"a_{k}" for k, *_ in group_aggregates(group)}
    return f"ORDER BY {cols.get(sort) or cols.get('volume') or cols['n']} {direction} NULLS LAST, rowid"


def grouped_page(c, group: str, where: str, args: list, gwhere: str, gargs: list,
                 sort: str, direction: str, limit: int, offset: int):
    """-> (column specs, rows, groups shown, groups in all, largest value of each bar column)"""
    specs = column_specs(group)
    aggs = group_aggregates(group)
    tips = [(k, tip) for k, _, _, _, tip in aggs if tip]
    order = grouped_order(group, sort, direction)
    keys = S["view_map"][group]
    with LOCK:
        name = grouped_table(c, group, where, args)
        rows = c.execute(f"SELECT * FROM {name} {gwhere} {order} LIMIT ? OFFSET ?", gargs + [limit, offset]).fetchall()
        shown = c.execute(f"SELECT count(*) FROM {name} {gwhere}", gargs).fetchone()[0]
        total = c.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
        top = {}
        if any(k == "volume" for k, *_ in aggs):
            top["volume"] = c.execute(f"SELECT max(a_volume) FROM {name} {gwhere}", gargs).fetchone()[0]
        hover = {}
        if tips and rows:                         # hover text is worked out for the groups in this block only
            src, w = source_for(group, where)
            on = " AND ".join(f"{sql} IS NOT DISTINCT FROM page.g_{alias}" for sql, alias, _ in keys)
            names = ", ".join(f"page.g_{alias}" for _, alias, _ in keys)
            hover = {r[:len(keys)]: r[len(keys):] for r in c.execute(
                f"WITH page AS (SELECT * FROM {name} {gwhere} {order} LIMIT ? OFFSET ?) "
                f"SELECT {names}, {', '.join(tip_list(t) for _, t in tips)} "
                f"FROM {src} src JOIN page ON {on} {w} GROUP BY {names}", gargs + [limit, offset] + args).fetchall()}
    out = []
    for r in rows:
        tip = dict(zip([k for k, _ in tips], hover.get(r[:len(keys)], [None] * len(tips))))
        row = list(r[:len(keys)])
        for (k, *_), v in zip(aggs, r[len(keys):]):
            row.append(v)
            if k in tip:
                row.append(tip[k])
        out.append(row)
    return with_tips(specs), out, shown, total, top


@app.get("/api/schema")
def get_schema():
    fields = []
    for key, label, _, kind in S["fields"]:
        f = {"key": key, "label": label, "type": kind, "desc": S["descs"].get(key, "")}
        if kind == "enum":
            f["values"], f["more"] = S["values"][key]
        fields.append(f)
    return {"title": S["title"], "fields": fields, "columns": column_specs(""),
            "views": [{"key": k, "label": label, "map": S["view_maps"].get(k), "group": S["view_groups"].get(k),
                       "columns": column_specs(k)} for k, label, _ in S["views"]],
            "default_rules": S["default_rules"], "quick_filters": S["quick_filters"],
            "taxonomy": bool(S["tree_field"]), "total": S["total"],
            # Explore's field list, in Graphic Walker's terms: numbers to measure, everything else to break down by
            "chart_fields": [{"fid": k, "name": label, "semanticType": "quantitative" if kind == "num" else "nominal",
                              "analyticType": "measure" if kind == "num" else "dimension"}
                             for k, label, _, kind in chart_fields()]}


@app.get("/api/values")
def get_values(field: str, q: str = ""):
    """The values of one enum field that contain `q`, commonest first — the rule builder's picker
    asks here for fields with more values than the schema lists."""
    col, kind = S["field_map"].get(field, (None, None))
    if kind != "enum":
        return JSONResponse({"error": f"'{field}' has no list of values"}, status_code=400)
    got = [r[0] for r in cur().execute(
        f"SELECT {col} FROM rows WHERE contains(lower(replace({col}, '_', ' ')), ?) GROUP BY 1 "
        f"ORDER BY count(*) DESC, 1 LIMIT {VALUES_CAP + 1}", [q.strip().lower().replace("_", " ")]).fetchall()]
    return {"values": got[:VALUES_CAP], "more": len(got) > VALUES_CAP}


@app.post("/api/reload")
def reload():
    load()
    return get_schema()


@app.get("/api/query")
def query(request: Request, limit: int = Query(100, ge=0, le=MAX_BLOCK), offset: int = Query(0, ge=0),
          sort: str = "volume", dir: str = "desc", group: str = "", parts: str = "all", cols: str = ""):
    """One block of a view. `parts=rows` leaves out the summary and distributions, which a block
    further down the same table does not change; `parts=overview` returns only those."""
    if group and group not in S["view_map"]:
        return JSONResponse({"error": f"unknown view '{group}'"}, status_code=400)
    c, params = cur(), dict(request.query_params)
    where, args = build_where(params)
    direction = "ASC" if dir == "asc" else "DESC"
    out = {}
    if parts != "overview":
        if group:
            gwhere, gargs = build_group_where(params, group)
            specs, rows, shown, total, top = grouped_page(c, group, where, args, gwhere, gargs, sort, direction, limit, offset)
            out.update(columns=specs, rows=rows, total=shown, unfiltered=total, max=top)
        else:
            keys = [k for k in cols.split(",") if k] or S["default_columns"]
            specs, rows = query_page(c, where, args, keys, sort, direction, limit, offset)
            out.update(columns=specs, rows=rows,
                       total=c.execute(f"SELECT count(*) FROM rows {where}", args).fetchone()[0])
    if parts != "rows":
        # the filter runs once; the summary and each distribution then read only the columns they need
        need = dict.fromkeys(["cluster", "volume", "difficulty", "cpc", "serp_fetched", "low_competition",
                              "cluster_low_competition"] + [S["field_map"][k][0] for k, _ in S["distributions"]])
        c.execute(f"CREATE OR REPLACE TEMP TABLE hits AS SELECT {', '.join(need)} FROM rows {where}", args)
        srow = c.execute("SELECT " + ", ".join(sql for _, sql, _ in S["summary"]) + " FROM hits").fetchone()
        base, bargs = build_where(params, table=False)
        out.update(
            summary=[{"label": label, "value": v, "fmt": fmt} for (label, _, fmt), v in zip(S["summary"], srow)],
            distributions=distributions(c),
            # how many queries the rule builder alone lets through, and how many the table's filters leave
            queries={"shown": srow[0], "of": c.execute(f"SELECT count(*) FROM rows {base}", bargs).fetchone()[0]})
        c.close()                                 # takes `hits` with it
    return out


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
    per_cluster = f"""
        WITH c AS (SELECT coalesce({k}, '') AS cat, {f"coalesce({sub}, '')" if sub else "''"} AS sb,
                          coalesce(cluster, query) AS cl, count(*) AS n, coalesce(sum(volume), 0) AS vol,
                          count(*) FILTER (low_competition) AS low, count(low_competition) AS assessed
                   FROM rows {where} GROUP BY 1, 2, 3)"""
    c = cur()
    leaves = c.execute(f"{per_cluster} SELECT cat, sb, count(*), sum(n), sum(vol), sum(low), sum(assessed) FROM c "
                       "GROUP BY 1, 2 ORDER BY sum(vol) DESC, 1, 2", args).fetchall()
    items = c.execute(f"{per_cluster} SELECT cat, sb, cl, n, vol, low FROM c QUALIFY row_number() OVER "
                      "(PARTITION BY cat, sb ORDER BY vol DESC, n DESC, cl) <= 25 ORDER BY vol DESC, n DESC, cl", args).fetchall()

    def blank(name, description=""):
        return {"name": name, "description": description, "n": 0, "clusters": 0, "volume": 0,
                "low": 0, "assessed": 0, "items": [], "more": 0, "children": []}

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
    for cat, sb, clusters, n, vol, low, assessed in leaves:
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
            node["clusters"] += clusters
            node["volume"] += vol
            node["low"] += low
            node["assessed"] += assessed
        leaf["more"] = max(0, clusters - 25)
    for cat, sb, cluster, n, vol, low in items:
        index[(cat, sb)]["items"].append({"name": cluster, "n": n, "volume": vol, "low": low})
    return {"field": k, "sub_field": sub, "label": f["label"],
            "sub_label": next((x["label"] for x in S["fields_raw"] if x.get("sub_of") == k), "Subcategory"),
            "total_volume": sum(n["volume"] for n in nodes), "total_n": sum(n["n"] for n in nodes), "nodes": nodes}


# ---- Explore: Graphic Walker asks its questions here, and DuckDB answers them ----

CHART_TYPES = {"num": "number", "bool": "bool"}


def chart_fields() -> list:
    """The fields Explore offers: all but the long prose ones, which no axis can show."""
    return [f for f in S["fields"] if f[0] not in S["long_text"]]


class _Parser:
    """Graphic Walker's query payload -> SQL, by Kanaries' own gw-dsl-parser (a WASM module)."""

    def __init__(self):
        self.parser, self.calls, self.lock = None, 0, threading.Lock()

    def sql(self, table: str, payload: dict, meta: list) -> str:
        with self.lock:
            # Each call leaves an instance behind in the module's store, and a store holds 10,000.
            if self.parser is None or self.calls >= 1000:
                from gw_dsl_parser.core import DslToSqlWasm      # loaded on first use: the rest of the app starts without it
                self.parser, self.calls = DslToSqlWasm(), 0
            self.calls += 1
            sql = self.parser.get_sql_from_payload(table, payload, {table: meta})
        # The parser reports a payload it cannot handle by returning the message in place of SQL.
        if not sql.lstrip().upper().startswith(("SELECT", "WITH")):
            raise ValueError(f"gw-dsl-parser cannot turn this into SQL: {sql}")
        # distinctCount compares every field with a text placeholder, which DuckDB refuses for numbers.
        sql = re.sub(r"""IFNULL\(("(?:[^"]|"")+"), 'kanaries__empty'\)""", r"IFNULL(CAST(\1 AS VARCHAR), 'kanaries__empty')", sql)
        found = duckdb.extract_statements(sql)
        if len(found) != 1 or found[0].type != duckdb.StatementType.SELECT:
            raise ValueError("only a single SELECT may run here")
        return sql


PARSER = _Parser()


def _plain(v):
    """A value as Graphic Walker expects it in JSON."""
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return float(v) if hasattr(v, "as_tuple") else str(v)


@app.post("/api/compute")
async def compute(request: Request):
    """One Graphic Walker query over the filtered set. The browser gets the answer, never the rows
    behind it. An answer of more than CHART_CAP rows is cut, and the response says how."""
    # a JSON body cannot be sent here by another site without this server's consent, which it never gives
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        return JSONResponse({"error": "send application/json"}, status_code=415)
    payload, params = await request.json(), dict(request.query_params)
    return await run_in_threadpool(_compute, payload, params)


def _compute(payload: dict, params: dict):
    fields = chart_fields()
    where, args = build_where(params)
    c = cur()
    try:
        sql = PARSER.sql("chart_rows", payload, [{"key": k, "type": CHART_TYPES.get(kind, "string")} for k, _, _, kind in fields])
        rows_cte = f"WITH chart_rows AS (SELECT {', '.join(f'{col} AS {k}' for k, _, col, _ in fields)} FROM rows {where})"
        c.execute(f"{rows_cte} {sql}", args)
        names = [d[0] for d in c.description]
        got, capped = c.fetchmany(CHART_CAP + 1), None
        if len(got) > CHART_CAP:
            total = c.execute(f"{rows_cte} SELECT count(*) FROM ({sql})", args).fetchone()[0]
            ops = [q for step in payload["workflow"] if step.get("type") == "view" for q in step["query"]]
            if ops and ops[-1]["op"] == "aggregate" and ops[-1].get("measures"):
                # keep the groups that matter most to the chart
                by = ops[-1]["measures"][0]["asFieldKey"].replace('"', '""')
                got = c.execute(f'{rows_cte} SELECT * FROM ({sql}) ORDER BY "{by}" DESC NULLS LAST LIMIT {CHART_CAP}', args).fetchall()
                capped = {"kept": CHART_CAP, "of": total, "how": "largest"}
            else:
                got = c.execute(f"{rows_cte} SELECT * FROM ({sql}) USING SAMPLE reservoir({CHART_CAP} ROWS) REPEATABLE (1)", args).fetchall()
                capped = {"kept": CHART_CAP, "of": total, "how": "sample"}
    except (ValueError, duckdb.Error) as e:
        return JSONResponse({"error": str(e).split("\n\n")[0]}, status_code=400)
    finally:
        c.close()
    return JSONResponse({"rows": [dict(zip(names, map(_plain, r))) for r in got], "capped": capped})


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
    c = cur()
    rows = c.execute(f"""
        SELECT {keys}, count(*) AS n, coalesce(sum(volume), 0) AS volume,
               count(*) FILTER (low_competition) AS low, count(low_competition) AS assessed
        FROM rows WHERE {cond} GROUP BY {keys} ORDER BY volume DESC, n DESC""", args).fetchall()
    total = c.execute(f"SELECT count(*), coalesce(sum(volume), 0) FROM rows {where}", args).fetchone()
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


def distributions(c) -> list:
    """Top-N breakdown per dimension over the filtered set, plus an 'other' bucket."""
    out = []
    for key, topn in S["distributions"]:
        col = S["field_map"][key][0]
        rows_ = c.execute(
            f"WITH g AS (SELECT coalesce({col}, '(none)') AS k, count(*) AS n, coalesce(sum(volume), 0) AS vol FROM hits GROUP BY 1) "
            f"SELECT k, n, vol, count(*) OVER (), sum(n) OVER (), sum(vol) OVER () FROM g ORDER BY n DESC, k LIMIT {topn}").fetchall()
        distinct, total, volume = rows_[0][3:] if rows_ else (0, 0, 0)
        items = [{"k": r[0], "n": r[1], "vol": r[2]} for r in rows_]
        if distinct > topn:
            items.append({"k": f"{distinct - topn} other", "other": True,
                          "n": total - sum(r[1] for r in rows_), "vol": volume - sum(r[2] for r in rows_)})
        out.append({"field": key, "label": S["labels"][key], "total": total, "distinct": distinct, "items": items})
    return out


@app.get("/api/queries")
def queries_text(request: Request, sort: str = "volume", dir: str = "desc"):
    """The filtered query list as plain text, up to COPY_CAP — feeds the copy button. The headers
    say how many there are in all, so the page can tell the user when the list was cut."""
    where, args = build_where(dict(request.query_params))
    c = cur()
    total = c.execute(f"SELECT count(*) FROM rows {where}", args).fetchone()[0]
    rows_ = c.execute(f"SELECT query FROM rows {where} {query_order(sort, 'ASC' if dir == 'asc' else 'DESC')} LIMIT {COPY_CAP}",
                      args).fetchall()
    return PlainTextResponse("\n".join(r[0] for r in rows_),
                             headers={"X-Total-Queries": str(total), "X-Copied-Queries": str(len(rows_))})


@app.get("/api/export")
def export(request: Request, sort: str = "volume", dir: str = "desc", group: str = ""):
    """The full filtered set as CSV — every row and column, written out as it is read."""
    if group and group not in S["view_map"]:
        return JSONResponse({"error": f"unknown view '{group}'"}, status_code=400)
    params = dict(request.query_params)
    where, args = build_where(params)
    direction = "ASC" if dir == "asc" else "DESC"
    c = cur()
    if group:
        gwhere, gargs = build_group_where(params, group)
        with LOCK:                                # a copy of its own: the cached one may be dropped while this streams
            name = grouped_table(c, group, where, args)
            c.execute(f"CREATE TEMP TABLE export_rows AS SELECT * FROM {name} {gwhere} {grouped_order(group, sort, direction)}", gargs)
        c.execute("SELECT * FROM export_rows")
        header = [x["key"] for x in column_specs(group)]
    else:
        order = query_order(sort, direction)
        # rows are stored in the default order, so that export is a plain scan and starts at once
        c.execute(f"SELECT * EXCLUDE (_search) FROM rows {where} {'' if order == 'ORDER BY rowid' else order}", args)
        header = [d[0] for d in c.description]

    def lines():
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(header)
        try:
            while True:
                chunk = c.fetchmany(2000)
                w.writerows(chunk)
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate()
                if not chunk:
                    return
        finally:
            c.close()
    return StreamingResponse(lines(), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="queries_{group or "all"}.csv"'})


@app.get("/")
def index():
    return FileResponse(HERE / "index.html")


if __name__ == "__main__":
    print(f"\n  {S['title']} — {S['total']:,} queries\n  http://127.0.0.1:{ARGS.port}\n")
    uvicorn.run(app, host="127.0.0.1", port=ARGS.port, log_level="warning")
