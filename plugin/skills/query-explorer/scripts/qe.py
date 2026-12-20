# /// script
# requires-python = ">=3.10"
# dependencies = ["duckdb", "python-whois", "certifi"]
# ///
"""Query Explorer pipeline — the local toolchain behind the query-explorer skill.

    uv run qe.py <command> [--dir query-explorer]

Everything lands in one project folder (default ./query-explorer):

    seeds.txt                 one seed per line
    taxonomy.json             the project's label definitions (the only project-specific file)
    data/queries.duckdb       queries, sources, SERPs, clusters, domain ages, labels
    data/serps/raw/*.json.gz  raw SerpAPI payloads — parsed from disk, never fetched twice
    review/                   CSVs for the user to QA (proposed cuts, young domains)
    labels/                   batches for the labeling pass

Commands, in pipeline order:

    init                      create the folder
    discover                  free Google Suggest expansion of the seeds (via the gateway)
    add FILE --source NAME    ingest queries found by any other source (Ahrefs, Keywords Everywhere, …)
    review                    write the active list for a relevance read
    cut / cuts / keep         propose cuts, let the user QA them, apply
    estimate                  SERPs still to fetch = credits needed
    serps                     fetch (or import) one SERP per active query, full payload kept
    cluster                   group queries that share ranking URLs
    competition / vet         flag low-competition SERPs and clusters (a young domain ranks on page 1)
    taxonomy                  sample for proposing labels / validate taxonomy.json
    label                     plan, export batches, import results
    geo                       map the place each query names to city / county / metro / population
    needs                     map each cluster to a nudge, a motivation, a friction and a task, for stack ranking
    status                    where the project stands

No command knows anything about a niche. Project knowledge lives in taxonomy.json.
"""

import argparse
import csv
import gzip
import hashlib
import json
import os
import re
import shutil
import socket
import ssl
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import certifi
import duckdb

SSL_CTX = ssl.create_default_context(cafile=certifi.where())

# ---- Low competition ----------------------------------------------------------
# A SERP is low competition when a young domain ranks on page 1: a new site got
# there, so the SERP can be won. A cluster is low competition when any of its
# SERPs is.
MAX_AGE_YEARS = 3.0      # a domain registered more recently than this is young
TOP_N = 10               # … and it has to rank on page 1
SKIP_FREQ = 15           # a domain ranking for this many queries is a national player: never young
WHOIS_DELAY_S = 0.25
# Never young; not worth a WHOIS call or the rate-limit risk.
SKIP_DOMAINS = {
    "google.com", "youtube.com", "facebook.com", "instagram.com", "tiktok.com", "x.com",
    "twitter.com", "linkedin.com", "pinterest.com", "reddit.com", "quora.com", "wikipedia.org",
    "amazon.com", "ebay.com", "walmart.com", "yelp.com", "bbb.org", "mapquest.com",
    "nextdoor.com", "craigslist.org", "forbes.com", "usnews.com", "nytimes.com", "medium.com",
    "apple.com", "microsoft.com", "github.com", "indeed.com", "glassdoor.com", "trustpilot.com",
    "angi.com", "thumbtack.com", "homeadvisor.com", "houzz.com", "consumeraffairs.com",
}
INSTITUTION_TLDS = (".gov", ".edu", ".mil")

SCHEMA = """
CREATE TABLE IF NOT EXISTS queries (
    query VARCHAR PRIMARY KEY,
    status VARCHAR DEFAULT 'active',        -- active | proposed_cut | cut
    cut_reason VARCHAR,
    volume INTEGER, cpc DOUBLE, difficulty INTEGER, metrics_source VARCHAR,
    added_at TIMESTAMP DEFAULT now()
);
CREATE TABLE IF NOT EXISTS query_sources (   -- one row per (query, where it was found, from which seed)
    query VARCHAR, source VARCHAR, seed VARCHAR DEFAULT '', added_at TIMESTAMP DEFAULT now(),
    PRIMARY KEY (query, source, seed)
);
CREATE TABLE IF NOT EXISTS serps (
    query VARCHAR PRIMARY KEY, fetched_at TIMESTAMP, location VARCHAR, gl VARCHAR, hl VARCHAR,
    device VARCHAR, n_organic INTEGER, has_ai_overview BOOLEAN, has_local_pack BOOLEAN,
    paa_count INTEGER, ads_count INTEGER, features VARCHAR, raw_file VARCHAR
);
CREATE TABLE IF NOT EXISTS serp_organic (
    query VARCHAR, position INTEGER, url VARCHAR, domain VARCHAR,
    site VARCHAR,                            -- registrable domain (blog.example.com -> example.com)
    title VARCHAR, snippet VARCHAR
);
CREATE TABLE IF NOT EXISTS serp_extras (        -- what else Google put on the page, as JSON lists
    query VARCHAR PRIMARY KEY,
    paa VARCHAR,            -- People-also-ask questions
    related VARCHAR,        -- related searches
    local_pack VARCHAR,     -- businesses in the local pack
    ai_overview VARCHAR     -- text of the AI Overview, when Google shows one and it was captured
);
CREATE TABLE IF NOT EXISTS clusters (query VARCHAR PRIMARY KEY, cluster VARCHAR, cluster_size INTEGER);
CREATE TABLE IF NOT EXISTS domains (
    domain VARCHAR PRIMARY KEY, creation_date DATE, age_years DOUBLE,
    whois_status VARCHAR,                    -- ok | no_date | error | skipped
    vetted BOOLEAN DEFAULT false, checked_at TIMESTAMP
);
CREATE TABLE IF NOT EXISTS low_competition (     -- one row per query with a SERP
    query VARCHAR PRIMARY KEY,
    low_competition BOOLEAN,                 -- a young domain ranks on page 1
    low_competition_vetted BOOLEAN,          -- … and the user has vetted that domain
    low_competition_domains VARCHAR          -- the young domains, with their age
);
CREATE TABLE IF NOT EXISTS cluster_competition (
    cluster VARCHAR PRIMARY KEY, serps INTEGER, low_competition_serps INTEGER,
    low_competition BOOLEAN                  -- at least one of the cluster's SERPs is low competition
);
CREATE TABLE IF NOT EXISTS labels (query VARCHAR, field VARCHAR, value VARCHAR, PRIMARY KEY (query, field));
CREATE TABLE IF NOT EXISTS geo (
    query VARCHAR PRIMARY KEY, place_raw VARCHAR, city VARCHAR, state VARCHAR, county VARCHAR,
    metro VARCHAR, metro_type VARCHAR, city_population BIGINT, metro_population BIGINT,
    geo_match VARCHAR,       -- name_state | unique_name | county | state | largest_same_name | largest_same_county
    location_class VARCHAR   -- national | us_matched | us_region | foreign | unresolved
);
CREATE TABLE IF NOT EXISTS needs (          -- one row per cluster: why people search it; each column holds 'a | b'
    cluster VARCHAR PRIMARY KEY, nudge VARCHAR, motivation VARCHAR, friction VARCHAR, task VARCHAR
);
CREATE TABLE IF NOT EXISTS meta (key VARCHAR PRIMARY KEY, value VARCHAR);
"""


class Project:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.db_path = self.root / "data" / "queries.duckdb"
        self.raw = self.root / "data" / "serps" / "raw"
        self.review = self.root / "review"
        self.labels = self.root / "labels"
        self.taxonomy_path = self.root / "taxonomy.json"

    def connect(self) -> duckdb.DuckDBPyConnection:
        if not self.db_path.parent.exists():
            sys.exit(f"{self.root} is not a Query Explorer project — run: qe.py init")
        con = duckdb.connect(str(self.db_path))
        # projects made when the needs table was keyed by "topic": rebuild it keyed by cluster
        old_cols = [r[0] for r in con.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'needs'").fetchall()]
        old_needs = []
        if "topic" in old_cols:
            task = "task" if "task" in old_cols else "NULL"
            old_needs = con.execute(f"SELECT topic, nudge, motivation, friction, {task} FROM needs").fetchall()
            con.execute("DROP TABLE needs")
        con.execute(SCHEMA)
        if old_needs:
            con.executemany("INSERT INTO needs (cluster, nudge, motivation, friction, task) VALUES (?, ?, ?, ?, ?)", old_needs)
        con.execute("ALTER TABLE serp_extras ADD COLUMN IF NOT EXISTS ai_sources VARCHAR")   # cited domains
        con.execute("ALTER TABLE needs ADD COLUMN IF NOT EXISTS task VARCHAR")   # projects made before tasks
        return con

    def taxonomy(self) -> dict:
        if not self.taxonomy_path.exists():
            sys.exit(f"{self.taxonomy_path.name} not found — write it first (see: qe.py taxonomy sample)")
        return check_taxonomy(json.loads(self.taxonomy_path.read_text()))


def norm(q: str) -> str:
    return re.sub(r"\s+", " ", str(q).strip().lower())


def write_csv(path: Path, header: list, rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


# ---------------------------------------------------------------------------
# init / status
# ---------------------------------------------------------------------------

# A project's data never goes into the skill's repository. Its folder is a repository of its own.
PROJECT_GITIGNORE = """\
# Query Explorer project. Everything here is project data and is tracked, except:
__pycache__/
*.pyc
.DS_Store
.env
secrets.json
*.duckdb.wal
*.tmp
# GitHub refuses files over 100 MB. If data/queries.duckdb grows past that, uncomment the next
# line; the database can be rebuilt from data/serps/raw, labels/done and needs/done.
# data/queries.duckdb
"""


def cmd_init(p: Project, args) -> None:
    for d in (p.db_path.parent, p.raw, p.review, p.labels):
        d.mkdir(parents=True, exist_ok=True)
    seeds = p.root / "seeds.txt"
    if not seeds.exists():
        seeds.write_text("")
    ignore = p.root / ".gitignore"          # the project folder is its own repository: query-explorer-<project>
    if not ignore.exists():
        ignore.write_text(PROJECT_GITIGNORE)
    p.connect().close()
    print(f"Query Explorer project ready at {p.root}\n  put seed queries in {seeds.name}, one per line")


def cmd_status(p: Project, args) -> None:
    con = p.connect()
    one = lambda sql: con.execute(sql).fetchone()[0]   # noqa: E731
    print("queries by status: ", dict(con.execute("SELECT status, count(*) FROM queries GROUP BY 1").fetchall()))
    print("active by source:  ", dict(con.execute(
        "SELECT source, count(DISTINCT query) FROM query_sources JOIN queries USING (query) "
        "WHERE status = 'active' GROUP BY 1 ORDER BY 2 DESC").fetchall()))
    active = one("SELECT count(*) FROM queries WHERE status = 'active'")
    with_serp = one("SELECT count(*) FROM queries JOIN serps USING (query) WHERE status = 'active'")
    print(f"SERPs:              {with_serp} of {active} active queries")
    print(f"clusters:           {one('SELECT count(DISTINCT cluster) FROM clusters')}")
    print(f"low competition:    {one('SELECT count(*) FROM low_competition WHERE low_competition')} SERPs, "
          f"{one('SELECT count(*) FROM cluster_competition WHERE low_competition')} clusters "
          f"({one('SELECT count(*) FROM domains')} domains checked)")
    labeled = one("SELECT count(DISTINCT query) FROM labels JOIN queries USING (query) WHERE status = 'active'")
    print(f"labeled:            {labeled} of {active} active queries")


# ---------------------------------------------------------------------------
# Discovery: ingest
# ---------------------------------------------------------------------------

KEYS = {
    "query": ("query", "keyword", "term", "phrase", "q"),
    "volume": ("volume", "vol", "search_volume", "searchvolume", "sv", "avg_monthly_searches"),
    "cpc": ("cpc",),
    "difficulty": ("difficulty", "kd", "keyword_difficulty"),
    "seed": ("seed", "source_topic", "parent", "topic"),
}


def pick(row: dict, field: str):
    low = {str(k).strip().lower().replace(" ", "_"): v for k, v in row.items()}
    for k in KEYS[field]:
        if k in low and low[k] not in (None, ""):
            v = low[k]
            if isinstance(v, dict):                 # e.g. {"currency": "$", "value": "1.20"}
                v = v.get("value")
            return v
    return None


def to_num(v, cast=float):
    if v in (None, ""):
        return None
    try:
        return cast(float(str(v).replace(",", "").replace("$", "")))
    except ValueError:
        return None


def read_rows(path: Path) -> list[dict]:
    """Read queries from .txt, .csv/.tsv (incl. Ahrefs' UTF-16 exports), .json or .jsonl."""
    raw = path.read_bytes()
    enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    text = raw.decode(enc)
    suffix = path.suffix.lower()
    if suffix == ".json":
        data = json.loads(text)
        if isinstance(data, dict):                  # {"data": [...]} / {"rows": [...]}
            data = next((v for v in data.values() if isinstance(v, list)), [])
        return [r if isinstance(r, dict) else {"query": r} for r in data]
    if suffix == ".jsonl":
        out = []
        for line in text.splitlines():
            if line.strip():
                r = json.loads(line)
                out.append(r if isinstance(r, dict) else {"query": r})
        return out
    if suffix in (".csv", ".tsv"):
        first = text.split("\n", 1)[0]
        delim = "\t" if first.count("\t") > first.count(",") else ","
        return list(csv.DictReader(text.splitlines(), delimiter=delim))
    return [{"query": line} for line in text.splitlines() if line.strip() and not line.startswith("#")]


def ingest(con, rows: list[dict], source: str, seed_default: str = "") -> tuple[int, int]:
    """Merge rows into queries + query_sources. A query already cut stays cut."""
    before = con.execute("SELECT count(*) FROM queries").fetchone()[0]
    seen = 0
    for r in rows:
        q = pick(r, "query")
        if not q or not norm(q):
            continue
        q = norm(q)
        seen += 1
        vol, cpc, kd = to_num(pick(r, "volume"), int), to_num(pick(r, "cpc")), to_num(pick(r, "difficulty"), int)
        seed = norm(pick(r, "seed") or seed_default)
        con.execute("INSERT INTO queries (query) VALUES (?) ON CONFLICT DO NOTHING", [q])
        con.execute("INSERT INTO query_sources (query, source, seed) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                    [q, source, seed])
        if vol is not None or cpc is not None or kd is not None:
            con.execute("""
                UPDATE queries SET volume = coalesce(volume, ?), cpc = coalesce(cpc, ?),
                       difficulty = coalesce(difficulty, ?), metrics_source = coalesce(metrics_source, ?)
                WHERE query = ?""", [vol, cpc, kd, source, q])
    return seen, con.execute("SELECT count(*) FROM queries").fetchone()[0] - before


def cmd_add(p: Project, args) -> None:
    con = p.connect()
    for f in args.files:
        seen, new = ingest(con, read_rows(Path(f)), args.source, args.seed or "")
        print(f"{Path(f).name}: {seen} queries from '{args.source}', {new} new")


# ---- free discovery through the TroLabs gateway (keyword-research app) ------

def gateway(tool: str, arguments: dict) -> dict:
    url = os.environ.get("TROLABS_SEO_URL", "http://localhost:8787").rstrip("/") + "/mcp"
    token = os.environ.get("TROLABS_SEO_TOKEN")
    if not token:
        sys.exit("TROLABS_SEO_TOKEN is not set — the free discovery source needs the TroLabs gateway.")
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": tool, "arguments": arguments}}).encode()
    req = urllib.request.Request(url, data=body, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream"})
    ctx = SSL_CTX if url.startswith("https") else None
    with urllib.request.urlopen(req, timeout=120, context=ctx) as resp:
        text = resp.read().decode()
    if not text.lstrip().startswith("{"):                 # SSE framing: the reply is the last data line
        data = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
        text = next((d for d in reversed(data) if d.startswith("{")), "")
    try:
        msg = json.loads(text)
        payload = msg["result"]["content"][0]["text"]
    except (json.JSONDecodeError, KeyError, IndexError):
        sys.exit(f"unexpected reply from the gateway for {tool}: {text[:200]!r}")
    try:
        out = json.loads(payload)
    except json.JSONDecodeError:
        sys.exit(f"gateway error from {tool}: {payload[:300]}")
    if msg["result"].get("isError"):
        sys.exit(f"gateway error from {tool}: {out.get('error', out)}")
    return out


def cmd_discover(p: Project, args) -> None:
    seeds_file = Path(args.seeds) if args.seeds else p.root / "seeds.txt"
    seeds = [norm(s) for s in seeds_file.read_text().splitlines() if s.strip() and not s.startswith("#")]
    if not seeds:
        sys.exit(f"no seeds in {seeds_file}")
    con = p.connect()
    ingest(con, [{"query": s, "seed": s} for s in seeds], "seed")
    done = {r[0] for r in con.execute("SELECT DISTINCT seed FROM query_sources WHERE source = 'google_suggest'").fetchall()}
    todo = [s for s in seeds if s not in done][: args.limit or None]
    print(f"{len(seeds)} seeds, {len(seeds) - len(todo)} already expanded or deferred, expanding {len(todo)}")
    for i in range(0, len(todo), 5):                       # a few topics per job keeps jobs short
        chunk = todo[i:i + 5]
        job = gateway("discover_keywords", {"topics": chunk, "gl": args.gl, "hl": args.hl, "mode": args.mode})
        job_id = job.get("job_id")
        if not job_id:
            sys.exit(f"discover_keywords did not return a job: {job}")
        rows, offset = [], 0
        while True:
            state = gateway("get_job", {"app": "keyword-research", "job_id": job_id,
                                        "wait_seconds": 50, "offset": offset, "limit": 500})
            if state.get("status") == "running":
                continue
            if state.get("status") != "done":
                sys.exit(f"discovery job {job_id} ended as {state.get('status')}: {state}")
            rows += state["rows"]
            offset += state["returned"]
            if offset >= state["total"] or not state["returned"]:
                break
        seen, new = ingest(con, rows, "google_suggest")
        # mark seeds that returned nothing as expanded too, so a re-run skips them
        for s in chunk:
            con.execute("INSERT INTO query_sources VALUES (?, 'google_suggest', ?, now()) ON CONFLICT DO NOTHING", [s, s])
        print(f"  {', '.join(chunk)}: {seen} suggestions, {new} new")


# ---------------------------------------------------------------------------
# Cleaning: review -> propose cuts -> user QA -> apply
# ---------------------------------------------------------------------------

SOURCES_SQL = """
    SELECT query, string_agg(DISTINCT source, '+' ORDER BY source) AS sources,
           string_agg(DISTINCT nullif(seed, ''), ' | ' ORDER BY nullif(seed, '')) AS seeds
    FROM query_sources GROUP BY 1
"""


def cmd_review(p: Project, args) -> None:
    con = p.connect()
    rows = con.execute(f"""
        SELECT q.query, q.volume, s.sources, s.seeds
        FROM queries q LEFT JOIN ({SOURCES_SQL}) s USING (query)
        WHERE q.status = 'active' ORDER BY q.query""").fetchall()
    out = p.review / "active-queries.csv"
    write_csv(out, ["query", "volume", "sources", "seeds"], rows)
    print(f"{len(rows)} active queries -> {out}")


def cmd_cut(p: Project, args) -> None:
    """Propose cuts. Nothing is removed until `cuts apply`."""
    con = p.connect()
    n = 0
    if args.pattern:
        if not args.reason:
            sys.exit("--pattern needs --reason")
        n = con.execute("""UPDATE queries SET status = 'proposed_cut', cut_reason = ?
                           WHERE status = 'active' AND regexp_matches(query, ?) RETURNING query""",
                        [args.reason, args.pattern]).fetchall().__len__()
    for f in args.files:
        for r in read_rows(Path(f)):
            q, reason = pick(r, "query"), (r.get("reason") or args.reason or "irrelevant")
            if q:
                n += len(con.execute("""UPDATE queries SET status = 'proposed_cut', cut_reason = ?
                                        WHERE status = 'active' AND query = ? RETURNING query""",
                                     [reason, norm(q)]).fetchall())
    print(f"{n} queries proposed for cutting")


def cmd_cuts(p: Project, args) -> None:
    con = p.connect()
    qa = p.review / "proposed-cuts.csv"
    if args.action == "apply":
        kept = 0
        if qa.exists():
            for r in csv.DictReader(open(qa, newline="")):
                if (r.get("keep") or "").strip():
                    kept += len(con.execute("""UPDATE queries SET status = 'active', cut_reason = NULL
                                               WHERE status = 'proposed_cut' AND query = ? RETURNING query""",
                                            [norm(r["query"])]).fetchall())
        cut = len(con.execute("UPDATE queries SET status = 'cut' WHERE status = 'proposed_cut' RETURNING query").fetchall())
        left = con.execute("SELECT count(*) FROM queries WHERE status = 'active'").fetchone()[0]
        print(f"{cut} cut, {kept} kept by the user's review, {left} active queries remain")
        return
    rows = con.execute(f"""
        SELECT q.cut_reason, q.query, q.volume, s.sources, '' AS keep
        FROM queries q LEFT JOIN ({SOURCES_SQL}) s USING (query)
        WHERE q.status = 'proposed_cut' ORDER BY 1, q.volume DESC NULLS LAST, 2""").fetchall()
    write_csv(qa, ["reason", "query", "volume", "sources", "keep"], rows)
    by = defaultdict(list)
    for r in rows:
        by[r[0]].append(r)
    active = con.execute("SELECT count(*) FROM queries WHERE status = 'active'").fetchone()[0]
    print(f"{len(rows)} proposed cuts, {active} would stay active\n")
    for reason, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        vol = sum(r[2] or 0 for r in rs)
        print(f"  {reason}: {len(rs)} queries, {vol:,} searches/mo")
        print("      e.g. " + " | ".join(r[1] for r in rs[:6]))
    print(f"\nQA file: {qa}\n  put anything in the 'keep' column to keep a query, then run: cuts apply")


def cmd_keep(p: Project, args) -> None:
    con = p.connect()
    n = 0
    if args.pattern:
        n += len(con.execute("""UPDATE queries SET status = 'active', cut_reason = NULL
                                WHERE status <> 'active' AND regexp_matches(query, ?) RETURNING query""",
                             [args.pattern]).fetchall())
    for q in args.queries:
        n += len(con.execute("""UPDATE queries SET status = 'active', cut_reason = NULL
                                WHERE status <> 'active' AND query = ? RETURNING query""", [norm(q)]).fetchall())
    print(f"{n} queries restored to active")


# ---------------------------------------------------------------------------
# SERPs: estimate -> fetch (full payload to disk first) -> parse
# ---------------------------------------------------------------------------

def serpapi_key() -> str:
    key = os.environ.get("SERPAPI_API_KEY")
    if not key:
        sys.exit("SERPAPI_API_KEY is not set.")
    return key


def pending_serps(con) -> list[str]:
    return [r[0] for r in con.execute("""
        SELECT query FROM queries WHERE status = 'active' AND query NOT IN (SELECT query FROM serps)
        ORDER BY volume DESC NULLS LAST, query""").fetchall()]


def cmd_estimate(p: Project, args) -> None:
    con = p.connect()
    todo = pending_serps(con)
    active = con.execute("SELECT count(*) FROM queries WHERE status = 'active'").fetchone()[0]
    proposed = con.execute("SELECT count(*) FROM queries WHERE status = 'proposed_cut'").fetchone()[0]
    print(f"active queries:      {active}")
    print(f"already have a SERP: {active - len(todo)}")
    print(f"SERPs to fetch:      {len(todo)}  (= SerpAPI searches, 1 credit each)")
    with_text, token_only = con.execute("""
        SELECT count(*) FILTER (x.ai_overview IS NOT NULL),
               count(*) FILTER (s.has_ai_overview AND x.ai_overview IS NULL)
        FROM serps s JOIN queries q ON q.query = s.query AND q.status = 'active'
        LEFT JOIN serp_extras x ON x.query = s.query""").fetchone()
    print(f"AI Overview text:    captured for {with_text}; shown by Google but not captured for {token_only}")
    print(f"  with --ai-overviews the fetch may cost up to {2 * len(todo)} (one extra search per overview that "
          f"arrives without text); --refetch-ai-overviews would add {2 * token_only} for the {token_only} already stored")
    if proposed:
        print(f"note: {proposed} proposed cuts are still unreviewed — run `cuts`, get the user's QA, then `cuts apply`")
    if os.environ.get("SERPAPI_API_KEY"):
        try:
            url = "https://serpapi.com/account.json?api_key=" + urllib.parse.quote(serpapi_key())
            acct = json.load(urllib.request.urlopen(url, timeout=30, context=SSL_CTX))
            # whitelist: the account payload also carries the API key
            print(f"SerpAPI searches left: {acct.get('total_searches_left')} "
                  f"(plan: {acct.get('plan_searches_left')} of {acct.get('searches_per_month')} this month)")
        except Exception as e:  # noqa: BLE001
            print(f"could not read SerpAPI balance: {type(e).__name__}")
    else:
        print("SERPAPI_API_KEY is not set — balance unknown")


def domain_of(url: str) -> str:
    return urllib.parse.urlparse(url).netloc.lower().removeprefix("www.")


def raw_name(query: str, location: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", query)[:60].strip("-")
    return f"{slug}-{hashlib.sha1(f'{query}|{location}'.encode()).hexdigest()[:8]}.json.gz"


def ai_overview_text(aio: dict) -> str:
    """The whole AI Overview as plain text, in order: headings, paragraphs, lists with their sub-lists
    and local businesses, tables, and code blocks (Google puts letter and form templates in those)."""
    out = []

    def items(entries, depth):
        for item in entries or []:
            if not isinstance(item, dict):
                if item:
                    out.append(f"{'  ' * depth}- {item}")
                continue
            local = item.get("local_result") or {}
            place = ", ".join(str(local[k]) for k in ("title", "type", "address", "price") if local.get(k))
            text = " — ".join(x for x in (place, item.get("title"), item.get("snippet")) if x)
            if text:
                out.append(f"{'  ' * depth}- {text}")
            items(item.get("list"), depth + 1)
            walk(item.get("text_blocks"))

    def walk(blocks):
        for b in blocks or []:
            if not isinstance(b, dict):
                continue
            if b.get("snippet"):
                out.append(f"## {b['snippet']}" if b.get("type") == "heading" else b["snippet"])
            if b.get("code"):
                out.append(b["code"])
            for row in b.get("table") or []:
                out.append(" | ".join(str(c) for c in row) if isinstance(row, list) else str(row))
            items(b.get("list"), 0)
            walk(b.get("text_blocks"))

    walk(aio.get("text_blocks"))
    return "\n".join(out)


def ai_overview_pending(payload: dict) -> str | None:
    """The page token, when Google showed an AI Overview but the search returned no text for it.
    SerpAPI then needs a second request, within a minute, which costs a search of its own."""
    aio = payload.get("ai_overview") or {}
    return aio.get("page_token") if not aio.get("text_blocks") else None


def store_serp(con, query: str, payload: dict, raw_file: str) -> None:
    sp = payload.get("search_parameters", {})
    organic = payload.get("organic_results", [])
    feature_keys = ("ai_overview", "local_results", "related_questions", "ads", "knowledge_graph",
                    "inline_videos", "top_stories", "discussions_and_forums", "shopping_results",
                    "answer_box", "inline_images")
    con.execute("DELETE FROM serp_organic WHERE query = ?", [query])
    con.executemany("INSERT INTO serp_organic VALUES (?, ?, ?, ?, ?, ?, ?)", [
        [query, o.get("position"), o["link"], domain_of(o["link"]), registrable(domain_of(o["link"])),
         o.get("title"), o.get("snippet")]
        for o in organic if o.get("link")])
    con.execute("INSERT OR REPLACE INTO serps VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
        query, payload.get("search_metadata", {}).get("created_at") and datetime.now(),
        sp.get("location_used") or sp.get("location_requested"), sp.get("gl"), sp.get("hl"), sp.get("device"),
        len(organic), "ai_overview" in payload, bool(payload.get("local_results")),
        len(payload.get("related_questions") or []), len(payload.get("ads") or []),
        ",".join(k for k in feature_keys if payload.get(k)), raw_file])
    local = payload.get("local_results")
    local = local.get("places", []) if isinstance(local, dict) else (local or [])
    aio = payload.get("ai_overview") or {}
    dump = lambda xs: json.dumps([x for x in xs if x], ensure_ascii=False) if xs else None   # noqa: E731
    sources = list(dict.fromkeys(domain_of(r.get("link") or "") for r in aio.get("references") or []))
    con.execute("""INSERT OR REPLACE INTO serp_extras (query, paa, related, local_pack, ai_overview, ai_sources)
                   VALUES (?, ?, ?, ?, ?, ?)""", [
        query,
        dump([r.get("question") for r in payload.get("related_questions") or []][:8]),
        dump([r.get("query") for r in payload.get("related_searches") or []][:10]),
        dump([r.get("title") for r in local if isinstance(r, dict)][:5]),
        ai_overview_text(aio) or None, dump(sources[:8])])


def cmd_serps(p: Project, args) -> None:
    con = p.connect()
    p.raw.mkdir(parents=True, exist_ok=True)

    if args.reparse:                                     # new signals from payloads already on disk
        n = missing = 0
        for q, raw in con.execute("SELECT query, raw_file FROM serps").fetchall():
            path = p.raw / (raw or "")
            if not raw or not path.exists():
                missing += 1
                continue
            fetched = con.execute("SELECT fetched_at FROM serps WHERE query = ?", [q]).fetchone()[0]
            store_serp(con, q, json.load(gzip.open(path)), raw)
            con.execute("UPDATE serps SET fetched_at = ? WHERE query = ?", [fetched, q])
            n += 1
        print(f"re-parsed {n} SERPs from disk, nothing fetched" + (f"; {missing} have no payload on disk" if missing else ""))
        return

    if args.import_dir:                                  # re-parse payloads fetched elsewhere
        n = 0
        for f in sorted(Path(args.import_dir).glob("*.json.gz")):
            payload = json.load(gzip.open(f))
            q = norm(payload.get("search_parameters", {}).get("q", ""))
            if not q:
                continue
            if not (p.raw / f.name).exists():
                shutil.copy(f, p.raw / f.name)
            ingest(con, [{"query": q}], "serp_import")
            store_serp(con, q, payload, f.name)
            n += 1
        print(f"imported {n} SERP payloads from {args.import_dir}")
        return

    key_needed = True
    refetch = []
    if args.refetch_ai_overviews:        # SERPs already stored whose overview text was never captured
        for q, raw in con.execute("""SELECT s.query, s.raw_file FROM serps s JOIN queries q USING (query)
                                     WHERE q.status = 'active'""").fetchall():
            path = p.raw / (raw or "")
            if raw and path.exists() and ai_overview_pending(json.load(gzip.open(path))):
                refetch.append(q)
    todo = pending_serps(con)
    if not todo and not refetch:
        print("every active query already has a SERP")
        return
    floor = len(todo) + 2 * len(refetch)
    worst = floor + (len(todo) if args.ai_overviews else 0)
    if args.max is None or (args.max < floor and not args.partial):
        extra = ""
        if args.ai_overviews or refetch:
            extra = (f" With AI Overview text it is up to {worst}: one more search for each SERP whose overview "
                     f"comes back without its text" +
                     (f", and two for each of the {len(refetch)} stored SERPs being re-fetched" if refetch else "") + ".")
        sys.exit(f"{len(todo)} SERPs to fetch = {len(todo)} SerpAPI credits.{extra} This command spends them only "
                 f"when told the ceiling: re-run with --max <number> after the user has approved it "
                 f"(--partial with a smaller --max fetches the highest-volume ones first).")
    if args.partial:
        todo = todo[: args.max]
        refetch = []
    key = serpapi_key()
    import threading
    lock = threading.Lock()
    budget = {"left": args.max - len(todo) - len(refetch)}     # what remains for AI Overview follow-ups
    stats = {"overviews": 0, "skipped": 0}

    def get(params: dict) -> bytes:
        with urllib.request.urlopen("https://serpapi.com/search.json?" + urllib.parse.urlencode(params),
                                    timeout=90, context=SSL_CTX) as resp:
            return resp.read()

    def fetch(q: str, force: bool = False):
        name = raw_name(q, args.location)
        path = p.raw / name
        if path.exists() and not force:                  # fetched before, parse again from disk
            return q, json.load(gzip.open(path)), name, None
        params = {"engine": "google", "q": q, "api_key": key, "gl": args.gl, "hl": args.hl,
                  "device": args.device, "num": 10}
        if args.location:
            params["location"] = args.location
        try:
            payload = json.loads(get(params))
            token = ai_overview_pending(payload)
            if token and (args.ai_overviews or force):
                with lock:                               # the follow-up is a search of its own
                    ok = budget["left"] > 0
                    budget["left"] -= ok
                if ok:
                    try:                                 # the token dies within a minute: ask now
                        more = json.loads(get({"engine": "google_ai_overview", "page_token": token, "api_key": key}))
                        if (more.get("ai_overview") or {}).get("text_blocks"):
                            payload["ai_overview"] = {**more["ai_overview"], "page_token": token}
                            with lock:
                                stats["overviews"] += 1
                    except Exception:  # noqa: BLE001 — keep the SERP even if the overview fails
                        pass
                else:
                    with lock:
                        stats["skipped"] += 1
            with gzip.open(path, "wb") as fh:            # to disk before anything is parsed
                fh.write(json.dumps(payload).encode())
            return q, payload, name, None
        except Exception as e:  # noqa: BLE001
            return q, None, name, f"{type(e).__name__}: {str(e)[:80]}".replace(key, "***")

    ok = failed = 0
    jobs = [(q, False) for q in todo] + [(q, True) for q in refetch]
    with ThreadPoolExecutor(max_workers=6) as pool:      # DB writes stay on this thread
        for fut in as_completed([pool.submit(fetch, q, force) for q, force in jobs]):
            q, payload, name, err = fut.result()
            if err or payload is None or payload.get("error"):
                failed += 1
                print(f"  failed: {q} — {err or payload.get('error')}")
                continue
            store_serp(con, q, payload, name)
            ok += 1
            if ok % 25 == 0:
                print(f"  {ok}/{len(jobs)} fetched")
    print(f"{ok} SERPs stored, {failed} failed (re-run to retry the failures)")
    if args.ai_overviews or refetch:
        print(f"AI Overview text captured by a follow-up search for {stats['overviews']} of them"
              + (f"; {stats['skipped']} left without it because the ceiling was reached" if stats["skipped"] else ""))
    with_text, token_only = con.execute("""
        SELECT count(*) FILTER (x.ai_overview IS NOT NULL),
               count(*) FILTER (s.has_ai_overview AND x.ai_overview IS NULL)
        FROM serps s LEFT JOIN serp_extras x USING (query)""").fetchone()
    print(f"AI Overviews: {with_text} with text, {token_only} shown by Google but text not captured")


# ---------------------------------------------------------------------------
# Clustering — done by the keyword-research app, through the gateway
# ---------------------------------------------------------------------------

def cmd_cluster(p: Project, args) -> None:
    """Send each query's page-1 URLs to the keyword-research app and store its clusters.

    The clustering method lives in that app only, so a change there reaches every
    project. No SerpAPI searches: the app clusters the SERPs already on disk here."""
    con = p.connect()
    serps = [{"keyword": q, "urls": urls} for q, urls in con.execute(f"""
        SELECT o.query, list(o.url ORDER BY o.position)
        FROM serp_organic o JOIN queries q USING (query)
        WHERE q.status = 'active' AND o.position <= {TOP_N} GROUP BY 1 ORDER BY 1""").fetchall()]
    if len(serps) < 2:
        sys.exit("fewer than two active queries have a SERP — fetch SERPs first")
    job = gateway("cluster_serps", {"serps": serps, "common_urls": args.common_urls, "max_organic_urls": TOP_N})
    job_id = job.get("job_id")
    if not job_id:
        sys.exit(f"cluster_serps did not return a job: {job}")
    rows, offset = [], 0
    while True:
        state = gateway("get_job", {"app": "keyword-research", "job_id": job_id,
                                    "wait_seconds": 50, "offset": offset, "limit": 500})
        if state.get("status") == "running":
            continue
        if state.get("status") != "done":
            sys.exit(f"clustering job {job_id} ended as {state.get('status')}: {state}")
        rows += state["rows"]
        offset += state["returned"]
        if offset >= state["total"] or not state["returned"]:
            break

    groups = defaultdict(list)
    for r in rows:
        groups[r["cluster"]].append(r["keyword"])
    volume = dict(con.execute("SELECT query, volume FROM queries").fetchall())
    out = []
    for members in groups.values():
        # membership is the app's; the display name is the highest-volume member
        label = min(members, key=lambda q: (-(volume.get(q) or 0), len(q), q))
        out += [(q, label, len(members)) for q in members]
    con.execute("DELETE FROM clusters")
    con.executemany("INSERT INTO clusters VALUES (?, ?, ?)", out)
    con.execute("INSERT OR REPLACE INTO meta VALUES ('common_urls', ?)", [str(args.common_urls)])
    refresh_low_competition(con)
    multi = sum(1 for g in groups.values() if len(g) > 1)
    print(f"{len(out)} queries -> {len(groups)} clusters ({multi} with more than one query, "
          f"{len(groups) - multi} singletons) at {args.common_urls} shared URLs")
    for cluster, size in con.execute(
            "SELECT cluster, cluster_size FROM clusters GROUP BY 1, 2 ORDER BY 2 DESC, 1 LIMIT 15").fetchall():
        print(f"  [{size}] {cluster}")


# ---------------------------------------------------------------------------
# Low competition
# ---------------------------------------------------------------------------

def refresh_low_competition(con) -> tuple[int, int, int, int]:
    """Rebuild the stored flags from domain ages, SERPs and clusters.
    -> (SERPs, low-competition SERPs, clusters, low-competition clusters)"""
    max_age = float((con.execute("SELECT value FROM meta WHERE key = 'max_age_years'").fetchone()
                     or [MAX_AGE_YEARS])[0])
    con.execute("DELETE FROM low_competition")
    con.execute(f"""
        INSERT INTO low_competition
        SELECT s.query,
               coalesce(bool_or(d.age_years < {max_age}), false),
               coalesce(bool_or(d.age_years < {max_age} AND d.vetted), false),
               string_agg(DISTINCT d.domain || ' (' || d.age_years || 'y)', ', ')
                   FILTER (d.age_years < {max_age})
        FROM serps s JOIN queries q ON q.query = s.query AND q.status = 'active'
        LEFT JOIN serp_organic o ON o.query = s.query AND o.position <= {TOP_N}
        LEFT JOIN domains d ON d.domain = o.site
        GROUP BY 1""")
    con.execute("DELETE FROM cluster_competition")
    con.execute("""
        INSERT INTO cluster_competition
        SELECT c.cluster, count(*), count(*) FILTER (lc.low_competition), bool_or(lc.low_competition)
        FROM clusters c JOIN low_competition lc USING (query) GROUP BY 1""")
    return con.execute("""
        SELECT (SELECT count(*) FROM low_competition),
               (SELECT count(*) FROM low_competition WHERE low_competition),
               (SELECT count(*) FROM cluster_competition),
               (SELECT count(*) FROM cluster_competition WHERE low_competition)""").fetchone()


_SECOND_LEVEL = {"co", "com", "org", "net", "gov", "ac", "edu"}


def registrable(domain: str) -> str:
    """blog.example.com -> example.com; example.co.uk stays whole. WHOIS wants this form."""
    parts = domain.split(".")
    if len(parts) <= 2:
        return domain
    n = 3 if (len(parts[-1]) == 2 and parts[-2] in _SECOND_LEVEL) else 2
    return ".".join(parts[-n:])


def cmd_competition(p: Project, args) -> None:
    import whois                                           # python-whois
    socket.setdefaulttimeout(5)                            # slow registrars otherwise stall ~10s each

    con = p.connect()
    known = {r[0] for r in con.execute("SELECT domain FROM domains").fetchall()}
    ranked = con.execute(f"""
        SELECT o.site AS d, count(DISTINCT o.query) AS n
        FROM serp_organic o JOIN queries q USING (query)
        WHERE q.status = 'active' AND o.position <= {TOP_N} AND o.domain <> ''
        GROUP BY 1""").fetchall()
    todo, skipped = [], 0
    for d, n in ranked:
        if d in known:
            continue
        if d in SKIP_DOMAINS or d.endswith(INSTITUTION_TLDS) or n >= args.skip_freq:
            con.execute("INSERT OR REPLACE INTO domains VALUES (?, NULL, NULL, 'skipped', false, now())", [d])
            skipped += 1
        else:
            todo.append(d)
    todo = sorted(todo)[: args.limit or None]
    print(f"{len(ranked)} domains on page 1 · {len(known)} already checked · {skipped} skipped as "
          f"majors/institutions/high-frequency · WHOIS for {len(todo)}")

    def lookup(dom: str):
        time.sleep(WHOIS_DELAY_S)
        try:
            created = whois.whois(dom).creation_date
            if isinstance(created, list):
                created = min(c for c in created if c)
            if created and created.tzinfo:                 # some registrars return tz-aware datetimes
                created = created.replace(tzinfo=None)
            return dom, created, "ok" if created else "no_date"
        except Exception:  # noqa: BLE001 — unparseable or missing WHOIS
            return dom, None, "error"

    done = 0
    with ThreadPoolExecutor(max_workers=8) as pool:        # distinct registrars, so parallel is polite
        for fut in as_completed([pool.submit(lookup, d) for d in todo]):
            dom, created, status = fut.result()
            age = round((datetime.now() - created).days / 365.25, 2) if created else None
            con.execute("INSERT OR REPLACE INTO domains VALUES (?, ?, ?, ?, false, now())",
                        [dom, created, age, status])
            done += 1
            if done % 25 == 0 or done == len(todo):
                print(f"  {done}/{len(todo)} looked up")

    con.execute("INSERT OR REPLACE INTO meta VALUES ('max_age_years', ?)", [str(args.max_age)])
    cands = con.execute(f"""
        SELECT d.domain, d.creation_date, d.age_years, d.vetted,
               count(DISTINCT o.query) AS queries, round(avg(o.position), 1) AS avg_position,
               string_agg(DISTINCT c.cluster, ' | ') AS clusters
        FROM domains d
        JOIN serp_organic o ON o.site = d.domain AND o.position <= {TOP_N}
        JOIN queries q ON q.query = o.query AND q.status = 'active'
        LEFT JOIN clusters c ON c.query = o.query
        WHERE d.age_years < {args.max_age}
        GROUP BY 1, 2, 3, 4 ORDER BY queries DESC, d.age_years""").fetchall()
    out = p.review / "low-competition-domains.csv"
    write_csv(out, ["domain", "creation_date", "age_years", "vetted", "queries_ranking",
                    "avg_position", "clusters"], cands)
    n_q, n_low, n_c, n_c_low = refresh_low_competition(con)
    errors = con.execute("SELECT count(*) FROM domains WHERE whois_status IN ('error', 'no_date')").fetchone()[0]
    print(f"\n{n_low} of {n_q} SERPs are low competition "
          f"(a domain under {args.max_age:g} years old ranks on page 1)")
    print(f"{n_c_low} of {n_c} clusters are low competition")
    print(f"{len(cands)} domains behind those flags -> {out}")
    if errors:
        print(f"{errors} domains had no usable WHOIS record (age unknown, so they flag nothing)")
    for d in cands[:12]:
        print(f"  {d[0]}  {d[2]}y  ranks for {d[4]} queries (avg position {d[5]})")


def cmd_vet(p: Project, args) -> None:
    """Mark the domains behind a low-competition flag that the user has confirmed are real,
    ranking sites (not parked or spam)."""
    con = p.connect()
    for d in args.domains:
        con.execute("UPDATE domains SET vetted = ? WHERE domain = ?", [not args.undo, d.lower()])
    refresh_low_competition(con)
    print(f"{len(args.domains)} domains {'un' if args.undo else ''}vetted")


# ---------------------------------------------------------------------------
# Enrichment: taxonomy + labels
# ---------------------------------------------------------------------------

def check_taxonomy(t: dict) -> dict:
    """Validate taxonomy.json. A field is one of:
      enum   one value from a list (the default)
      multi  any number of values from a list, for what a results page holds several of
      text   free text
    An enum whose values carry "subcategories" is a tree: every query gets a category and,
    where the category has them, one of its subcategories (stored as <key>_sub)."""
    errs = []
    fields = t.get("fields")
    if not isinstance(fields, list) or not fields:
        sys.exit("taxonomy.json needs a non-empty \"fields\" list")
    seen = set()
    for f in fields:
        k = f.get("key", "")
        if not re.fullmatch(r"[a-z][a-z0-9_]*", k):
            errs.append(f"field key {k!r} must be snake_case")
        if k in seen or k in RESERVED or k.endswith("_sub"):
            errs.append(f"field key {k!r} is duplicated, reserved, or ends in _sub")
        seen.add(k)
        f.setdefault("label", k.replace("_", " ").capitalize())
        f.setdefault("type", "enum")
        if f["type"] in ("enum", "multi"):
            vals = [v if isinstance(v, dict) else {"value": v} for v in f.get("values") or []]
            if len(vals) < 2:
                errs.append(f"field {k!r} needs at least two values")
            f["values"] = vals
            names = [v["value"] for v in vals]
            if len(set(names)) != len(names):
                errs.append(f"field {k!r} has duplicate values")
            for v in vals:
                subs = [x if isinstance(x, dict) else {"value": x} for x in v.get("subcategories") or []]
                if subs:
                    if f["type"] != "enum":
                        errs.append(f"field {k!r}: only an enum can have subcategories")
                    if len(subs) < 2:
                        errs.append(f"{k!r} › {v['value']!r}: a category splits into at least two subcategories")
                    v["subcategories"] = subs
        elif f["type"] != "text":
            errs.append(f"field {k!r}: type must be enum, multi or text")
    if errs:
        sys.exit("taxonomy.json:\n  " + "\n  ".join(errs))
    return t


def is_tree(f: dict) -> bool:
    return f.get("type") == "enum" and any(v.get("subcategories") for v in f.get("values", []))


RESERVED = {"query", "status", "cut_reason", "volume", "cpc", "difficulty", "sources", "seeds",
            "cluster", "cluster_size", "low_competition", "low_competition_vetted",
            "low_competition_domains", "cluster_low_competition", "serp",
            "place", "place_state", "city", "state", "county", "metro", "city_population",
            "metro_population", "geo_match", "location_class",
            "nudge", "motivation", "friction", "task", "role", "site"}

# Labeled on every project, whatever the taxonomy says: the model only copies out
# the place as written; `qe.py geo` does all the matching against reference data.
BUILTIN_FIELDS = [
    {"key": "place", "label": "Place named", "type": "text",
     "description": "The city, county, region or state explicitly named in the query, in title case "
                    "(\"Orange County\", \"Long Island\", \"Fresno\"), or null. \"near me\" and similar "
                    "phrases are not a location. Never infer a place that is not written in the query. "
                    "Output the place name only, without the state."},
    {"key": "place_state", "label": "State named", "type": "text",
     "description": "The 2-letter US state code, if a state is explicitly named or abbreviated in the "
                    "query, or the named city is unambiguously a well-known city (\"fresno\" -> CA, "
                    "\"denver\" -> CO); otherwise null. Null for places outside the US."},
]


def all_fields(t: dict) -> list:
    """Every key the labeling pass returns: the taxonomy's fields, a <key>_sub after each
    tree, and the built-in place fields."""
    out = []
    for f in t["fields"]:
        out.append(f)
        if is_tree(f):
            pairs = {v["value"]: [x["value"] for x in v.get("subcategories", [])] for v in f["values"]}
            out.append({"key": f["key"] + "_sub", "label": f.get("sub_label", "Subcategory"), "type": "sub",
                        "of": f["key"], "pairs": pairs})
    return out + ([] if t.get("geo") is False else BUILTIN_FIELDS)


def digest_sql(where: str) -> str:
    """One row per query with what Google shows for it, for the labeling model."""
    return f"""
        SELECT q.query, q.volume, c.cluster, s.features,
               (SELECT list({{'d': o.domain, 't': o.title, 's': o.snippet}} ORDER BY o.position)
                FROM serp_organic o WHERE o.query = q.query AND o.position <= 6) AS top,
               x.paa, x.related, x.local_pack, x.ai_overview, x.ai_sources, s.has_ai_overview
        FROM queries q LEFT JOIN clusters c USING (query) LEFT JOIN serps s USING (query)
        LEFT JOIN serp_extras x USING (query)
        WHERE q.status = 'active' AND {where}
    """


# The AI Overview is passed whole, never cut: its caveats and later sections are where frictions and the
# split between different readers show.
def serp_block(features, top, paa, related, local_pack, ai_overview, ai_sources=None, has_aio=False) -> dict:
    """The SERP as the model reads it. Shared by the label and user-needs passes."""
    d = {}
    if features:
        d["serp_features"] = features
    if top:
        d["top_results"] = [f"{t['d']} — {t['t']}" + (f" :: {t['s'][:140]}" if t.get("s") else "") for t in top]
    if ai_overview:
        d["ai_overview"] = ai_overview
        if ai_sources:
            d["ai_overview_sources"] = json.loads(ai_sources)
    elif has_aio:
        d["ai_overview"] = "(Google shows an AI Overview for this query; its text was not captured)"
    for key, raw, n in (("people_also_ask", paa, 5), ("related_searches", related, 6), ("local_pack", local_pack, 3)):
        if raw:
            d[key] = json.loads(raw)[:n]
    return d


def digest_row(r) -> dict:
    d = {"query": r[0]}
    if r[1] is not None:
        d["volume"] = r[1]
    if r[2] and r[2] != r[0]:
        d["cluster"] = r[2]
    d.update(serp_block(*r[3:11]))
    return d


def require_serps(con, args, what: str) -> None:
    """Analysis reads the SERP. Stop if active queries have none, unless told otherwise."""
    missing = len(pending_serps(con))
    if missing and not getattr(args, "without_serps", False):
        sys.exit(f"{missing} active queries have no SERP, and {what} is meant to read it. Fetch them first "
                 f"(qe.py estimate, then serps), cut them, or pass --without-serps to go ahead on wording alone.")


def cmd_taxonomy(p: Project, args) -> None:
    if args.action == "check":
        t = p.taxonomy()
        print(f"taxonomy ok: {len(t['fields'])} fields — " + ", ".join(
f"{f['key']} ({len(f['values'])} values" + (", several per query" if f["type"] == "multi" else "")
            + (", with subcategories" if is_tree(f) else "") + ")" if f["type"] != "text" else f"{f['key']} (text)"
            for f in t["fields"]))
        return
    # sample: spread across clusters so the proposal sees the whole space
    con = p.connect()
    rows = con.execute(digest_sql("true") + """
        QUALIFY row_number() OVER (PARTITION BY coalesce(c.cluster, q.query)
                                   ORDER BY q.volume DESC NULLS LAST, q.query) = 1
        ORDER BY hash(q.query) LIMIT ?""", [args.n]).fetchall()
    for r in rows:
        print(json.dumps(digest_row(r), ensure_ascii=False))


def labeling_prompt(t: dict) -> str:
    lines = ["# Labeling instructions", ""]
    if t.get("context"):
        lines += [t["context"].strip(), ""]
    lines += ["Label every search query in the batch. Each input line is a JSON object: the query, and — when",
              "its SERP was fetched — the cluster it belongs to and what Google shows for it: the SERP features",
              "present, the top results (domain — title :: snippet), the AI Overview text, the People-also-ask",
              "questions, the related searches and the local pack.", "",
              "The SERP is the evidence. Google has already decided what this query means: which kinds of",
              "sites rank, what their titles promise, whether there is a local pack, ads or an AI Overview,",
              "and which follow-up questions people ask. Read that first and label what it shows, even where",
              "the wording of the query alone would suggest something else. A query with no SERP data is",
              "labeled from its wording and its cluster.", "",
              "When `ai_overview` is present, always read it. It is Google's own answer to the query: what",
              "it chose to explain, in what order, under which headings, and which sites it cites, show what",
              "Google's systems think has to be addressed for this searcher. Weigh it with the titles.", "",
              "Start with the titles of the ranking pages. Taken together they say who Google thinks is",
              "searching and what that person wants to see: a firm to hire, a template to copy, a definition,",
              "a tool, a forum of people in the same spot. Ask what one page would have to be to sit among",
              "them, and label the query as that. A label the results page would not back up is misleading,",
              "however reasonable it sounds.", "",
              "## Fields", ""]
    for f in all_fields(t):
        if f["type"] == "sub":
            continue                                   # described with its parent, below
        tree = is_tree(f)
        lines.append(f"### `{f['key']}`" + (f" and `{f['key']}_sub`" if tree else "") + f" — {f['label']}")
        if f.get("description"):
            lines.append(f["description"].strip())
        if f["type"] in ("enum", "multi"):
            if tree:
                lines.append(f"Every query belongs to exactly one category (`{f['key']}`). Where the category "
                             f"lists subcategories, pick exactly one of them for `{f['key']}_sub`; where it "
                             f"lists none, `{f['key']}_sub` is null. The rule after each name says what "
                             "belongs there and what does not.")
            elif f["type"] == "multi":
                lines.append("A JSON list of every value that applies, in the order given here; an empty list "
                             "if none does. List what is there, not what should be.")
            else:
                lines.append("One of:")
            for v in f["values"]:
                lines.append(f"- `{v['value']}`" + (f" — {v['description']}" if v.get("description") else ""))
                for x in v.get("subcategories", []):
                    lines.append(f"  - `{x['value']}`" + (f" — {x['description']}" if x.get("description") else ""))
        else:
            lines.append("Free text, or null.")
        lines.append("")
    keys = ", ".join(f'"{f["key"]}": …' for f in all_fields(t))
    lines += ["## Output", "",
              "One JSON object per input query, one per line (JSONL), in the same order, nothing else:", "",
              f'`{{"query": "<echoed exactly>", {keys}}}`', "",
              "Use only the listed values for enum fields. Do not skip a query."]
    return "\n".join(lines) + "\n"


def unlabeled_where(t: dict) -> str:
    n = len(all_fields(t))
    return f"(SELECT count(*) FROM labels l WHERE l.query = q.query) < {n}"


def cmd_label(p: Project, args) -> None:
    t = p.taxonomy()
    con = p.connect()
    todo_dir, done_dir = p.labels / "todo", p.labels / "done"

    if args.action == "plan":
        n = con.execute(f"SELECT count(*) FROM queries q WHERE status = 'active' AND {unlabeled_where(t)}").fetchone()[0]
        batches = -(-n // args.size)
        has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
        runner = "session" if n <= args.session_max or not has_key else "batch_api"
        print(json.dumps({"queries_to_label": n, "batch_size": args.size, "batches": batches,
                          "anthropic_api_key_set": has_key, "recommended_runner": runner,
                          "why": (f"{n} queries is within the in-session limit of {args.session_max}"
                                  if n <= args.session_max else
                                  "above the in-session limit; the Batch API is cheaper and does not use session context"
                                  if has_key else
                                  "above the in-session limit but ANTHROPIC_API_KEY is not set — in-session is the only option")}, indent=2))
        return

    if args.action == "export":
        require_serps(con, args, "labeling")
        for d in (todo_dir, done_dir):
            d.mkdir(parents=True, exist_ok=True)
        for f in todo_dir.glob("batch-*.jsonl"):
            f.unlink()
        # cluster-mates travel together so they are judged consistently
        rows = con.execute(digest_sql(unlabeled_where(t)) +
                           " ORDER BY coalesce(c.cluster, q.query), q.volume DESC NULLS LAST, q.query").fetchall()
        for i in range(0, len(rows), args.size):
            with open(todo_dir / f"batch-{i // args.size + 1:04d}.jsonl", "w") as fh:
                for r in rows[i:i + args.size]:
                    fh.write(json.dumps(digest_row(r), ensure_ascii=False) + "\n")
        (p.labels / "PROMPT.md").write_text(labeling_prompt(t))
        print(f"{len(rows)} queries -> {-(-len(rows) // args.size)} batches in {todo_dir}")
        print(f"instructions: {p.labels / 'PROMPT.md'}\nwrite each result to {done_dir}/<same file name>")
        return

    # import
    files = [Path(f) for f in args.files] or sorted(done_dir.glob("*.jsonl"))
    fields = {f["key"]: f for f in all_fields(t)}
    allowed = {k: [v["value"] for v in f["values"]] for k, f in fields.items() if f["type"] in ("enum", "multi")}
    active = {r[0] for r in con.execute("SELECT query FROM queries WHERE status = 'active'").fetchall()}
    blank = lambda v: v is None or str(v).strip().lower() in ("", "null", "none")   # noqa: E731
    ok, bad = 0, []
    for f in files:
        for line in f.read_text().splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                bad.append((f.name, line[:60], "not JSON"))
                continue
            q = norm(r.get("query", ""))
            if q not in active:
                bad.append((f.name, q, "not an active query"))
                continue
            row_ok, out = True, {}
            for k, fld in fields.items():
                v = r.get(k)
                if fld["type"] == "multi":
                    items = v if isinstance(v, list) else ([] if blank(v) else re.split(r"\s*[|,;]\s*", str(v)))
                    items = [str(x).strip() for x in items if not blank(x)]
                    wrong = [x for x in items if x not in allowed[k]]
                    if wrong:
                        bad.append((f.name, q, f"{k}: {wrong} not in the taxonomy"))
                        row_ok = False
                        continue
                    out[k] = " | ".join(x for x in allowed[k] if x in items) or None   # taxonomy order
                    continue
                v = None if blank(v) else str(v).strip()
                if fld["type"] == "enum" and v not in allowed[k]:
                    bad.append((f.name, q, f"{k}={v!r} is not in the taxonomy"))
                    row_ok = False
                    continue
                if fld["type"] == "sub":
                    parent = r.get(fld["of"])
                    subs = fld["pairs"].get(None if blank(parent) else str(parent).strip(), [])
                    if (subs and v not in subs) or (not subs and v is not None):
                        bad.append((f.name, q, f"{k}={v!r} is not a subcategory of {parent!r}"
                                               + (f" (one of: {', '.join(subs)})" if subs else " (it has none)")))
                        row_ok = False
                        continue
                out[k] = v
            if row_ok:                                   # a query is stored whole or not at all
                for k, v in out.items():
                    con.execute("INSERT OR REPLACE INTO labels VALUES (?, ?, ?)", [q, k, v])
                ok += 1
    left = con.execute(f"SELECT count(*) FROM queries q WHERE status = 'active' AND {unlabeled_where(t)}").fetchone()[0]
    print(f"{ok} queries labeled from {len(files)} files; {left} active queries still unlabeled")
    if bad:
        print(f"{len(bad)} problems (re-run `label export` to re-batch what is missing):")
        for name, q, why in bad[:20]:
            print(f"  {name}: {q} — {why}")


# ---------------------------------------------------------------------------
# Geography: the place a query names -> city / county / metro / population
# ---------------------------------------------------------------------------

GEO_REF = Path(__file__).resolve().parent / "geo" / "us_places.csv.gz"
STATE_NAMES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "district of columbia": "DC",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID", "illinois": "IL",
    "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
    "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD",
    "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA",
    "washington": "WA", "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
}
PLACE_ALIASES = {"new york city": "new york", "nyc": "new york", "la": "los angeles",
                 "washington dc": "washington", "dc": "washington", "philly": "philadelphia",
                 "vegas": "las vegas", "sf": "san francisco"}
# Legitimate extractions with no single Census place to match: labelled, not failures.
FOREIGN_PLACES = {
    "toronto", "calgary", "mississauga", "brampton", "edmonton", "winnipeg", "montreal",
    "vancouver bc", "ottawa", "burnaby", "richmond hill", "markham", "oakville", "etobicoke",
    "north york", "vaughan", "kitchener", "saskatoon", "regina", "halifax", "barrie", "guelph",
    "sydney", "melbourne australia", "brisbane", "perth", "adelaide", "auckland", "dublin",
    "london", "manchester uk", "singapore", "dubai", "abu dhabi", "canada", "uk", "australia",
    "united kingdom", "india", "philippines", "ireland", "new zealand", "south africa", "ontario canada",
}
US_REGIONS = {
    "long island", "bay area", "oahu", "lehigh valley", "inland empire", "central florida",
    "south florida", "north jersey", "south jersey", "cape cod", "the villages", "silicon valley",
    "twin cities", "dmv", "tri state area", "hudson valley", "central coast", "outer banks",
    "eastern shore", "upstate new york", "northern virginia", "south shore", "north shore",
    "west michigan", "central valley", "treasure valley", "southern california",
    "northern california", "south bay", "east bay", "new england", "pacific northwest", "midwest",
}


def norm_place(s: str) -> str:
    s = re.sub(r"[.,']", "", s.lower()).replace("-", " ")
    return re.sub(r"\s+", " ", re.sub(r"\bsaint\b", "st", s)).strip()


def cmd_geo(p: Project, args) -> None:
    """Deterministic matching. The labeling pass only copied the place out of the query;
    every id, population and metro here comes from the bundled reference table."""
    cities, counties = defaultdict(list), defaultdict(list)
    with gzip.open(GEO_REF, "rt", encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            r["pop"] = int(r["population"]) if r["population"] else -1
            (cities if r["kind"] == "city" else counties)[norm_place(r["name"])].append(r)
    for d in (cities, counties):
        for v in d.values():
            v.sort(key=lambda r: -r["pop"])

    con = p.connect()
    rows = con.execute("""
        SELECT q.query, pl.value, st.value
        FROM queries q
        LEFT JOIN labels pl ON pl.query = q.query AND pl.field = 'place'
        LEFT JOIN labels st ON st.query = q.query AND st.field = 'place_state'
        WHERE q.status = 'active'""").fetchall()
    n_labeled = con.execute("SELECT count(DISTINCT query) FROM labels WHERE field = 'place'").fetchone()[0]
    if not n_labeled:
        sys.exit("no queries have been labeled yet — the place is extracted by the labeling pass (label export/import)")

    out = []
    for query, raw, st in rows:
        st = (st or "").upper() or None
        if st not in STATE_NAMES.values():
            st = None
        hit, how, cls = None, None, "national"
        key = norm_place(raw) if raw else ""
        key = PLACE_ALIASES.get(key, key)
        # the place *is* a state: named alone, or with its own code and no city of that name in it
        if key in STATE_NAMES and (not st or (st == STATE_NAMES[key]
                                              and not any(o["state"] == st for o in cities.get(key, [])))):
            st, key = STATE_NAMES[key], ""
        if key.endswith(" county") and key[:-7] in counties:
            opts = counties[key[:-7]]
            in_state = [o for o in opts if o["state"] == st]
            if in_state:
                hit, how = in_state[0], "county"
            elif len(opts) == 1:
                hit, how = opts[0], "county"
            else:
                hit, how = opts[0], "largest_same_county"       # heuristic, flagged
        elif key in cities:
            opts = cities[key]
            in_state = [o for o in opts if o["state"] == st]
            if in_state:
                hit, how = in_state[0], "name_state"
            elif len(opts) == 1:
                hit, how = opts[0], "unique_name"
            else:
                hit, how = opts[0], "largest_same_name"         # heuristic, flagged
        if hit:
            cls = "us_matched"
            out.append([query, raw, hit["name"] if hit["kind"] == "city" else None, hit["state"],
                        hit["county"], hit["cbsa_title"] or None, hit["cbsa_type"] or None,
                        hit["pop"] if hit["pop"] >= 0 and hit["kind"] == "city" else None,
                        int(hit["metro_population"]) if hit["metro_population"] else None, how, cls])
            continue
        if key in FOREIGN_PLACES:
            cls = "foreign"
        elif key in US_REGIONS:
            cls = "us_region"
        elif key:
            cls = "unresolved"
        elif st:
            cls, how = "us_matched", "state"
        out.append([query, raw, None, st, None, None, None, None, None, how, cls])

    con.execute("DELETE FROM geo")
    con.executemany("INSERT INTO geo VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", out)
    print(f"{len(out)} active queries ({n_labeled} labeled)")
    for label, sql in (("location_class", "location_class"), ("geo_match", "coalesce(geo_match, '(none)')")):
        print(f"{label}: " + ", ".join(f"{k} {n}" for k, n in con.execute(
            f"SELECT {sql}, count(*) FROM geo GROUP BY 1 ORDER BY 2 DESC").fetchall()))
    unres = con.execute("""SELECT place_raw, count(*) FROM geo WHERE location_class = 'unresolved'
                           GROUP BY 1 ORDER BY 2 DESC LIMIT 10""").fetchall()
    if unres:
        print("unresolved places: " + ", ".join(f"{k} ({n})" for k, n in unres))


# ---------------------------------------------------------------------------
# User needs: cluster -> intrinsic nudge, motivation, friction, task
# ---------------------------------------------------------------------------

NEED_KINDS = ("nudge", "motivation", "friction", "task")
CANON_KEYS = {"nudge": "nudges", "motivation": "motivations", "friction": "frictions", "task": "tasks"}
# A cluster can carry several statements of one kind; they are stored in one column, most-served first.
NEED_SEP = " | "

USER_RESEARCH_SKILL = Path(__file__).resolve().parents[2] / "user-research" / "SKILL.md"
# How to phrase each statement here. The meanings themselves are not written in this file.
NEEDS_PHRASING = """\
Write each statement the way the searcher would say it:
- a motivation in the first person: "I want to get a gift for someone who just got engaged and need inspiration."
- a nudge as the realisation, habit or self-set rule that makes them search now, not the outside event
  before it: "I have just realised the engagement party is this weekend."
- a friction in the first person: "I don't know whether my claim is too small to be worth a lawyer."
- a task in the first person, as the action, with the subject left out: "I want ideas to choose from."
"""
# The task is this skill's own term; the other three are defined in the user-research skill.
TASK_DEFINITION = """\
### Task

The thing the person wants to do with this search: get a template, compare options, find someone to hire,
learn what something is, find out what it costs, work out a number. The motivation is the outcome they are
after in their life; the task is the action they are taking towards it right now. One motivation is reached
through several tasks. Word a task as the action with the subject left out ("I want to find out what it
costs", not "I want to find out what a plumber costs"), so the same task can be counted across every
category it appears in; the subject is already in the taxonomy. Read it from what the ranking pages are
and let the reader do, not from the wording alone.
"""


def needs_definitions() -> str:
    """The definitions of motivation, friction and intrinsic nudge, read from the
    user-research skill each time, so that skill is the only place they are written."""
    if not USER_RESEARCH_SKILL.exists():
        sys.exit(f"the user-research skill was not found at {USER_RESEARCH_SKILL} — "
                 "its definitions of motivation, friction and intrinsic nudge are required")
    text = USER_RESEARCH_SKILL.read_text()
    out = []
    for heading in ("Motivation", "Intrinsic nudge", "Friction"):
        m = re.search(rf"^### {heading}\n(.*?)(?=^#{{2,3}} )", text, re.S | re.M)
        if not m or not m.group(1).strip():
            sys.exit(f"could not find the '### {heading}' definition in {USER_RESEARCH_SKILL}")
        out.append(f"### {heading}\n\n{m.group(1).strip()}")
    return "\n\n".join(out) + "\n\n" + TASK_DEFINITION


# A query that was never clustered stands as a cluster of one.
CLUSTER_SQL = "coalesce(c.cluster, q.query)"


def cluster_rows(con, where: str = "true") -> list:
    return con.execute(f"""
        WITH t AS (
            SELECT {CLUSTER_SQL} AS cluster, q.query, q.volume
            FROM queries q LEFT JOIN clusters c USING (query) WHERE q.status = 'active')
        SELECT t.cluster, count(*) AS n, coalesce(sum(t.volume), 0) AS volume,
               (list(t.query ORDER BY t.volume DESC NULLS LAST, t.query))[1:8] AS examples,
               arg_max(t.query, coalesce(t.volume, 0)) AS head
        FROM t WHERE {where}
        GROUP BY 1 ORDER BY volume DESC, n DESC, 1""").fetchall()


def cluster_digest(con, r) -> dict:
    """A cluster with the SERP of its top query — what Google shows for the head of the cluster."""
    d = {"cluster": r[0], "queries": r[1], "volume": r[2], "examples": r[3]}
    serp = con.execute("""
        SELECT s.features,
               (SELECT list({'d': o.domain, 't': o.title, 's': o.snippet} ORDER BY o.position)
                FROM serp_organic o WHERE o.query = s.query AND o.position <= 6),
               x.paa, x.related, x.local_pack, x.ai_overview, x.ai_sources, s.has_ai_overview
        FROM serps s LEFT JOIN serp_extras x USING (query) WHERE s.query = ?""", [r[4]]).fetchone()
    if serp:
        d["serp_of"] = r[4]
        d.update(serp_block(*serp))
    return d


def load_canon(p: Project) -> dict:
    path = p.root / "needs" / "canon.json"
    if not path.exists():
        sys.exit(f"{path} not found — write the canonical lists first (see: qe.py needs sample)")
    canon = json.loads(path.read_text())
    out = {}
    for kind, key in CANON_KEYS.items():
        vals = [str(v).strip() for v in canon.get(key, []) if str(v).strip()]
        if len(set(vals)) != len(vals):
            sys.exit(f"needs/canon.json: duplicate statements in {key}")
        if any(NEED_SEP.strip() in v for v in vals):
            sys.exit(f"needs/canon.json: a statement in {key} contains '|', which separates statements")
        out[kind] = vals
    if not out["motivation"]:
        sys.exit("needs/canon.json needs at least one motivation")
    return out


def needs_prompt(p: Project, canon: dict) -> str:
    ctx = ""
    if p.taxonomy_path.exists():
        ctx = (json.loads(p.taxonomy_path.read_text()).get("context") or "").strip()
    lines = ["# Mapping clusters to user needs", ""]
    if ctx:
        lines += [ctx, ""]
    lines += ["Each input line is one cluster: a group of search queries that share ranking pages, with how many",
              "queries it holds, their combined monthly search volume, example queries and the SERP of its",
              "top query (`serp_of`): the top results with their snippets, the AI Overview, the",
              "People-also-ask questions, related searches and local pack. For each cluster say why people",
              "search it. Read the SERP first: the pages Google ranks and the questions people ask next show",
              "what the searcher is after and what is in their way, more reliably than the wording does.", "",
              "When `ai_overview` is present, always read it: it is Google's own answer, and what it explains,",
              "warns about and lists as steps or options is the most direct statement of what Google thinks",
              "this searcher needs to know. Its caveats and 'it depends' passages are where frictions show.", "",
              "Start with the titles of the ranking pages: together they say who Google thinks is searching",
              "and what that person wants to see. The motivation is what those pages promise to deliver; a",
              "friction shows up as what they reassure about or explain (cost, whether it is worth it, how to",
              "start) and in the People-also-ask questions; a nudge shows up as the situation the titles and",
              "questions assume the reader is already in; the task is what the ranking pages are and let the",
              "reader do or get (a template, a list of providers, an explanation, a calculator). Choose",
              "statements the results page would back up.", "",
              "## Definitions (motivation, intrinsic nudge and friction are from the user-research skill)", "",
              needs_definitions(), NEEDS_PHRASING,
              "These are read off the queries and the results, not heard from users.", "",
              "One search is rarely one need. Google ranks different kinds of pages and divides its AI Overview",
              "between different readers because several motivations, frictions, nudges and tasks sit behind the",
              "same query. So each kind is a list: give every statement the results page clearly serves, the one",
              "most of the page is given to first. Do not pad it: a statement belongs only if a ranking page, a",
              "section of the AI Overview or a People-also-ask question shows it. Use an empty list when the",
              "page shows none; many clusters show no friction or no nudge. Do not invent one.", "",
              "How many is your call, made from the query. A specific query (several words, a named situation,",
              "place or document) usually has one to four statements of a kind, and more than four there is a",
              "sign of padding. A short, broad query (one or two words, a bare topic) can have many more people",
              "behind it, and its results page will show that; give it as many as the page really serves.", "",
              "Choose every statement from the lists below, copied exactly. Clusters that share a need must get",
              "the same statement — that is what lets them be added up.", ""]
    for kind in NEED_KINDS:
        lines.append(f"## {CANON_KEYS[kind].capitalize()}")
        lines += [f"- {v}" for v in canon[kind]] or ["(none defined — use an empty list)"]
        lines.append("")
    lines += ["## Output", "", "One JSON object per cluster, one per line (JSONL), nothing else:", "",
              '`{"cluster": "<echoed exactly>", "nudge": [ … ], "motivation": [ … ], "friction": [ … ], "task": [ … ]}`', "",
              "If no listed motivation or task fits a cluster, use an empty list and it will be reported, so the lists can be extended."]
    return "\n".join(lines) + "\n"


def audit_brief(p: Project, canon: dict) -> str:
    ctx = ""
    if p.taxonomy_path.exists():
        ctx = (json.loads(p.taxonomy_path.read_text()).get("context") or "").strip()
    lines = ["# Checking the draft user-need lists against Google's AI Overviews", ""]
    if ctx:
        lines += [ctx, ""]
    lines += [
        "Each line of your batch file is one cluster (search queries that share ranking pages) with its monthly",
        "search volume, example queries and the full text of Google's AI Overview for its top query. An AI",
        "Overview is Google's own answer: what it explains, what it warns about, the steps and options it lists,",
        "and the different readers or situations it splits its answer between show how Google understands the",
        "query, what the searcher wants and what is in their way. Read every overview in full.", "",
        "## Definitions (motivation, intrinsic nudge and friction are from the user-research skill)", "",
        needs_definitions(), "## The draft lists", ""]
    for kind in NEED_KINDS:
        lines.append(f"### {CANON_KEYS[kind].capitalize()}")
        lines += [f"- {v}" for v in canon[kind]] or ["(none drafted yet)"]
        lines.append("")
    lines += [
        "## Output", "", "Write one JSON file, `needs/audit/done/<batch name>.json`, shaped:", "", "```",
        '{"supported": [{"kind": "motivation|friction|nudge|task", "statement": "<copied exactly from the lists>",',
        '                "clusters": ["<cluster>", …], "best_quote": "<verbatim, at most 220 characters>",',
        '                "quote_cluster": "<the cluster the quote is from>"}],',
        ' "missing":   [{"kind": "…", "proposed_statement": "<first person, the searcher\'s words>",',
        '                "clusters": ["…"], "best_quote": "<verbatim>", "quote_cluster": "…",',
        '                "why_not_covered": "<one sentence>"}],',
        ' "splits":    [{"cluster": "…", "what": "<the readers, situations or tasks the overview divides its answer between>"}],',
        ' "weak":      [{"kind": "…", "statement": "<a listed statement>", "note": "<one sentence>"}]}',
        "```", "",
        "- A quote is copied character for character from `ai_overview`. It is checked against the stored text,",
        "  and an entry whose quote is not found is thrown out.",
        "- `supported`: a listed statement an overview clearly shows. One entry per statement, with every",
        "  cluster in the batch that shows it.",
        "- `missing`: something an overview clearly shows that no listed statement of that kind covers. Merge",
        "  near-duplicates. Hold to the definitions: a motivation is a stable outcome, not a task; a nudge is a",
        "  realisation, habit or self-set rule, not an outside event; a friction is something in the way. Caveats,",
        "  warnings, 'it depends', deadlines and eligibility conditions are where frictions show. A task has no",
        "  subject in it.",
        "- `splits`: only overviews that plainly address two or more different readers, situations or tasks.",
        "- `weak`: a listed statement the overviews contradict or show to be worded wrongly. Lack of support is",
        "  not weakness.",
        "- Describe what the overview shows. Do not say what a site should build."]
    return "\n".join(lines) + "\n"


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def cmd_needs_audit(p: Project, con, args, canon: dict) -> None:
    """Batches of the biggest clusters with their full AI Overview, for checking the draft lists."""
    adir = p.root / "needs" / "audit"
    todo, done = adir / "todo", adir / "done"
    for d in (todo, done):
        d.mkdir(parents=True, exist_ok=True)
    for f in list(todo.glob("batch-*.jsonl")) + list(done.glob("*.json")):
        f.unlink()
    rows = []
    for r in cluster_rows(con)[: args.n]:
        text = con.execute("SELECT ai_overview FROM serp_extras WHERE query = ?", [r[4]]).fetchone()
        if text and text[0]:
            rows.append({"cluster": r[0], "queries": r[1], "volume": r[2], "examples": r[3],
                         "overview_of": r[4], "ai_overview": text[0]})
    if not rows:
        (p.root / "needs" / "evidence.json").write_text(json.dumps({"overviews": 0}) + "\n")
        print("none of the biggest clusters has AI Overview text; nothing to check (evidence.json says so)")
        return
    size = 25
    for i in range(0, len(rows), size):
        with open(todo / f"batch-{i // size + 1:04d}.jsonl", "w") as fh:
            fh.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in rows[i:i + size])
    (p.root / "needs" / "AUDIT.md").write_text(audit_brief(p, canon))
    print(f"{len(rows)} clusters with an AI Overview (of the {args.n} biggest) -> {-(-len(rows) // size)} batches in {todo}")
    print(f"instructions: {p.root / 'needs' / 'AUDIT.md'}\nwrite each result to {done}/<batch name>.json, then: qe.py needs evidence")


def cmd_needs_evidence(p: Project, con, canon: dict) -> None:
    """Merge the audit results, keeping only entries whose quote is really in the stored overview."""
    adir = p.root / "needs" / "audit"
    files = sorted((adir / "done").glob("*.json"))
    if not files:
        sys.exit(f"no results in {adir / 'done'} — run: qe.py needs audit")
    texts = {}
    for f in (adir / "todo").glob("batch-*.jsonl"):
        for line in f.read_text().splitlines():
            x = json.loads(line)
            texts[x["cluster"]] = squash(x["ai_overview"])
    supported, missing, splits, weak, thrown = {}, [], [], [], 0
    for f in files:
        data = json.loads(f.read_text())
        for e in data.get("supported", []) + data.get("missing", []):
            is_missing = "proposed_statement" in e
            quote_ok = squash(e.get("best_quote", "")) and squash(e["best_quote"]) in texts.get(e.get("quote_cluster"), "")
            kind = e.get("kind")
            if not quote_ok or kind not in NEED_KINDS or (not is_missing and e.get("statement") not in canon[kind]):
                thrown += 1
                continue
            clusters = [c for c in e.get("clusters", []) if c in texts]
            if is_missing:
                missing.append({**e, "clusters": clusters})
            else:
                s = supported.setdefault((kind, e["statement"]), {"kind": kind, "statement": e["statement"],
                                                                 "clusters": [], "quotes": []})
                s["clusters"] = sorted(set(s["clusters"]) | set(clusters))
                s["quotes"].append({"quote": e["best_quote"], "cluster": e["quote_cluster"]})
        splits += [x for x in data.get("splits", []) if x.get("cluster") in texts]
        weak += data.get("weak", [])
    unsupported = [{"kind": k, "statement": v} for k in NEED_KINDS for v in canon[k] if (k, v) not in supported]
    out = {"overviews": len(texts), "supported": list(supported.values()), "unsupported": unsupported,
           "missing": missing, "splits": splits, "weak": weak, "thrown_out": thrown}
    (p.root / "needs" / "evidence.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"{len(texts)} AI Overviews read; {len(supported)} listed statements supported, {len(unsupported)} not; "
          f"{len(missing)} proposed additions; {len(splits)} overviews split between readers; {len(weak)} flagged weak; "
          f"{thrown} entries thrown out (quote not found, or statement not in the lists)")
    for u in unsupported:
        print(f"  no overview shows this {u['kind']}: {u['statement']}")
    print(f"written: {p.root / 'needs' / 'evidence.json'} — revise needs/canon.json with the user from it")


def cmd_needs(p: Project, args) -> None:
    con = p.connect()
    ndir = p.root / "needs"

    if args.action == "sample":                      # the biggest clusters, for drafting canon.json
        rows = cluster_rows(con)
        print(f"# {len(rows)} clusters; the top {min(args.n, len(rows))} by volume:", file=sys.stderr)
        for r in rows[: args.n]:
            print(json.dumps(cluster_digest(con, r), ensure_ascii=False))
        return

    canon = load_canon(p)
    if args.action == "check":
        print("canon ok: " + ", ".join(f"{len(canon[k])} {CANON_KEYS[k]}" for k in NEED_KINDS))
        return
    if args.action == "audit":
        return cmd_needs_audit(p, con, args, canon)
    if args.action == "evidence":
        return cmd_needs_evidence(p, con, canon)

    if args.action == "export":
        require_serps(con, args, "the user-needs mapping")
        if not (ndir / "evidence.json").exists() and not args.without_audit:
            sys.exit("the lists have not been checked against the AI Overviews — run: qe.py needs audit, "
                     "then qe.py needs evidence (or pass --without-audit and tell the user it was skipped)")
        todo, done = ndir / "todo", ndir / "done"
        for d in (todo, done):
            d.mkdir(parents=True, exist_ok=True)
        for f in todo.glob("batch-*.jsonl"):
            f.unlink()
        # a cluster mapped before the project had tasks is exported again, so it gets one
        redo = " AND task IS NOT NULL" if canon["task"] else ""
        rows = cluster_rows(con, f"t.cluster NOT IN (SELECT cluster FROM needs WHERE true{redo})")
        for i in range(0, len(rows), args.size):
            with open(todo / f"batch-{i // args.size + 1:04d}.jsonl", "w") as fh:
                for r in rows[i:i + args.size]:
                    fh.write(json.dumps(cluster_digest(con, r), ensure_ascii=False) + "\n")
        (ndir / "PROMPT.md").write_text(needs_prompt(p, canon))
        print(f"{len(rows)} clusters -> {-(-len(rows) // args.size)} batches in {todo}")
        print(f"instructions: {ndir / 'PROMPT.md'}\nwrite each result to {done}/<same file name>")
        return

    # import
    files = [Path(f) for f in args.files] or sorted((ndir / "done").glob("*.jsonl"))
    clusters = {r[0] for r in cluster_rows(con)}
    ok, bad = 0, []
    for f in files:
        for line in f.read_text().splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                bad.append((f.name, line[:60], "not JSON"))
                continue
            cluster = r.get("cluster", r.get("topic"))        # "topic" is the key older batches used
            if cluster not in clusters:
                bad.append((f.name, str(cluster), "not a cluster of this project"))
                continue
            vals, row_ok = {}, True
            for kind in NEED_KINDS:
                v = r.get(kind)                              # a list, most-served first; one string is accepted
                got = []
                for x in (v if isinstance(v, list) else [v]):
                    x = "" if x is None else str(x).strip()
                    if x.lower() in ("", "null", "none") or x in got:
                        continue
                    if x not in canon[kind]:
                        bad.append((f.name, cluster, f"{kind} is not in needs/canon.json: {x[:60]!r}"))
                        row_ok = False
                    got.append(x)
                vals[kind] = NEED_SEP.join(got) or None
            if row_ok:
                con.execute("INSERT OR REPLACE INTO needs (cluster, nudge, motivation, friction, task) VALUES (?, ?, ?, ?, ?)",
                            [cluster, vals["nudge"], vals["motivation"], vals["friction"], vals["task"]])
                ok += 1
    con.execute("DELETE FROM needs WHERE cluster NOT IN (SELECT unnest(?))", [list(clusters)])
    left = len(clusters) - con.execute("SELECT count(*) FROM needs").fetchone()[0]
    no_mot = con.execute("SELECT count(*) FROM needs WHERE motivation IS NULL").fetchone()[0]
    print(f"{ok} clusters mapped from {len(files)} files; {left} clusters still unmapped; "
          f"{no_mot} mapped with no motivation (extend needs/canon.json if they share one)")
    if canon["task"]:
        no_task = con.execute("SELECT count(*) FROM needs WHERE task IS NULL").fetchone()[0]
        print(f"{no_task} mapped with no task (extend the tasks in needs/canon.json if they share one)")
    for kind in NEED_KINDS:
        print(f"\n{CANON_KEYS[kind]}, by monthly search volume (a cluster counts under each statement it carries):")
        for stmt, n_clusters, n_q, vol in con.execute(f"""
                WITH t AS (SELECT {CLUSTER_SQL} AS cluster, q.volume
                           FROM queries q LEFT JOIN clusters c USING (query) WHERE q.status = 'active')
                SELECT x.stmt, count(DISTINCT t.cluster), count(*), coalesce(sum(t.volume), 0)
                FROM t JOIN needs n USING (cluster), unnest(string_split(n.{kind}, '{NEED_SEP}')) AS x(stmt)
                WHERE n.{kind} IS NOT NULL
                GROUP BY 1 ORDER BY 4 DESC LIMIT 8""").fetchall():
            print(f"  {vol:>8,}  {stmt}  ({n_clusters} clusters, {n_q} queries)")
    if bad:
        print(f"\n{len(bad)} problems:")
        for name, t, why in bad[:20]:
            print(f"  {name}: {t} — {why}")


# ---------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default="query-explorer", help="project folder (default ./query-explorer)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init")
    sub.add_parser("status")

    s = sub.add_parser("discover", help="free Google Suggest expansion of seeds.txt")
    s.add_argument("--seeds"); s.add_argument("--mode", default="simple", choices=["simple", "recursive"])
    s.add_argument("--gl", default="us"); s.add_argument("--hl", default="en")
    s.add_argument("--limit", type=int, help="expand at most this many seeds this run")

    s = sub.add_parser("add", help="ingest queries from a file")
    s.add_argument("files", nargs="+"); s.add_argument("--source", required=True)
    s.add_argument("--seed", help="seed these queries came from, if the file does not say")

    sub.add_parser("review")
    s = sub.add_parser("cut", help="propose cuts (file of query,reason and/or --pattern)")
    s.add_argument("files", nargs="*"); s.add_argument("--pattern"); s.add_argument("--reason")
    s = sub.add_parser("cuts", help="summarize proposed cuts for QA, or apply them")
    s.add_argument("action", nargs="?", default="show", choices=["show", "apply"])
    s = sub.add_parser("keep", help="restore queries to active")
    s.add_argument("queries", nargs="*"); s.add_argument("--pattern")

    sub.add_parser("estimate")
    s = sub.add_parser("serps", help="fetch one SERP per active query")
    s.add_argument("--max", type=int, help="the approved number of SerpAPI searches")
    s.add_argument("--partial", action="store_true", help="with a --max below the total, fetch the top ones")
    s.add_argument("--import-dir", help="parse existing SerpAPI payloads (*.json.gz) and spend nothing")
    s.add_argument("--reparse", action="store_true", help="re-read every stored payload from disk; spends nothing")
    s.add_argument("--ai-overviews", action="store_true",
                   help="when an AI Overview comes back without its text, spend one more search to get it")
    s.add_argument("--refetch-ai-overviews", action="store_true",
                   help="re-fetch stored SERPs whose AI Overview text was never captured (two searches each)")
    s.add_argument("--gl", default="us"); s.add_argument("--hl", default="en")
    s.add_argument("--device", default="desktop", choices=["desktop", "mobile"])
    s.add_argument("--location", default="United States")

    s = sub.add_parser("cluster")
    s.add_argument("--common-urls", type=int, default=2, help="shared page-1 URLs needed to join (default 2)")

    s = sub.add_parser("competition", help="flag low-competition SERPs and clusters")
    s.add_argument("--max-age", type=float, default=MAX_AGE_YEARS)
    s.add_argument("--skip-freq", type=int, default=SKIP_FREQ)
    s.add_argument("--limit", type=int)
    s = sub.add_parser("vet"); s.add_argument("domains", nargs="+"); s.add_argument("--undo", action="store_true")

    s = sub.add_parser("taxonomy")
    s.add_argument("action", choices=["sample", "check"]); s.add_argument("--n", type=int, default=80)
    s = sub.add_parser("label")
    s.add_argument("action", choices=["plan", "export", "import"]); s.add_argument("files", nargs="*")
    s.add_argument("--size", type=int, default=50, help="queries per batch")
    s.add_argument("--without-serps", action="store_true", help="label queries that have no SERP from wording alone")
    s.add_argument("--session-max", type=int, default=2000,
                   help="largest job to label inside the agent session")

    sub.add_parser("geo")
    s = sub.add_parser("needs", help="cluster -> nudge / motivation / friction / task")
    s.add_argument("action", choices=["sample", "check", "audit", "evidence", "export", "import"]); s.add_argument("files", nargs="*")
    s.add_argument("--without-audit", action="store_true", help="export although the lists were never checked against the AI Overviews")
    s.add_argument("--without-serps", action="store_true", help="map clusters even though some queries have no SERP")
    s.add_argument("--n", type=int, default=150, help="sample, audit: how many of the biggest clusters to use")
    s.add_argument("--size", type=int, default=60, help="export: clusters per batch")

    args = ap.parse_args()
    handler = {"init": cmd_init, "status": cmd_status, "discover": cmd_discover, "add": cmd_add,
               "review": cmd_review, "cut": cmd_cut, "cuts": cmd_cuts, "keep": cmd_keep,
               "estimate": cmd_estimate, "serps": cmd_serps, "cluster": cmd_cluster,
               "competition": cmd_competition, "vet": cmd_vet, "taxonomy": cmd_taxonomy,
               "label": cmd_label, "geo": cmd_geo, "needs": cmd_needs}[args.cmd]
    handler(Project(args.dir), args)


if __name__ == "__main__":
    main()
