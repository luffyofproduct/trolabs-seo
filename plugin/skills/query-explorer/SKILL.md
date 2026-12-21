---
name: query-explorer
description: Build an explorable dataset of search queries for any project. Discovers queries from seeds across every connected source, cleans them with the user, fetches each query's SERP, clusters queries that share ranking pages, flags low-competition SERPs, labels every query against a taxonomy the user approves, maps named places to cities and metros, maps each cluster to the user motivation, intrinsic nudge and friction behind it and to the task the searcher wants done, and stack ranks them by search volume, and opens a local explorer app over the result. Use when the user wants keyword or query research for a project, a query dataset to slice, to know which SERPs in a space are low competition, or asks to set up, run or open Query Explorer.
---

# Query Explorer

## Goal

One local dataset per project, and an app to slice it: every query worth knowing about, where it was found, which queries belong on the same page, which SERPs are winnable, and the labels this project cares about.

The pipeline is the same for every project. The only project-specific file is `taxonomy.json`, written with the user in phase 5. The skill carries no knowledge of any niche.

## Where a project lives

This skill holds no project data. Each project's `query-explorer/` folder is a private git repository of its own, named `query-explorer-<project>` (for example `query-explorer-acme-plumbing`), the same split as an app and its per-project repositories. `qe.py init` writes its `.gitignore`. Everything in the folder is tracked: seeds, `taxonomy.json`, review CSVs, label and needs batches, the raw SERP payloads (they cost credits and cannot be fetched again for free) and the database. If the database passes GitHub's 100 MB file limit, ignore it and say so. If the folder sits inside another repository, add `query-explorer/` to that repository's `.gitignore`. After `init`, check whether the folder is a repository; if not, offer to make it one and to create the private remote. Never put a project's name, queries, taxonomy or findings into this skill's files.

## The SERP is the evidence

The aim is to understand each query the way Google does, and the results page is where Google shows its reading: which kinds of sites rank, what their titles and snippets promise, whether there is a local pack, ads or an AI Overview, and what people ask next. Every judgment after phase 4 is made from that, not from the wording of the query alone.

- Proposing the taxonomy, labeling, and mapping user needs all start by reading the SERP of the query, or of the top query in its cluster. `qe.py` puts it in front of you: `taxonomy sample`, the label batches and the needs batches each carry the top results with snippets, the SERP features, the AI Overview text, the People-also-ask questions, the related searches and the local pack.
- When a query has an AI Overview, always read its text. It is Google's own answer: what it explains, in what order, what it warns about and which sites it cites are the most direct statement of what Google's systems think this searcher needs. The batches carry it as `ai_overview` with `ai_overview_sources`. Read it whole, never a cut-off version: the conditions, caveats and the way it divides its answer between different readers usually come late, and they show how Google understands the query. This applies to the taxonomy, the labels and the user needs alike.
- One query is rarely one intent. Google ranks different kinds of pages for the same query and divides its AI Overview between different readers because it believes several intents sit behind it. Read all the ranking pages and the whole overview to see every one of them, and record all that the page shows: never reduce a query or a cluster to a single motivation, friction, nudge or task, and use a multi-value label where a facet can hold several values.
- Start with the titles of the ranking pages. Together they show who Google thinks is searching and what that person wants to see, and that is what a label, a motivation or a friction has to match. One the results page would not back up is misleading, however reasonable it sounds.
- When the SERP and the wording disagree, the SERP wins. Say so in a label description when it matters to the user ("ranks staffing agencies, not law firms").
- `label export` and `needs export` stop if active queries have no SERP. Fetch them, or cut them. `--without-serps` exists for a user who has decided not to spend on the rest; say plainly that those queries were judged on wording.
- When subagents label, tell them the same thing in one line: read each query's results before choosing a value.
- Cleaning (phase 3) is the one judgment made before SERPs exist, because its job is to avoid paying for junk. If the SERPs later show a query means something else entirely, propose it as a further cut.

## Tools

Everything local runs through one script in this skill's folder. Run it from the project root:

```sh
uv run <skill-dir>/scripts/qe.py <command>          # project folder defaults to ./query-explorer
```

`qe.py --help` lists the commands. Data lands in `query-explorer/`: `seeds.txt`, `taxonomy.json`, `data/queries.duckdb`, raw SERP payloads in `data/serps/raw/`, and CSVs for the user in `review/`. Run `qe.py status` at any point to see where a project stands, and first when resuming one.

Discovery sources, all optional except that at least one must work:

| Source | How | Cost |
|---|---|---|
| Google Suggest | `qe.py discover` (calls the TroLabs gateway itself; needs `TROLABS_SEO_TOKEN`) | Free |
| Keywords Everywhere MCP | `get_related_keywords`, `get_pasf_keywords` for ideas; `get_keyword_data` for volume and CPC | Credits; check `get_credit_balance` and say the cost first |
| Ahrefs MCP | Matching terms / related terms for the seeds, with volume and difficulty | Ahrefs units |
| A file the user has | Ahrefs or other exports, a pasted list | Free |

Use every source that is connected. Say which ones are not, and carry on without them.

## Steps

### 1. Seeds

`qe.py init`, then put the seeds in `query-explorer/seeds.txt`, one per line. Take them from the user's message or a file they point to. Ask if there are none.

### 2. Discover

- `qe.py discover` for the free expansion. It is slow (about a minute per seed); for a long seed list use `--limit` and run it again later, it skips seeds already expanded.
- For each MCP source, call its tools, write what comes back to a file, and ingest it with the source named:
  `qe.py add found.jsonl --source keywords_everywhere` (or `ahrefs`).
  One JSON object per line: `{"query": …, "volume": …, "cpc": …, "difficulty": …, "seed": …}`. Only `query` is required. `.csv`, `.txt` and Ahrefs' own exports are read as they are.
- Every query keeps the source and seed it came from; a query found by several sources lists them all. Never ingest without `--source`.
- Volume for queries that have none: `get_keyword_data` in batches, then `qe.py add` the result. Tell the user the credit cost first.

### 3. Clean, with the user

Discovery always returns queries that do not belong. Cut them before anything is spent on them, and let the user check the cuts.

1. `qe.py review` writes the active list. Read all of it.
2. Propose cuts: `qe.py cut --pattern '<regex>' --reason '<why>'` for families, `qe.py cut file.csv` (columns `query,reason`) for individual ones. Keep reasons few and plain: they are how the user reviews. Cut what is off-topic, another market, a different product, navigational or junk. Do not cut on low or missing volume.
3. `qe.py cuts` prints each reason with counts and examples and writes `review/proposed-cuts.csv`. Show the user that summary and the file path. They keep a query by writing anything in its `keep` column, or by telling you.
4. Only after the user has answered: `qe.py cuts apply`. `qe.py keep` restores anything later.

### 4. SERPs, clusters, competition

1. `qe.py estimate` gives the number of SERPs to fetch and the SerpAPI balance. One search per query. Tell the user the number and get a yes. If it is more than they want to spend, offer `--partial` (highest volume first) or more cutting.
2. `qe.py serps --max <the approved number>`. It refuses to run without it. Full payloads are saved before parsing and never fetched twice. For every query it stores the organic results with titles and snippets, the SERP features, the AI Overview text, the People-also-ask questions, the related searches and the local pack; the labeling and user-needs passes read all of it. `--reparse` re-reads the stored payloads when a new signal is needed, at no cost.
   - **AI Overview text costs extra.** For most queries SerpApi returns the AI Overview as a token, not text, and the text takes a second search that must be made within a minute. `--ai-overviews` makes that second search as each SERP arrives; `qe.py estimate` shows the ceiling (up to double). Recommend it, state the ceiling, and get a yes for that number. `--refetch-ai-overviews` goes back for SERPs stored without the text, at two searches each. Use `--location`, `--gl`, `--hl` when the project is not US English. `--import-dir` parses payloads the user already has.
3. `qe.py cluster`. It sends each query's page-1 URLs to the keyword-research app through the gateway (`cluster_serps`, free) and stores the clusters; the clustering method lives in that app only. Queries sharing two page-1 URLs join a cluster, shown under its highest-volume query. If unrelated queries are chaining together through generalist pages, re-run with `--common-urls 3`.
4. `qe.py competition`. Always run it, on every project. It marks each SERP **low competition** when a domain registered less than three years ago ranks on page 1 (a new site got there, so the SERP can be won), and each cluster low competition when any of its SERPs is. Majors, institutions and domains that rank everywhere are skipped. The domains behind the flags are in `review/low-competition-domains.csv`; when the user confirms which are real sites, `qe.py vet <domain>…` marks them.

### 5. Taxonomy, with the user

The labels describe what is there. They do not recommend what to do: which pages to build and which markets to enter is the user's call, so no field says "page to build", "priority" or "opportunity".

**Structure.** Every project gets one tree and a few facets:

- **A category tree** (category → subcategory) for the subject of the query. Each query has exactly one home in it.
- **Facets** for independent attributes that cut across the tree, so the user can combine them as filters. A facet is single-value (`enum`), or multi-value (`multi`) when a results page holds several of the thing, such as the types of pages ranking.

Do not label what the data already answers. Who ranks comes from the stored results (the **Ranking sites** view). Which query leads a cluster is a rule (the **Role** column: the cluster's highest-volume query is `primary`, the rest `secondary`). Why people search is the user-needs step, mapped per cluster, so do not add a searcher-goal or intent facet that restates it.

**Rules for the tree.** Hold to these; they are what keep it usable:

- 3 to 12 top-level categories, and no more than two levels unless a subcategory is itself too crowded to scan.
- Mutually exclusive. If a query could sit in two categories, the categories overlap: redraw them, or make the overlapping idea a facet.
- Split a category when it holds distinct things, and a crowded one (roughly 10 to 50 clusters and up) is the usual sign. Accuracy outranks balance: a thin subcategory is fine when the distinction is real, and so is a large one that is a single thing. Never merge a real distinction away to even the tree out, and never invent one to fill it.
- Names of one to three everyday words, the ones searchers use, not internal jargon.
- No "Other" or "Miscellaneous". If queries do not fit, either a category is missing or those queries should be cut.
- Every category and subcategory carries a one-sentence rule: what belongs in it and what does not. That sentence is what makes two labelers agree.

**Process.**

1. Inventory. `qe.py taxonomy sample` prints queries from across the clusters with their results. Read it, and `review/active-queries.csv` for the full list. Ask the user what the project is.
2. Check for a standard first. If the field already has a vocabulary people use (Google Product Taxonomy or UNSPSC for products, Schema.org or IPTC Media Topics for content, a trade's own service list), start from it and trim.
3. Sort. Group the clusters by subject, the way a card sort would, and see which groups form. Name the groups after what the searchers call them.
4. Propose the tree and the facets to the user, with the rule for each category and how many clusters fall in it. The user edits.
5. Write `query-explorer/taxonomy.json` and run `qe.py taxonomy check`:

```json
{
  "title": "Query Explorer — <project>",
  "context": "<two sentences: what the project is and who it wants>",
  "fields": [
    {"key": "category", "label": "Category", "sub_label": "Subcategory",
     "values": [
       {"value": "Demand letters", "description": "Writing, sending or getting a demand letter. Not replies to one.",
        "subcategories": [
          {"value": "Templates", "description": "Samples and forms to copy."},
          {"value": "Cost", "description": "What a lawyer charges to send one."}]},
       {"value": "Freelance laws", "description": "A statute by name. No subcategories: too few queries to split."}]},
    {"key": "page_types", "label": "Types of pages ranking", "type": "multi",
     "description": "Every kind of page on page 1.",
     "values": [{"value": "local firm page", "description": "…"}, {"value": "template", "description": "…"}]}
  ],
  "views": [["category", "state"]]
}
```

A category with `subcategories` makes the field a tree; the subcategory is stored as `<key>_sub`. `"type": "multi"` takes a list per query. `"type": "text"` is free text. `views` adds cross-tab views to the app.

After labeling, look at the tree in the app's **Taxonomy** view. Report the counts as they are. Propose a change only where the labels show a category is wrong: queries that did not fit anywhere, or one category holding two different things.

The place a query names is extracted on every project without being in the taxonomy.

### 6. Label

`qe.py label plan` reports how many queries need labels and recommends a runner. Follow it unless the user says otherwise:

- **In session** (small and medium jobs): `qe.py label export`, then one subagent per batch file in `labels/todo/`, several at a time. Give each only this: read `labels/PROMPT.md`, label every line of its batch file, write the result to `labels/done/<same name>`. Then `qe.py label import`. It rejects values outside the taxonomy and says what is missing; export and run again until nothing is.
- **Batch API** (large jobs, when Anthropic API credentials are set up): `uv run <skill-dir>/scripts/label_batch.py submit`, then `status` and `ingest`. Half price, unattended, no session context. Try `--limit 200` first and have the user look at the result. Tell them the model it will run on (`--model` changes it) before submitting.

Then `qe.py geo` maps every named place to its city, county, metro area and populations from the bundled reference table. Matches are deterministic; `geo_match` says how each was made, and `largest_same_name` / `largest_same_county` are guesses between same-named places.

### 7. User needs

Map every cluster to why people search it, so the market can be stack ranked by search volume.

**One search is rarely one need.** Google ranks different kinds of pages for the same query and divides its AI Overview between different readers because several motivations, frictions, nudges and tasks sit behind it. Reading all the ranking pages and the whole overview is how you see them all. So a cluster is mapped to a list of each kind, the one most of the results page serves first, and never forced into one. There is no fixed limit on the list. The agent mapping a cluster judges it from the query: a specific query usually has one to four statements of a kind, and more than that is a sign of padding; a short, broad query has more kinds of people behind it and can carry many more. The stack ranks count a cluster under every statement it carries, so their shares add up to more than 100%; say so when reporting them.

Motivation, intrinsic nudge and friction mean what they mean in the `user-research` skill: `qe.py` reads the definitions out of that skill's `SKILL.md` each time it writes `needs/PROMPT.md`, so they are defined in one place. Read them there before drafting the lists, and do not use looser meanings.

A fourth list, **tasks**, is this skill's own. A task is the thing the person wants to do with this search: get a template, compare options, find someone to hire, find out what it costs. The motivation is the outcome they are after in their life; the task is the action they are taking towards it now. One motivation is reached through several tasks. Word each task as the action with the subject left out ("I want to find out what it costs"), because the subject is already in the taxonomy: a task tied to a subject only repeats a category, while one without it can be counted across all of them. "I want to know…" and "I want a template for…" are tasks, never motivations; when such a statement is really about something in the way, it is a friction.

1. `qe.py needs sample` prints the biggest clusters with their queries, volume and top results. Read them and write `query-explorer/needs/canon.json`: the short lists of statements every cluster will be mapped to.

```json
{"nudges": ["I have just realised the engagement party is this weekend"],
 "motivations": ["I want to give a gift that shows I care about the couple."],
 "frictions": ["I don't know what they already have."],
 "tasks": ["I want ideas to choose from."]}
```

   Write each in the searcher's own words: a motivation as the outcome they want, a nudge as the realisation, habit or self-set rule that makes them search now (not the outside event before it), a friction as what is in their way, a task as the action they want to take, with no subject. Keep the lists short (most markets need under 15 motivations, about 10 tasks and fewer nudges); clusters that share a need must share a statement, or they cannot be added up. Leave `frictions` empty if the queries show none. `tasks` may be left out, and then no cluster gets one. Then `qe.py needs check`.
2. Check the draft against the AI Overviews, every time, before the user sees it. The sample is long and the overviews are the richest part of it: each is Google's own account of what the query means, who asks it and what they need to be told, and its caveats, conditions and the way it divides its answer between different readers are where frictions, nudges and distinct tasks show. `qe.py needs audit` writes the biggest clusters with their full overview text to `needs/audit/todo/` and the instructions to `needs/AUDIT.md`; run one subagent per batch (read `AUDIT.md`, read every overview in full, write `needs/audit/done/<batch name>.json`); then `qe.py needs evidence`. It throws out any entry whose quote is not word for word in the stored overview, and writes `needs/evidence.json`: which statements the overviews support (with quotes), which none supports, what they show that the lists miss, and which overviews split between readers. Revise `canon.json` from it; for each statement you add or reword, put a `supported` entry with its clusters and a quote in `needs/audit/done/revision.json` and run `needs evidence` again, so the evidence file matches the lists. A statement no overview supports stays only if something else on the results page shows it; say which.
3. Show the user the lists, each statement with the evidence it rests on (an AI Overview quote where there is one, otherwise the People-also-ask question or ranking title), and let them edit. Then `qe.py needs check`.
4. `qe.py needs export` (it refuses until the audit has run), then one subagent per file in `needs/todo/` (read `needs/PROMPT.md`, map every line to a list of statements per kind, write `needs/done/<same name>`), then `qe.py needs import`. It rejects statements that are not in `canon.json`, reports clusters left with no motivation or no task, and prints the four stack ranks. If many clusters have no fitting motivation or task, extend `canon.json` with the user and export again.

These are read off queries and SERPs, not heard from users. Say so when reporting them, and offer `user-research` to validate the top ones.

### 8. Explore

```sh
uv run <skill-dir>/scripts/server.py        # http://127.0.0.1:8095
```

Run it in the background and give the user the URL. **Queries**, **Clusters** and **Explore** are tabs; every other view is in one **Group by** menu, sorted into labels, results pages, user needs, places and other. It has a view per label (a tree also gets a category › subcategory view, a multi-value label a view that counts a query under each value it carries), plus clusters, metros and sources; a **Taxonomy** view that draws the tree (category, subcategory, then the clusters inside, each with its rule, a bar for search volume and its low-competition share; empty categories stay visible); a **Ranking sites** view of who holds page 1 across whatever is filtered, with each site's average position and age; a **Role** column and a **Primary queries only** quick filter; **Motivations**, **Nudges**, **Frictions** and **Tasks** views that stack rank each by monthly search volume, with its share of the market, a **Motivation × Task** view that splits each motivation into the tasks people reach it through, and a **Clusters with needs** view with all four side by side; each is also a filter; rule-based filters, each shown as one chip that opens to be changed; live distributions; CSV export. The table scrolls through every row of a view whatever the project's size (DuckDB sorts, filters and pages; the browser holds a few blocks of rows), with a search box, a filter on each column, and a **Columns** button to show, hide and pin any field of the dataset; the column layout is remembered per view. An **Explore** view builds charts by drag and drop over whatever is filtered (Graphic Walker, with DuckDB computing each chart); charts are remembered per project, and a chart of more than 5,000 points shows a sample or the largest groups and says so. The table and Explore load from public CDNs, so they need an internet connection; the data itself stays on the user's machine. Filters set in the **Queries** table narrow everything else the app shows, like a rule; filters set in a grouped view narrow that view's rows only. **Low competition** and **Low-competition clusters** are quick filters at the top of the **+ Filter** menu. Resting the pointer on a column heading shows what the column means; for a label that is its `description` in `taxonomy.json` and, when it has six values or fewer, each value's `description`, so write those for someone reading the table, not only for the labelers. Views whose rows are places (states, metros, cities) open with a map: states shaded by the chosen measure, metros and cities as circles sized by it; clicking a place filters to it. Ranked views open with a one-sentence headline and bars in the volume column. The reload button beside the title picks up anything the pipeline wrote since it started, so the app can stay open from phase 2 on.

## Output

Tell the user, briefly: how many queries were found per source, how many were cut and why, how many SERPs were fetched and what it cost, how many clusters, how many SERPs and clusters are low competition, what the labels show, the top motivations, nudges, frictions and tasks by search volume, and the app URL. Name the three to five clusters that look most worth acting on and say why.

## Don't

- Don't spend credits (SerpAPI, Keywords Everywhere, Ahrefs, the Batch API) without stating the amount and getting a yes for that amount.
- Don't apply cuts the user has not seen.
- Don't fetch SERPs for an uncleaned list.
- Don't invent volumes, labels or places. A query with no volume has none; say which source would supply it.
- Don't put project knowledge anywhere but `taxonomy.json`.
- Don't draft or revise the user-needs lists without the AI Overview audit. If no cluster has overview text, say so.
- Don't force a cluster into one motivation, friction, nudge or task when its results page serves several, and don't pad the list with ones it doesn't show.
- Don't give a cluster a friction or a nudge the queries and results don't show. Null is the common answer for friction.
- Don't call a SERP or cluster low competition on any basis but the `competition` step's flag, and say what the flag means when you report it.
