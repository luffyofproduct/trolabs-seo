---
name: new-website
description: Set up a new website as its own folder in your sites folder using a standard stack — EmDash CMS (Node platform, marketing template), a private GitHub repo, a shared hosted copy on Fly.io so collaborators edit in one admin portal, and The Website Specification for audits. Use when the user asks to create, start, scaffold, or set up a new website/site, or invokes /new-website, optionally with a site name or domain.
---

# New website setup

Standard setup for a new website. Each site is its own folder directly under
the **sites folder** (the folder Claude was started in, unless the user names
another), with its own private GitHub repo and its own hosted copy. Run the steps in order and verify each one before moving
on. Report what was done and what is left for the user at the end.

The goal of the setup is collaboration on two levels:

- **Code** (templates, design, config) is shared through GitHub.
- **Content** (everything edited in the EmDash admin) is shared through one
  hosted copy of the site that everyone logs into. Localhost copies each have
  their own separate database, so they are for code work only.

## Stack choices (why the stack looks like this)

- Sites use the **Node platform**, not Cloudflare. The Cloudflare Workers
  runtime (workerd / miniflare / `wrangler dev`) refuses to start on older
  operating systems (below macOS 13.5, for example), and the Node platform
  runs anywhere. **Never scaffold with `--platform cloudflare`** or add
  tooling that needs workerd locally unless the user asks for it.
- No Docker or dev containers on the user's machine: images are built on
  Fly's remote builder (`--remote-only`), never locally.

## Steps

### 1. Pick the slug

- Use the site name or domain from the request. Slug = lowercase, dots and
  spaces to dashes (`example-plumbing.com` → `example-plumbing-com`).
- If no name was given, ask for it. That is the only thing to ask up front.
- Target is `<sites folder>/<slug>`. If it already exists, stop and ask; never
  scaffold over an existing folder.

### 2. Scaffold EmDash

Requires Node 22.23.4+ (`node --version`).

```sh
cd <sites folder>
npm create emdash@latest <slug> -- --template marketing --platform node --pm npm --install --yes
```

- Default template is `marketing`. Others are `blog`, `starter`, `portfolio`;
  use one only if the user asks.
- npm may warn about deprecated packages and unapproved install scripts; those
  warnings are expected and not a failure.
- EmDash is per-site. There is nothing global to install.

### 3. Verify it runs locally

```sh
cd <sites folder>/<slug>
npm run dev          # starts in the background and returns
```

- Check `http://localhost:4321/` returns 200 and
  `http://localhost:4321/_emdash/admin/` redirects to the setup wizard.
- If it fails, read `.astro/dev.log` — the terminal message alone hides the cause.
- Stop it with `npx astro dev stop`. If port 4321 is taken by another site's
  dev server, say which one rather than killing it.

### 4. Prepare the site for hosting

Do this before the first commit so the repo starts in a deployable state.

1. **Paths from the environment.** In `astro.config.mjs`, change the EmDash
   integration so the hosted copy can put its data on a volume while local dev
   keeps the defaults:

   ```js
   database: sqlite({ url: `file:${process.env.DATABASE_PATH ?? "./data.db"}` }),
   storage: local({
     directory: process.env.UPLOADS_DIR ?? "./uploads",
     baseUrl: "/_emdash/api/media/file",
   }),
   ```

   These values are **baked in at build time**, not read at runtime, which is
   why the Dockerfile sets them in the build stage.

2. **Copy the templates** from this skill's `templates/` folder into the site:
   `Dockerfile`, `fly.toml`, and `dockerignore` (save it as `.dockerignore`).
   In `fly.toml` replace `<app>` with the Fly app name (step 6).

3. **Wire in PostHog analytics** so the first deploy already has it (what it
   does and how it is verified is in step 12). Copy `templates/PostHog.astro`
   to `src/components/PostHog.astro`, then in `src/layouts/Base.astro` add
   `import PostHog from "../components/PostHog.astro";` to the frontmatter
   and this inside `<head>`, after the `<Font>` tags:

   ```astro
   {/* Editors' own visits stay out of the analytics */}
   {!isLoggedIn && <PostHog />}
   ```

   `isLoggedIn` already exists in the marketing template's `Base.astro`. The
   token comes from the `[env]` block in the `fly.toml` template; leave it out
   of `.env` so local dev sends nothing.

4. **Test the production server locally** — `npm run dev` passing does not
   prove the production build starts:

   ```sh
   T=$(mktemp -d)
   DATABASE_PATH="$T/emdash.db" UPLOADS_DIR="$T/uploads" npm run build
   EMDASH_ENCRYPTION_KEY="$(npx emdash secrets generate 2>/dev/null | head -1)" \
     HOST=127.0.0.1 PORT=4399 node ./dist/server/entry.mjs
   ```

   Expect `/` to return 200, `/_emdash/admin/` to reach the setup wizard, and
   `$T/emdash.db` to exist. Then stop it and run a plain `npm run build` so the
   local `dist/` points back at the default paths.

   Known failure: `SyntaxError: The requested module 'modern-tar' does not
   provide an export named ...`. EmDash's bundled server resolves `modern-tar`
   from the top of `node_modules`, and another package can hoist a newer,
   incompatible version there. Check `npm ls modern-tar`, then pin the version
   EmDash depends on as a direct dependency
   (`npm install --save-exact modern-tar@<version emdash uses>`; it was 0.7.7
   for EmDash 1.5.0). Apply the same fix to any other dependency that fails
   the same way.

### 5. Git and GitHub

```sh
git init -b main && git add -A && git commit -m "Initial commit: EmDash marketing site (Node platform)"
gh repo create <owner>/<slug> --private --source=. --remote=origin --push
```

- `<owner>` is the user's GitHub account (`gh api user --jq .login`) unless
  they name an organization.

- Before committing, confirm `.env`, `data.db*` and `uploads/` are not staged
  (the scaffold's `.gitignore` covers them; `.env` holds
  `EMDASH_ENCRYPTION_KEY`).
- Always private. If a repo of that name already exists, stop and ask; never
  force-push over existing history.
- Add collaborators only when the user gives a GitHub handle:
  `gh api -X PUT repos/<owner>/<slug>/collaborators/<handle>`.

### 6. Shared hosted copy on Fly.io

This is the portal collaborators edit content in. The `fly` CLI is logged in
to the user's personal org. Each site adds to the Fly bill: about $0.30 a month
fixed for the volume and stopped machine, plus usage while awake (about $3.69 a
month if it never slept). Prices change, so check Fly's current pricing.
Confirm the cost with the user the first time, and state it in the hand-off.

```sh
A=<app>                       # slug without the TLD suffix if free, e.g. example-plumbing
fly apps create $A --org personal
fly volumes create data --app $A --region iad --size 1 --yes
fly secrets set --app $A --stage "EMDASH_ENCRYPTION_KEY=$(npx emdash secrets generate 2>/dev/null | head -1)"
fly ips allocate-v6 -a $A && fly ips allocate-v4 --shared -a $A
fly deploy --ha=false --remote-only
```

- Never print the encryption key, and generate a fresh one per site; do not
  reuse the local `.env` key.
- Allocate the IPs explicitly: the installed `fly` version fails to do it
  during the first deploy. Use the shared IPv4 (free), never a dedicated one.
- `--ha=false` keeps it to one machine; the volume can only attach to one.
- The template's health check uses `/` because the marketing template has no
  `/health` route.
- The machine stops when idle and wakes on the next request.

Verify:

- `https://<app>.fly.dev/` returns 200 and `/_emdash/admin/` reaches the setup
  wizard.
- `fly ssh console -a $A -C "ls -la /app/data"` shows `emdash.db` on the volume.
- `fly logs -a $A --no-tail` has no errors after the deploy time.

A fresh hosted copy starts from the template's seed content, same as local.
If the user already built content locally that must move up, use
`npx emdash site export` / `site import` (see the site's
`.agents/skills/emdash-cli`), and show them the import plan before confirming.

### 7. README for collaborators

Put a short section at the top of the site's `README.md` covering:

- Local setup: `npm install`, `npx emdash secrets generate`, create `.env` with
  `EMDASH_ENCRYPTION_KEY=<key>`, `npm run dev`, and the local URLs.
- That git shares code but not content (`data.db`, `uploads/`, `.env` are not
  in git).
- The hosted site and admin URLs, that it sleeps when idle, and the deploy
  command (`fly deploy --ha=false --remote-only`).
- Any dependency pins from step 4 and why they exist.
- Analytics: the hosted copy reports to PostHog in cookieless mode (no
  consent banner, no session replay), local dev sends nothing, and visits by
  logged-in editors are not tracked.

Commit and push it.

### 8. The Website Specification and Astro docs

Used to audit the site against web standards (SEO, accessibility, security,
agent readiness) before launch. It is installed at user level, so this step is
only a check:

- Skill present: `~/.claude/skills/specification-website/SKILL.md`
- MCP server connected: `claude mcp list | grep specification-website`

If either is missing, reinstall:

```sh
mkdir -p ~/.claude/skills/specification-website
curl -sL https://specification.website/.well-known/agent-skills/specification-website/SKILL.md \
  -o ~/.claude/skills/specification-website/SKILL.md
claude mcp add --transport http --scope user specification-website https://mcp.specification.website/mcp
```

Read the downloaded SKILL.md before trusting it. Don't run an audit as part of
setup — a fresh template isn't the real site yet. Tell the user the audit is
available once the site has real content.

**Astro docs.** EmDash sites are Astro projects, so Astro's documentation
search server is also installed at user level. It only searches the official
docs (tool `search_astro_docs`); use it when changing templates, routing,
images or build config instead of relying on memory of older Astro versions.
It needs no account. Check: `claude mcp list | grep astro-docs`. If missing:

```sh
claude mcp add --transport http --scope user astro-docs https://mcp.docs.astro.build/mcp
```

A server added during a session only shows up in `/mcp` after the session is
restarted (`claude --continue` keeps the conversation).

### 9. Owner account and Claude's access to the hosted admin

Two short interactive moments with the user; everything else is automatic.
Do them back to back so the site is never left unclaimed.

1. **Owner claims the site.** Run `open https://<app>.fly.dev/_emdash/admin/`
   and tell the user to complete the setup wizard now (site title, email,
   passkey). Until they do, the wizard is open to anyone with the URL and
   whoever finishes it first becomes the only admin, so do not end the setup
   or share the URL before this is done. Wait for the user to say it is done,
   then confirm the admin URL now redirects to `/login` instead of `/setup`.
   The passkey is tied to the hosted address; a localhost account does not
   carry over.

   If someone else claimed it first: with the user's go-ahead, move
   `/app/data/emdash.db*` and `/app/data/uploads` into a backup folder on the
   volume (`fly machine exec <machine id> -a <app> "sh -c '...'"`), restart the
   machine, and start this step again.

2. **Log Claude in.** From the site folder, start the login in the background:

   ```sh
   npx emdash login --url https://<app>.fly.dev
   ```

   It prints a device page URL and a short code, then waits. Read both from
   the command's output, open the URL for the user (`open <url>`), and give
   them the code to enter. They approve with their passkey; the command then
   exits on its own.

   Verify with `npx emdash whoami --url https://<app>.fly.dev` (expect the
   owner's email and role `admin`). The login is saved on this machine in
   `~/.config/emdash/auth.json`, keyed by site URL, as a one-hour access token
   plus a refresh token, so later Claude sessions can
   manage the hosted site with `npx emdash <command> --url https://<app>.fly.dev`
   without logging in again (see the site's `.agents/skills/emdash-cli`). If a
   later session gets "Not logged in", repeat this sub-step.

   Never print or commit the saved token. Managing users and invites stays
   with the owner in the admin screen.

### 10. Fly access for collaborators

Every collaborator on a site also gets the ability to deploy it. Fly's
personal org cannot take members, so access is given per app with a deploy
token, which is limited to that one app and needs no Fly account on the
collaborator's side.

Ask who the collaborators are if the user has not said (a first name is
enough; "none yet" is a valid answer, then skip this step and say so in the
hand-off). For each one:

```sh
D=~/.config/fly-deploy-tokens; mkdir -p $D; chmod 700 $D
F=$D/<app>-<name>.token
( umask 177; fly tokens create deploy -a <app> -n "<name>" -x 8760h 2>/dev/null | grep -m1 '^FlyV1' > $F )
```

- One token per person per site, named after the person, valid one year. That
  keeps each person's access separately revocable.
- Never print the token or put it in the repo. It stays in that file
  (mode 600); the user sends its contents to the collaborator over a private
  channel.
- Verify it works and is scoped: `FLY_API_TOKEN="$(cat $F)" fly status -a <app>`
  shows the app, and the same command against another of the user's apps
  fails with "Could not find App".
- If a token with that name already exists (`fly tokens list -a <app>`), do
  not create a second one; reuse the saved file, or revoke and recreate if
  the file is gone.

The collaborator installs `flyctl`, then deploys from the site folder with:

```sh
FLY_API_TOKEN="<token>" fly deploy --ha=false --remote-only
```

Add that command to the site's README (without the token). To remove someone:
`fly tokens list -a <app>`, then `fly tokens revoke <id>`, and delete the file.

If the user later creates a shared Fly organization for websites, this step
changes to creating apps in that org (`--org <slug>` in step 6) and inviting
people to it once; ask before switching.

### 11. SerpLens MCP server for this site (optional)

Only for users who have SerpLens; ask once, and skip this step and its
hand-off line if they don't.

SerpLens (live SERPs, page audits, Search Console, AI search answers) is
connected once per website, because each site uses its own SerpLens API key.
The server is registered at user level under a per-site name,
`serplens-<app>`, the same way as `emdash-<app>`, so it loads no matter which
folder Claude is started from. Needs Node 24.18+.

If `claude mcp get serplens-<app>` already shows the server, skip this step
and say so in the hand-off.

1. **User fetches the key.** This is the one interactive moment. Ask the user
   to open the SerpLens desktop app, switch to (or create) the project for this
   website, create an API key under **Settings → API keys**, and paste it
   back. The key is shown only once. Wait for it; do not reuse another site's
   key.

2. **Register the server** with the pasted key:

   ```sh
   claude mcp add serplens-<app> --scope user \
     --env SERPLENS_API_KEY=<key> -- npx -y @serplens/mcp
   ```

   - Never use `--scope project`: that writes the key into `.mcp.json` inside
     the site's repo. The key must not reach git, the README or any file in
     the site folder.
   - Don't repeat the key back to the user or print it in command output
     (mask it: `claude mcp get serplens-<app> | sed 's/serplens_[A-Za-z0-9_-]*/serplens_***/'`).

3. **Verify.** `claude mcp get serplens-<app>` shows `Status: ✔ Connected`.
   That proves the server starts, not that the key is valid; the tools only
   appear after the session is restarted (`claude --continue`), and then
   `/mcp` should list 35 tools for it. Five of them (`audit_page_score`,
   `get_page_data`, `check_robots_txt`, `get_sitemap`, `compare_urls`) work
   on their own; the other 30 need the SerpLens desktop app running.

To replace a key later: `claude mcp remove serplens-<app> -s user`, then
repeat this step. Setup docs:
https://serplens.com/docs/integrations/mcp-server

### 12. PostHog web analytics

Every site reports to one shared PostHog project, told apart by hostname, so
nothing is created per site.

- The first time, ask the user which PostHog project to use and for its
  project token and project id. Put the token in `templates/fly.toml` in place
  of `phc_YOUR_PROJECT_TOKEN` so later sites pick it up. The project token is
  public by design; never ask for or store a personal API key.
- The project needs cookieless tracking turned on
  (`cookieless_server_hash_mode: 2`) and session replay off. Do not send
  website events to a project that belongs to another product.
- Why shared: PostHog plans limit the number of projects, so one project per
  site runs out. Give a site its own project only if the user asks; it then
  needs its own token in its `fly.toml`.
- What is collected: pageviews, clicks (autocapture) and web vitals, in
  cookieless mode (`cookieless_mode: "always"`): no cookies or browser
  storage, so no consent banner. Session replay is off. Do not add
  `identify()` calls; they undo the privacy benefit.

The code was added in step 4 and went out with the deploy in step 6. If it is
missing (an older site), add it as step 4 describes, add the `[env]` block
from `templates/fly.toml` to the site's `fly.toml`, commit, push and deploy.

Verify, after the deploy:

1. `curl -s https://<app>.fly.dev/ | grep -c cookieless_mode` prints `1`.
2. Visit two pages with a browser PostHog will not discard as a bot. A plain
   headless browser is filtered out and sends nothing, so set a normal
   identity first:

   ```sh
   export AGENT_BROWSER_USER_AGENT="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
   export AGENT_BROWSER_ARGS="--disable-blink-features=AutomationControlled"
   agent-browser open https://<app>.fly.dev/ && sleep 6 && agent-browser close
   ```

   Don't use the user's own browser for this: they are logged in to the
   admin, and editors' visits are deliberately not tracked.
3. With the PostHog MCP server (`claude mcp list | grep posthog`; if it says
   "Needs authentication", the user signs in once through `/mcp`), run
   `switch-project` to the project id, wait about a minute, then `execute-sql`:

   ```sql
   SELECT properties.$host AS host, properties.$pathname AS path, count() AS events
   FROM events
   WHERE event = '$pageview' AND timestamp >= now() - INTERVAL 1 HOUR
     AND properties.$host = '<app>.fly.dev'
   GROUP BY host, path
   ```

   Expect a row per page visited. If the page made the request (`POST
   https://us.i.posthog.com/e/` returns 200) but no rows arrive, check that
   cookieless tracking is still on in the project (`project-get`,
   `cookieless_server_hash_mode` should be `2`); PostHog drops cookieless
   events when it is off.

When the site later gets its real domain, nothing changes in the code. The
new hostname shows up as a separate `$host` value next to `<app>.fly.dev`.

### 13. Hand-off

Tell the user:

- The local folder, the GitHub repo URL, and the hosted site and admin URLs.
- That they own the hosted admin and Claude is logged in to it.
- How collaborators join: GitHub access to the repo for code (ask for handles
  if none were given), and for content an invite from the hosted admin
  (Users → Invite User; with no email provider the admin gets a link to copy
  and send). Admin can manage users, settings, content structure and plugins;
  Editor can manage all content but none of those.
- Where each collaborator's Fly deploy token file is, that they need to send
  it privately, and when it expires.
- Code changes reach the hosted copy only on `fly deploy`; content edits in the
  hosted admin are live immediately and are never overwritten by a deploy.
- The Fly cost for this site.
- That analytics go to the shared PostHog project, filtered by this site's
  hostname, cookieless, with their own visits excluded while logged in to the
  admin.
- If step 11 was done, that SerpLens is connected as `serplens-<app>`, that its tools show up after
  restarting the session, and that most of them need the SerpLens desktop app
  open.

## Adding to this process

New standard steps go in the **Steps** section above as their own numbered
step, before Hand-off, with: what to run, how to verify it, and what to do if
it is already in place. Keep the reasons behind the stack in
**Stack choices**. When the user says "add X to my website setup", edit
this file, then commit and push the repo it lives in.
