# trolabs-seo

The umbrella over the standalone SEO apps: one MCP gateway and one Claude Code plugin in front of `serp-score`, `keyword-research` and `emd-finder`. The apps stay in their own repos, unmodified and domain-neutral; this repo only fronts and packages them.

## Layout

```
worker/    Cloudflare Worker: the MCP gateway (TypeScript)
  src/index.ts     auth (Bearer MCP_TOKEN) + MCP handler at /mcp
  src/tools.ts     the MCP tools; each one maps to an app route
  src/backend.ts   HTTP helpers for reaching the apps
  dev/serve.mjs    runs the Worker under Node for local testing
backend/   Fly.io packaging for the Python apps
  Dockerfile       one image, one virtualenv per app, apps unmodified
  Caddyfile        :8080, checks BACKEND_TOKEN, routes /<app>/* to each app
  start.sh         entrypoint: links app state to the /data volume, starts everything
  deploy.sh        stages each app's git HEAD into .build/, then `fly deploy`
plugin/    the Claude Code plugin: manifest, .mcp.json, skills/
.claude-plugin/marketplace.json   makes this repo installable as a plugin marketplace
```

## How a call flows

```
Claude Code → plugin .mcp.json → Worker /mcp → Caddy on Fly → app on its usual port
```

Long work (discovery, clustering, domain finding) is a job: a start tool returns a `job_id` and `get_job` polls the app's `/api/jobs/{id}/result`. `serp-score` tools are forwarded to its own `/mcp` endpoint.

## Running locally

Start the apps on their usual ports (8765, 7070, 6060), then:

```bash
cd worker && npm run dev:node     # http://localhost:8787/mcp
```

`wrangler dev` needs macOS 13.5+; on older macOS use `dev:node`, which bundles the same code and runs it under Node. `worker/.dev.vars` (gitignored) holds the local URLs and the dev `MCP_TOKEN`.

## Configuration

| Where | Name | Purpose |
|---|---|---|
| Worker var | `SERP_SCORE_URL`, `KEYWORD_RESEARCH_URL`, `EMD_FINDER_URL` | Base URL of each app. Set on the Worker, not in `wrangler.jsonc`; `keep_vars` preserves them across deploys |
| `backend/.env` (gitignored) | `FLY_APP` | Fly.io app name, read by `deploy.sh` |
| Worker secret | `MCP_TOKEN` | Token MCP clients must present |
| Worker secret + Fly secret | `BACKEND_TOKEN` | Shared secret between the Worker and Caddy |
| Fly secret | `SERPAPI_API_KEY`, `GOOGLE_NL_API_KEY`, `KEYWORDS_EVERYWHERE_API_KEY` | The apps' data API keys |
| Client env | `TROLABS_SEO_URL`, `TROLABS_SEO_TOKEN` | Read by `plugin/.mcp.json`; URL defaults to localhost:8787 |
| Client env | `SERPAPI_API_KEY`, `KEYWORDS_EVERYWHERE_API_KEY`, `MONID_API_KEY` | Read by `plugin/.mcp.json` for the `serpapi`, `keywords-everywhere` and `monid` servers, which the `user-research` skill calls directly. Monid's Reddit, TikTok and YouTube reads are free; the skill caps every run at $0 unless a spend is approved |

## Rules

- Adding a tool: add the route to the app in its own repo first, then one `registerTool` block in `worker/src/tools.ts`. State the credit cost in the tool description.
- Never pass an app's response through unfiltered if it can contain a secret (SerpAPI's account payload includes the API key; `get_credits` whitelists fields).
- Skills name tools and describe the workflow and the output. Keep them short; they are prompts.
- `user-research` is the one skill that does not go through the gateway: it calls the SerpApi, Keywords Everywhere and Monid servers directly, plus the `agent-browser` CLI.
- `local-homepage-brief` calls no MCP tools. It turns `user-research` output into brief files for the `content-pipeline` app and writes them to disk. It is edited here, as is `user-research`.
- `match-layout` and `new-website` call no MCP tools either. They drive CLIs (`agent-browser`, `gh`, `fly`) and edit a site's repo. The copies here are written for any machine: keep local paths, account names, tokens and client site names out of them.
- `query-explorer` ships its own toolchain in `plugin/skills/query-explorer/scripts/` (`qe.py` pipeline, `label_batch.py`, `server.py` + `index.html` explorer app, `geo/us_places.csv.gz`), run with `uv run` against a `query-explorer/` folder in the user's project. It calls the gateway over HTTP itself, so result rows never pass through the model: `qe.py discover` uses `discover_keywords`, and `qe.py cluster` sends the SERPs it holds to `cluster_serps`, so the clustering method stays in the keyword-research app. SERPs go straight to SerpApi with the client's key (full payloads stay on the user's disk); WHOIS and geo matching run locally. The scripts know no niche: project knowledge lives in the project's `taxonomy.json`. `geo/build_reference.py` rebuilds the places table from Census and gazetteer files. `geo/build_states.py` rebuilds `geo/us_states.json`, the map's state outlines, from us-atlas (ISC licence, Census boundaries, pre-projected Albers USA); `server.py` projects place coordinates with the same projection. Its user-needs step reads the definitions of motivation, friction and intrinsic nudge from `plugin/skills/user-research/SKILL.md` at run time (the `### Motivation`, `### Friction` and `### Intrinsic nudge` sections), so keep those three headings when editing that skill.
- `content-pipeline` is not wired in yet. It keeps runs and projects on disk, so hosting it needs its own design.
