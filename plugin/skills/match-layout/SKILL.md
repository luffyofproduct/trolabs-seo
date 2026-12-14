---
name: match-layout
description: Rebuild a page on one of our EmDash websites so its layout and components match a reference page from another site. Takes two URLs, the page we are working on and the example page to mimic. Uses the agent-browser CLI (required) to open both pages, compare them at desktop and mobile sizes, and identify the layout and component gaps on each; then builds the missing pieces as reusable EmDash block types (plus header, footer and site-wide chrome), fills the page with placeholder copy, and re-checks both sizes in agent-browser before and after deploying. Use when the user gives two URLs and asks to make one page look like, match, mirror or copy the layout of the other, or invokes /match-layout.
---

# Match a page's layout to a reference page

Input: **two URLs**.

1. **Target**: the page on our site we are changing, for example
   `https://your-site.fly.dev/`.
2. **Reference**: the example page whose layout we want, for example
   `https://www.example-law-firm.com/`.

If either URL is missing, ask for it. That is the only question to ask up front.

Output: the target page rebuilt with the reference's **structure and
components**: section order, layouts, interactive patterns, header, footer,
floating elements. It is filled with placeholder copy written for our business.
Desktop and mobile both work, and both are verified in a real browser.

## agent-browser is required

This skill only works if you **look at both pages in a real browser**.
agent-browser is that browser. Reading HTML, fetching pages with curl or
WebFetch, or guessing from memory misses most of what matters here:

- lazy-loaded sections
- sliders, tabs and accordions, and which item starts open
- sticky bars that appear on scroll
- floating buttons
- how the layout reflows on a phone

So:

- **Use agent-browser for every comparison and every verification.** Do not
  substitute a fetch tool, a headless-Chrome one-liner or a description of the
  page.
- **Open both pages.** The reference and the target both get opened and
  captured. Never compare against a remembered version of either.
- **Do both sizes.** Desktop (1440px wide) and mobile (390px wide), for both
  pages. The gap report lists desktop gaps and mobile gaps; a phone layout can
  differ from the desktop one (menus, stacked sections, swipeable tabs,
  sticky call buttons).
- **Check the build in agent-browser too.** After building, re-open the target
  in agent-browser at both sizes and compare it against the reference again.
  Do it locally before deploying and on the live site after.
- If agent-browser is not installed, install it first:
  `npm i -g agent-browser && agent-browser install`. If it can't be
  installed, stop and tell the user. Do not continue without it.

## Ground rules

- **Copy the layout, never the content.** Do not copy the reference's text,
  images, logos, brand colours taken from its logo, names, reviews or numbers.
  Write placeholder copy about *our* business. Use our own images, or the
  placeholders already in our media library.
- **Placeholders must look like placeholders.** Use review names like
  `Customer Name 1`, ratings labelled "(placeholder)", and prices and stats
  like `$X,XXX`, `XX%`, `XX,XXX`. Use a fictional phone number from the
  555-01xx range. Nothing published may read as a real claim, review or
  statistic.
- **Desktop and mobile parity is required.** The user wants both. Check every
  new component at 1440px and at 390px before calling it done.
- **Build reusable blocks, not one-off markup.** Every new section becomes an
  EmDash block type that editors can reuse on other pages from the admin.
- **Content lives on the hosted copy.** Edit content and schema on the shared
  hosted site (for example `https://<site>.fly.dev`), not on localhost.
  Localhost is for code and render tests only.
- **Commit and push before every deploy**, so a collaborator's deploy doesn't
  overwrite the change.

## Tools

- **`agent-browser` CLI (required, see above).** It drives a real Chrome; you
  use it to open, scroll, screenshot, click and inspect both pages. See the
  `agent-browser` skill for its full command set. The commands this skill
  relies on are `open`, `set viewport`, `eval`, `screenshot`, `snapshot -i`,
  `hover` and `close`.
- The site repo's `AGENTS.md` and `.agents/skills/` (EmDash docs). Read
  `AGENTS.md` first: it lists the existing blocks and the site's conventions.
- `references/emdash-blocks.md` in this skill: how to add block types, how to
  push schema to the live site, and the gotchas found the first time this was
  done. **Read it before writing any block.**

## Steps

### 1. Open both pages in agent-browser and capture them at both sizes

You need four sets of screenshots, all taken with agent-browser:

| | Desktop 1440px | Mobile 390px |
|---|---|---|
| Reference | `ref-d-*.png` | `ref-m-*.png` |
| Target | `ours-d-*.png` | `ours-m-*.png` |

Many sites render content lazily, so a single `--full` screenshot comes out
blank below the fold. Use a tall viewport and scroll in steps:

```bash
D=<repo>/.astro/compare; mkdir -p $D
agent-browser set viewport 1440 3000
agent-browser open <URL>; sleep 3
H=$(agent-browser eval "document.documentElement.scrollHeight" | tr -dc 0-9)
i=0; y=0; while [ $y -lt $H ]; do
  agent-browser eval "scrollTo({top:$y,behavior:'instant'})" >/dev/null; sleep 0.8
  agent-browser screenshot $D/ref-d-$(printf %02d $i).png >/dev/null   # absolute path
  i=$((i+1)); y=$((y+3000)); done
sips -Z 1600 $D/ref-d-*.png   # shrink before viewing
```

- Repeat this for the target (`ours-d-*`).
- Then repeat for both pages at `set viewport 390 1800`, stepping 1800px
  (`ref-m-*`, `ours-m-*`).
- **View every screenshot.** Look at all of them, not just the first few. The
  bottom of a long page holds as many components as the top.
- `.astro/` is gitignored, so screenshots never end up in a commit.
- To review many phone screenshots at once, write a small HTML page that puts
  6–7 of them side by side, open it with `file://` at a wide viewport, and take
  one screenshot of that. No image tools are needed.
- **Use agent-browser for what screenshots hide.** On the reference, at both
  sizes:
  - `agent-browser snapshot -i` lists the interactive elements
  - hover the nav to see dropdowns
  - open the mobile menu
  - click a tab, a slider arrow and an accordion item to see what changes
  - scroll to find sticky bars and floating buttons

  Note which components behave differently on mobile.

### 2. Identify the gaps on desktop and on mobile

Compare the reference and the target side by side, from the agent-browser
captures. Do desktop first, then mobile. Before building anything, give the
user the comparison: layout and components only, never copy or images.
Group it as:

- **Site-wide:** header (nav dropdowns, phone, buttons), any sticky in-page
  section nav, floating call/chat buttons, footer, section background rhythm
  (white / grey / dark), and slider usage.
- **Section by section:** the reference's section, what we have instead, and
  what is missing entirely.
- **Mobile-specific gaps:** how the reference's header, menu, sections, tabs,
  sliders and tables behave at 390px compared with ours, and which floating
  or sticky elements appear on phones.
- **Reusable patterns:** the handful of patterns that make up most of the
  reference (for example image + expandable list, side tabs, top tabs, card
  slider, detailed expandable rows, hero with rating badge and stats bar,
  table, map cards, banner). Recommend building these as blocks.

Ask the user whether to build all of it or only part. If they already said
"build everything", go ahead.

### 3. Build to fill the gaps

Follow `references/emdash-blocks.md`. In short:

1. **Reuse existing blocks** where they already match the pattern.
2. **Shared parts first:**
   - a `Band` wrapper (full-width section, `background` white/gray/dark,
     centred headline and subheadline)
   - a shared icon map
   - a `Slider` part
   - one shared script for tabs, sliders, "See all" / "Load more" and
     single-open accordions, loaded once in the layout
   - one shared CSS file
3. **One `.astro` component per new block type.** Register it in
   `MarketingBlocks.astro` and `blocks/index.ts`.
4. **Define every block type once** in `scripts/block-types.py`, which is the
   source of truth. Insert the definitions into `seed/seed.json` as text,
   without reformatting the file, add them to the pages `allowedTypes`, and
   run `npx emdash seed --validate`.
5. **Responsive from the start.** Grids collapse to 2 and then 1 columns;
   sliders show 3 → 2 → 1.15 cards; side tabs become a row that scrolls
   sideways; tables stack each row; nothing may cause sideways page scroll.
6. **Site-wide chrome in the layout** (`Base.astro`; its styles are scoped, so
   edit them there rather than overriding from global CSS):
   - nested menu items become dropdowns
   - a menu item with CSS class `phone` becomes the header phone number and
     the floating call button
   - an optional "on this page" jump bar built from section `h2`s
   - footer styling
7. If the page's first block is a new hero type, update the template's hero
   detection (`PageView.astro`, `utils/page.ts`). Otherwise the page title
   renders as an extra `h1` above it.
8. Run `npx astro check` and `npm run build`; both must be clean.

### 4. Compose the page with placeholder copy

- Write a small script, kept in the job's tmp folder, that builds the page's
  `content` array in the reference's section order.
- Give new blocks new `_key`s (for example `r2-01-hero_banner`). An existing
  key's `_type` can never change.
- Reuse blocks you are keeping, such as the lead form, verbatim from the live
  page.
- Give sections that menus link to an `anchor_id`.
- Keep the page within the pages field's `maxItems`.
- Copy rules: see Ground rules.

### 5. Check the build in agent-browser, desktop and mobile

1. Start the dev server. It auto-applies seed block types and regenerates
   `emdash-env.d.ts`.
2. Get a local admin session with
   `curl -c jar "http://localhost:4321/_emdash/api/setup/dev-bypass?content=0"`.
3. PUT the pages `content` field validation, then create and publish a
   throwaway page with the content.
4. Open it in agent-browser and capture it at 1440 and 390 (step 1's method).
   Put each capture next to the matching reference capture, desktop with
   desktop and mobile with mobile, and look at every section. Anything that
   still differs in layout or behaviour is a remaining gap: fix it and
   re-capture.
5. Then use `agent-browser eval` to check that:
   - exactly one tab panel shows per tab group, and clicking a tab switches it
   - slider arrows scroll the track
   - "See all" / "Load more" reveal the hidden items
   - dropdowns open on hover and on keyboard focus
   - the mobile menu opens and lists sub-links indented
   - the page has exactly one `h1`
   - `document.documentElement.scrollWidth > innerWidth` is false at 390px
6. Local images from the live media library will show as broken. That is
   expected; judge images on the live check.

### 6. Ship

1. **Commit and push to `main`**, with the attribution line.
2. **Deploy:** run `fly deploy --ha=false --remote-only` with the site's
   stored deploy token.
3. **Push the schema to the live site** through the admin API (see the
   reference file):
   - POST each new block type
   - PUT the pages `content` field's `allowedTypes` and `maxItems`
4. Replace the menus through the menus API if the header or footer changed.
5. Update the page with `npx emdash content update pages <slug> --rev <rev>
   --file content.json -u <live url>`. Get the `_rev` from
   `GET /_emdash/api/content/pages/<slug>`. Add `--draft` unless the user wants
   it published.
6. **Verify live in agent-browser at 1440 and 390**, compared against the
   reference again:
   - screenshots of every section
   - `[...document.images].filter(i=>i.complete&&!i.naturalWidth).length === 0`
   - no sideways overflow on mobile
7. Fix anything found, commit, push, redeploy, and re-check.

### 7. Report

Tell the user:

- the live URL
- what now matches on desktop and on mobile, grouped the way the gap report
  was, plus any gaps you chose to leave
- which new blocks editors can reuse (they appear in the admin's block editor)
- what still needs real input: phone number, real numbers and reviews, photos,
  and draft pages the menus link to

Keep it short. Update the site's `AGENTS.md` with the new blocks and menu
conventions as part of the commit, so the next agent knows they exist.
