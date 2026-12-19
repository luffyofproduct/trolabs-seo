# TroLabs SEO

A Claude Code plugin that runs my SEO workflows from the terminal: scoring a draft against the live SERP, mapping keywords to pages, briefing a page, finding keyword domains, and researching what real users of a topic want.

The skills encode how I do this work by hand. The numbers behind them come from my own SEO apps, which this repo fronts with one MCP gateway.

![The eight TroLabs SEO skills: keyword-map leads to serp-brief, then writing the draft and score-draft in a revise loop; find-domains, new-website and match-layout start and build a site; user-research feeds local-homepage-brief. Gateway skills call one MCP gateway in front of three apps; standalone skills use your own API keys.](docs/skills-map.png)

## Skills

| Skill | What you get |
|---|---|
| `serp-brief` | A content brief for one keyword, built from the live Google SERP: search intent, an outline from the topics ranking pages share, must-cover entities, the gaps competitors leave, and word count, similarity and entity-richness targets. |
| `score-draft` | A draft or live URL scored against those targets, with the missing entities and a short list of edits, most impactful first. |
| `keyword-map` | Seed topics turned into a page plan. It discovers real queries, clusters them by shared ranking URLs, and maps each cluster to one page with a primary keyword. |
| `query-explorer` | A query dataset for a whole project, with a local app to slice it. It discovers queries from seeds across every connected source, cleans them with you, fetches and clusters their SERPs, flags the low-competition ones (a domain under three years old on page 1), labels every query against a taxonomy you approve, and maps named places to metros. |
| `find-domains` | Available exact-match and partial-match domains for a set of keywords, ranked by monthly search volume. |
| `user-research` | What users of a topic want, what stops them and what sets them off, read from search results, forums, Reddit, YouTube and short video. Stack ranked per user segment and mapped to the questions content must answer, each row traced to a quoted source. |
| `local-homepage-brief` | A `user-research` result turned into a semantic content brief for a local service business homepage, section by section. |
| `new-website` | Sets up a new site end to end: an EmDash CMS project, a private GitHub repo, a hosted copy on Fly.io that collaborators edit in one admin, per-person deploy access, and cookieless PostHog analytics. |
| `match-layout` | Give it two URLs, your page and a reference page. It compares them in a real browser at desktop and mobile sizes, builds the missing sections as reusable EmDash blocks, and rebuilds your page with placeholder copy. It copies layout only, never the reference's text or images. |

## What works out of the box

- **`user-research` and `local-homepage-brief`** run with your own keys. `user-research` calls the SerpApi, Keywords Everywhere and Monid MCP servers directly and uses the [`agent-browser`](https://github.com/vercel-labs/agent-browser) CLI.
- **`new-website`** uses your own GitHub, Fly.io and PostHog accounts through their CLIs. Hosting on Fly.io costs money; the skill states the cost.
- **`match-layout`** needs no keys, only the `agent-browser` CLI. It is written for sites built on the EmDash CMS and deployed to Fly.io.
- **`serp-brief`, `score-draft`, `keyword-map` and `find-domains`** call the TroLabs SEO gateway. The gateway code is in this repo, but the three apps behind it (`serp-score`, `keyword-research`, `emd-finder`) are not all public, and my hosted copy is single-user. Without a gateway of your own these four skills are a reference for the method, not something you can run.

## How it fits together

```
Claude Code → plugin (.mcp.json) → Cloudflare Worker /mcp → Caddy on Fly.io → the Python apps
```

| Folder | What it is |
|---|---|
| `plugin/` | The Claude Code plugin: manifest, MCP server config and the eight skills. |
| `worker/` | The MCP gateway, a Cloudflare Worker in TypeScript. It checks a bearer token, then maps each MCP tool to a route on one of the apps. |
| `backend/` | Fly.io packaging: one image that runs the three Python apps behind Caddy, which checks a second token before proxying. The machine sleeps when idle. |

Long work, such as keyword discovery, clustering and domain finding, runs as a job: a start tool returns a `job_id` and `get_job` polls for the result. Each tool's description states what it costs in API credits, and the skills tell Claude to prune and confirm before spending.

### Gateway tools

`get_serp_signals`, `score_content`, `estimate_keyword_discovery`, `discover_keywords`, `cluster_keywords`, `find_domains`, `list_domain_searches`, `get_job`, `cancel_job`, `get_credits`, `check_status`.

## Install

In Claude Code, one command at a time:

```
/plugin marketplace add luffyofproduct/trolabs-seo
/plugin install trolabs-seo@trolabs-seo
```

Then set the keys the plugin reads, in `~/.zshrc` or similar, and start Claude Code from a new terminal:

```sh
export SERPAPI_API_KEY="..."              # user-research
export KEYWORDS_EVERYWHERE_API_KEY="..."  # user-research
export MONID_API_KEY="..."                # user-research; Reddit, TikTok and YouTube reads are free
export TROLABS_SEO_URL="..."              # your gateway, for the four gateway skills
export TROLABS_SEO_TOKEN="..."
```

## Running the gateway

Start the apps on their usual ports (8765, 7070, 6060), then:

```sh
cd worker
npm install
npm run dev:node     # http://localhost:8787/mcp
```

`npm run dev` uses `wrangler dev` instead, which needs macOS 13.5 or later. Configuration names and where each one is set are listed in [CLAUDE.md](CLAUDE.md).
