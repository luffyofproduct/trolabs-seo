# /// script
# requires-python = ">=3.10"
# dependencies = ["anthropic", "duckdb", "certifi"]
# ///
"""Label queries through the Claude Message Batches API — the runner for large jobs.

    uv run label_batch.py submit [--dir query-explorer] [--model claude-opus-5-5] [--limit N]
    uv run label_batch.py status <batch_id>
    uv run label_batch.py ingest <batch_id> [--dir query-explorer]

The in-session runner (qe.py label export/import) is the default. This one is for
jobs too big for a session: batches cost half the standard price, run
unattended and use no session context. Needs Anthropic API credentials
(`ant auth login`, or ANTHROPIC_API_KEY).

It labels the same unlabeled queries, with the same instructions (built from
taxonomy.json) and the same validation, as the in-session runner. Structured
outputs hold every enum field to the taxonomy's values.
"""

import argparse
import json
import sys
from pathlib import Path

import anthropic
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages.batch_create_params import Request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import qe  # noqa: E402

CHUNK = 50          # queries per request


def output_schema(t: dict) -> dict:
    props = {"query": {"type": "string"}}
    for f in qe.all_fields(t):
        if f["type"] == "enum":
            props[f["key"]] = {"type": "string", "enum": [v["value"] for v in f["values"]]}
        elif f["type"] == "multi":
            props[f["key"]] = {"type": "array", "items": {"type": "string", "enum": [v["value"] for v in f["values"]]}}
        elif f["type"] == "sub":      # which subcategory goes with which category is checked on ingest
            subs = sorted({x for xs in f["pairs"].values() for x in xs})
            props[f["key"]] = {"anyOf": [{"type": "string", "enum": subs}, {"type": "null"}]}
        else:
            props[f["key"]] = {"type": ["string", "null"]}
    row = {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
    return {"type": "object", "properties": {"results": {"type": "array", "items": row}},
            "required": ["results"], "additionalProperties": False}


def cmd_submit(p: qe.Project, args) -> None:
    t = p.taxonomy()
    con = p.connect()
    qe.require_serps(con, args, "labeling")
    rows = con.execute(qe.digest_sql(qe.unlabeled_where(t)) +
                       " ORDER BY coalesce(c.cluster, q.query), q.volume DESC NULLS LAST, q.query").fetchall()
    con.close()
    if args.limit:
        rows = rows[: args.limit]
    if not rows:
        sys.exit("nothing to label")
    # the instructions are identical in every request, so they are cached
    system = [{"type": "text", "cache_control": {"type": "ephemeral"},
               "text": qe.labeling_prompt(t) + "\nReturn JSON: a \"results\" array with exactly one object "
                                               "per input query, in the same order as the input."}]
    schema = output_schema(t)
    requests = []
    for i in range(0, len(rows), CHUNK):
        batch = [qe.digest_row(r) for r in rows[i:i + CHUNK]]
        requests.append(Request(
            custom_id=f"chunk-{i // CHUNK:05d}",
            params=MessageCreateParamsNonStreaming(
                model=args.model, max_tokens=16000, system=system,
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
                messages=[{"role": "user", "content": json.dumps({"queries": batch}, ensure_ascii=False)}])))
    batch = anthropic.Anthropic().messages.batches.create(requests=requests)
    print(f"submitted {len(requests)} requests covering {len(rows)} queries on {args.model}")
    print(f"batch id: {batch.id}\nstatus:   {batch.processing_status}")
    print(f"check with: label_batch.py status {batch.id}   then: label_batch.py ingest {batch.id}")


def cmd_status(args) -> None:
    b = anthropic.Anthropic().messages.batches.retrieve(args.batch_id)
    print(f"status: {b.processing_status}\ncounts: {b.request_counts}")


def cmd_ingest(p: qe.Project, args) -> None:
    client = anthropic.Anthropic()
    if client.messages.batches.retrieve(args.batch_id).processing_status != "ended":
        sys.exit("batch has not finished — check `status`")
    out_dir = p.labels / "done"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{args.batch_id}.jsonl"
    n, failed = 0, []
    with open(out, "w") as fh:
        for result in client.messages.batches.results(args.batch_id):   # arrives in any order
            if result.result.type != "succeeded":
                failed.append((result.custom_id, result.result.type))
                continue
            msg = result.result.message
            if msg.stop_reason != "end_turn":               # refusal, max_tokens: no usable JSON
                failed.append((result.custom_id, msg.stop_reason))
                continue
            text = next((b.text for b in msg.content if b.type == "text"), "")
            try:
                rows = json.loads(text)["results"]
            except (json.JSONDecodeError, KeyError):
                failed.append((result.custom_id, "bad_json"))
                continue
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
                n += 1
    print(f"{n} labeled rows -> {out}")
    if failed:
        print(f"{len(failed)} requests gave nothing usable: {failed[:10]}\n"
              "their queries stay unlabeled; `submit` again picks up only what is missing")
    # same validation and storage as the in-session runner
    args.action, args.files, args.size, args.session_max = "import", [str(out)], 100, 0
    qe.cmd_label(p, args)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default="query-explorer")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("submit")
    s.add_argument("--model", default="claude-opus-5-5")
    s.add_argument("--limit", type=int, help="label only the first N unlabeled queries (a trial run)")
    s.add_argument("--without-serps", action="store_true", help="label queries that have no SERP from wording alone")
    sub.add_parser("status").add_argument("batch_id")
    sub.add_parser("ingest").add_argument("batch_id")
    a = ap.parse_args()
    if a.cmd == "status":
        cmd_status(a)
    else:
        {"submit": cmd_submit, "ingest": cmd_ingest}[a.cmd](qe.Project(a.dir), a)
