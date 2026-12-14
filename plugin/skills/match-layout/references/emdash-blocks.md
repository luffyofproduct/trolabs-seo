# EmDash block types: how-to and gotchas

These notes come from the first time this skill was done, on a site built with
EmDash 1.5, Astro, the marketing template, and Fly.io. The paths below are the
ones that site uses: see `scripts/block-types.py`,
`src/components/blocks/{HeroBanner,Reviews,MediaAccordion,SideTabs,TopTabs,CardSlider,RichList,Table,Banner,CardGrid,ResultsGrid,FaqTabs}.astro`,
`src/components/parts/` and `src/styles/blocks.css`.

## Defining block types

A block type is
`{slug, label, description, icon, category, currentVersion: 1, versions: [{version: 1, fields: [...]}]}`.

**Field types**
- Top-level fields: `string`, `text`, `url`, `image`, `select`, `boolean`,
  `repeater`, `portableText`.
- Repeater sub-fields may only be `string`, `text`, `url`, `number`,
  `integer`, `boolean`, `datetime`, `select` or `image`.
- No nested repeaters and no object groups. Put lists inside a text field
  (one item per line) and split it in the component.

**Select options go in different places depending on where the select is:**
- Top-level select: `{"type": "select", "validation": {"options": [...]}}`
- Select inside a repeater: `{"type": "select", "options": [...]}`

If you mix these up, `seed --validate` fails with
`options: is not supported for type "select"`.

**Repeater limits** go in `"validation": {"maxItems": N, "subFields": [...]}`.

**Conventions**
- `headline` comes first and `anchor_id` last. The admin labels a collapsed
  block by its first filled text field.
- `anchor_id` uses the pattern `^(?:$|[a-z][a-z0-9_-]*)$`.
- Field labels carry the help text, because blocks have no separate help
  field.

**Keep one source of truth.** A Python module (`scripts/block-types.py`)
defines the blocks once. Use it both to insert them into `seed/seed.json` and
to produce the bodies for the live schema API.

## Editing seed.json

- Insert new block definitions as text, just before the closing
  `\n\t],\n\t"collections"` of the `blockTypes` array. Never `json.dump` the
  whole file, which reformats it into a huge diff.
- Add each new slug to the pages `content` field's `validation.allowedTypes`.
  Raise its `maxItems` if the page needs more sections (default 20).
- Run `npx emdash seed --validate`.

## Components

- Block components receive `value` (the block's fields) and `blockKey`.
  `blockKey` is unique per block and is used to build tab and panel ids.
- Images: `import { Image } from "emdash/ui"` and render
  `<Image image={v.image} ... />`. Treat every image as optional.
- Links: pass stored URLs through `sanitizeHref()` from `emdash`.
- Icons: `astro-iconset` Phosphor icons. Every icon used must be listed under
  `include.ph` in `astro.config.mjs`; add new ones there.
- **Scoped styles:** Astro scopes styles to the component's own elements. A
  wrapper rendered by a child component (for example the `Band` section) has a
  different scope, so to style "inside a dark band" write
  `:global(.band--dark) .my-thing`.
- **`hidden` vs `display`:** a component rule like `.panel { display: grid }`
  beats the browser's `[hidden]` rule. Tabs then show every panel, and "See
  all" items show from the start. Add `[hidden] { display: none !important; }`
  to the shared CSS.
- **ARIA typing:** `aria-selected` must be `"true"` or `"false"`. Writing
  `String(bool)` fails `astro check`.
- **Native accordions:** `<details name="group">` gives one-open-at-a-time
  behaviour. Keep a small script fallback for older browsers.
- **Interactive behaviour:** put it in one script component loaded once in
  `Base.astro`, driven by data attributes: `[data-tabs]` with
  `role=tab`/`aria-controls`, `[data-slider]` with `[data-prev]`/`[data-next]`,
  and `[data-collapsible]` with `[data-extra]` items and a `[data-more]` button.
- **Register each block** in `MarketingBlocks.astro`
  (`defineBlockComponents`) and export it from `components/blocks/index.ts`.
  `astro check` reports an unknown key until `emdash-env.d.ts` includes the
  new type. The dev server regenerates that file once the local database has
  the block type.
- **New hero type:** if the new hero is the page's first block, update
  `PageView.astro` (`hasHero`) and `utils/page.ts` (SEO fallbacks) to
  recognise it.

## Layout chrome (Base.astro)

- Menu items have `children`, so render dropdowns from nested items. Make them
  open on `:hover` and `:focus-within`, and indent children in the mobile
  panel.
- A primary menu item with CSS class `phone` (`tel:` URL, `titleAttr` as the
  small note) works well for both the header phone number and the floating
  call button. Leave it out of the normal links.
- Base's `<style>` is scoped, so header and footer overrides belong there.
  Global CSS loses on specificity.
- On phones at 520px and narrower, check that the logo still fits next to the
  phone icon, the button and the menu toggle. If not, move the header button
  into the mobile menu.

## Local testing

- `npx astro dev` applies seed block types to the local database on start.
- Get a local admin session (local only):
  `curl -c jar "http://localhost:4321/_emdash/api/setup/dev-bypass?content=0"`.
  Then call the APIs with `curl -b jar -H "X-EmDash-Request: 1"`.
- The local pages field is not updated from the seed. Update it with
  `PUT /_emdash/api/schema/collections/pages/fields/content` and the body
  `{"validation": {...}}`.
- Test page:
  1. `POST /_emdash/api/content/pages` with `{"slug": "...", "data": {"title": ..., "content": [...]}}`
     (no `status` field).
  2. `POST /_emdash/api/content/pages/<id>/publish`.
- `astro dev stop` stops the server.

## Live site (hosted copy)

- **Auth:** run `npx emdash login --url <live>` once. The token is stored in
  `~/.config/emdash/auth.json` under the site URL (`accessToken`), and
  `npx emdash whoami -u <live>` refreshes it. Send
  `Authorization: Bearer <token>` and `X-EmDash-Request: 1`.
- **Schema changes are not applied from the seed** on an existing database.
  Push them yourself:
  - Create a block type: `POST /_emdash/api/schema/block-types` with
    `{slug, label, description, icon, category, fields}`.
  - Update a field: **PUT** (not PATCH)
    `/_emdash/api/schema/collections/pages/fields/content` with
    `{"validation": {...}}`. PATCH returns a 404 HTML page.
- **Menus:**
  - `GET /_emdash/api/menus/<name>` and `PUT` it with `{label}`.
  - `DELETE /_emdash/api/menus/<name>/items/<id>`.
  - `POST /_emdash/api/menus/<name>/items` with `{type: "custom", label, customUrl, cssClasses?, titleAttr?, parentId?, sortOrder}`.
    Create each parent first and use its returned id for the children.
- **Content:**
  - Get the `_rev` from `GET /_emdash/api/content/pages/<slug>`; it is the
    top-level `_rev`.
  - Update with
    `npx emdash content update pages <slug> --rev <rev> --file content.json -u <live>`.
    It publishes unless you pass `--draft`.
  - A block's `_type`, `_version` and `_key` are immutable. Give new blocks new
    keys.
- **Media:** `npx emdash media list -u <live> --json`. Image values are the
  full media objects (`{id, provider, filename, ...}`); reuse them from
  existing blocks.
