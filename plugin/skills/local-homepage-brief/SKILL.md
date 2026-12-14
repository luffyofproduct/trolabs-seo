---
name: local-homepage-brief
description: Turn a user-research question map and stack ranks into a semantic content brief for a local service business homepage (contractor, trade or home service site in one city). Each ranked question or insight becomes a contextual vector with its hierarchy and a contextual structure (what the copy must actually say), placed in a component of the reverse-engineered local lead-gen homepage model (hero with quote form, proof pillars, projects, services, problems, types, process, pricing, reviews, service areas, CTA, FAQ). Outputs files the content-pipeline app imports directly (brief.md, example JSON, brief templates, components.md entries, topical-map row). Use when the user asks to structure, plan or brief a local services homepage, map user research or a question map to homepage sections, or build content-pipeline example briefs for a homepage.
---

# Local homepage brief

## Goal

One semantic brief for a local service homepage, where every row answers a real question or need from user research, sits in the component that the local lead-gen homepage model uses for that kind of answer, and tells the writer exactly what to say. The brief is shaped so the content-pipeline app can take it as-is: as the page's uploaded brief, as a one-shot example brief, and as reusable brief templates for the next city or trade.

The translation is the whole job:

```
user-research item (motivation / friction / nudge / question, ranked)
  → contextual vector   (the question the page answers, in the user's terms)
  → contextual hierarchy (component, heading level, order)
  → contextual structure (what the copy must say: opening answer, entities, format, length, proof)
  → contextual connection (where it links)
```

Read `BLUEPRINT.md` before step 3: it is the component library (the homepage model, each component's vectors, copy formulas, word budgets and trade emphasis). Read `PIPELINE-FORMATS.md` before step 7: it holds the exact file formats the app parses.

## Inputs

Ask for whatever is missing, in one message.

1. **Focus keyword or topic**, e.g. "custom cabinets Beverly Hills". From it: `{trade}`, `{city}`, and the region the city sits in.
2. **User-research output** from the `user-research` skill for this topic: the report link (read it with the artifacts reader) and the evidence JSON saved beside it. You need its segments, the three stack ranks per segment and the question map. If there is none, offer to run `user-research` first (it costs SerpApi searches and keyword credits; say so). If the user wants to go ahead without it, build from the blueprint's default vectors only, and mark every row's source as `blueprint` in `research-map.json`. Say plainly that the brief is then unvalidated.
3. **Business facts**: brand name, services offered (and which have their own page), license class and number, years in business, project counts, price ranges, payment terms, warranty, crew, real projects, real reviews, service areas, address and phone. Take these only from the user or their files (brand.md, Google Business Profile export, price sheet). Never fill them from the competitor corpus or from memory.
4. **content-pipeline project** slug, if the files should go straight into that project's folder, `projects/<slug>/` inside the content-pipeline checkout (ask where it is if you don't know). Without one, write the bundle to `./homepage-brief/<keyword-slug>/` in the working folder.
5. **Live site**, if any: its base URL, so the brief can link real service pages. Check each internal link returns 200 without redirect (`curl -s -o /dev/null -w "%{http_code}"`).

This skill holds the page model, not niche knowledge. Domain facts come from the research evidence and the business facts. Don't carry segments or findings from another topic.

## Steps

### 1. Set the page's context

Write down, before any vector:

- **Central entity**: `{trade} services in {city}` (the business as a local provider of the trade).
- **Central search intent**: hire a local `{trade}` contractor (or the intent the research's top motivation shows, e.g. "fix a {problem} fast").
- **Macro context**: `{city} {trade} contractor` + its services, prices and proof. Everything above the FAQ serves it.
- **Micro context**: what ties the homepage to the rest of the site: service areas, permits and regulation, the service pages. It goes last, behind a bridge, and stays shorter.
- **Trade archetype** (BLUEPRINT "Trade emphasis"): repair-led, custom fabrication, build and regulated, or commercial-heavy. It decides which components carry weight.

### 2. Read the research and classify every ranked item

From the report, take for each segment its ranked motivations, frictions and nudges, and every row of the question map with its rank, `asked`/`implied` flag, sources and keyword volume.

Give each item one **answer type** (what kind of copy answers it). The answer type decides the component:

| Answer type | Typical items | Component (BLUEPRINT) |
|---|---|---|
| Who to hire / can I trust them | fear of a bad contractor, unlicensed work, being ripped off | hero pillar (credentials), `home-why`, `home-projects`, FAQ "licensed and insured" |
| What will it cost | price unknown, quote shock, hidden fees, financing | hero pillar (price), `home-pricing`, FAQ cost |
| How long / how disruptive | downtime, mess, dust, a business that must stay open | hero pillar (speed), `home-process` steps, FAQ timeline |
| What's wrong / what do I need | a symptom without a diagnosis (leak, crack, stuck gate) | `home-problems` |
| Which option is right for me | material, type, style, repair vs replace | `home-types`, FAQ "best material" / "repair or replace" |
| What do you do | can you do X, do you do commercial | `home-services`, `home-commercial` |
| What happens next | how it works, what to expect, permits | `home-process`, `home-pricing` regulation vector |
| Am I allowed / is it eligible | permits, zoning, HOA, code | `home-pricing` regulation vector, FAQ permits |
| Do you serve me | my neighborhood, my city | `home-areas`, FAQ service area |
| Why act now | a struggling moment, a deadline, damage getting worse | `home-problems` headings, emergency pillar, `home-cta` |

Rules:

- **Asked questions** with high rank become FAQ vectors or H3s in their component; **implied** questions become H3s inside a component (they are needs, not search phrasings).
- **Top motivation** of the largest segment sets the hero subheadline's angle and the CTA's objective.
- **Top 4 frictions** across segments become the 4 hero proof pillars, highest-ranked first. A friction the business can't answer with a verified fact gets no pillar; use the next one.
- **Nudges** become problem headings, in the customer's words ("Gate opens, then reverses on its own"), and the CTA's opening.
- An item that fits no component goes in the FAQ, or is left out and recorded as unplaced. Never stretch a component to hold it.
- Creator-only (unvalidated) items fill in only after audience items, and are marked so in `research-map.json`.

### 3. Pick the components and their order

Start from the default order in BLUEPRINT ("Page order") and the trade archetype's emphasis. Keep a component when either the research places at least one item in it, or it is a conversion component the model always has (hero, services, CTA, FAQ). Drop the rest. Then make only these moves:

- The research's #1 friction is cost: move `home-pricing` up, right after `home-services`.
- The largest segment is repair-led (nudged by a symptom): move `home-problems` above `home-services`.
- No verified projects or reviews: drop `home-projects` / `home-reviews` and note it. Don't hold a slot for invented proof.

### 4. Write the vectors

For each kept component, start from its vector table in BLUEPRINT, keep the Vector_IDs (they are fixed per component, so templates and examples line up), and adapt:

- **Contextual Vector**: the question or heading, in the user's terms from the research (not a creator's wording). For template rows with no research item, fill the placeholders.
- **Contextual Hierarchy**: the heading level and order, e.g. `H2 · 1`, `H3 · 2 of 4`, `FAQ · 5`, `Subheadline`. Order H3s inside a component by the rank of the item each answers.
- **Contextual Structure**: what the copy must say. Write it the way the examples in BLUEPRINT do:
  1. **The opening**, in quotes when the answer has a set shape: `"The best place to start is X."`, `"Yes. We pull permits with {city_dept}."`, `"Most {service} in {city} costs $X to $Y per {unit}."`
  2. **What to cover, in order**, naming the entities to mention: unique attributes of this business first (its own methods, guarantees, numbers), then the root attributes every {trade} has, then rare ones that set it apart. Name materials, brands, code sections, neighborhoods and the city department when the research or business facts support them.
  3. **Format**: numbered steps, bullets, a labelled price list, two short paragraphs, a header plus a paragraph.
  4. **Reader assumption**, when it matters: "assume they've never hired a {trade} before", "they already know what's broken".
  5. **Length** (from the component's word budget).
  6. **Proof rule**: which figures must come from brand.md, and what to write if one is missing.
- **Contextual Connection**: real service-page URLs from the live site (checked), or `hold: service page for {service} not built yet`. Nothing else links out from a homepage vector unless the research shows it is needed (e.g. a city permit page).

Every row must be traceable: record in `research-map.json` the research item(s) it answers, their rank, segment and source count, or `blueprint` for a default row.

### 5. Settle the headline fields

These come from the matrix row, not from vectors (the writer doesn't write them):

- **H1**: `{City} {Modifier} {Trade} | {Service 1}, {Service 2} & {Service 3}` when the business name follows the model, otherwise `{Brand}: {Trade} {services} in {City}`. Services in research rank order.
- **Title**: the H1, trimmed to about 60 characters.
- **Meta description**: the brand, the top 3 services, the city and the verified proof point, about 150 characters.

### 6. Check the brief before writing files

- Every component has at least one vector, except `home-reviews` (pasted, not written).
- No contextual structure asks for a number, project, review, license or award that the business facts don't hold. Where one is missing, the structure says what to write instead ("if no figure is given, describe the payment steps without percentages").
- No sentence, story or stat from the competitor corpus is in the brief. The model gives structure only.
- Each H3 has a distinct purpose; no two vectors answer the same question.
- Macro components come before micro ones; FAQ last.
- Word budgets add up to roughly the BLUEPRINT page target for the kept components.

### 7. Write the bundle

Write these files (formats in `PIPELINE-FORMATS.md`), then run the checker:

```
python3 <this skill>/scripts/check_bundle.py <bundle folder>
```

| File | What it is for in content-pipeline |
|---|---|
| `brief.md` | The page's semantic brief. Upload it on the page's detail view ("Upload brief"), or place it at the row's `brief_path`. |
| `examples/<id>.json` | The same brief as a one-shot example (Settings → Examples), so the brief agent adapts it for the next homepage. `copy` stays empty until a reviewed copy exists. |
| `brief_templates/<component>.json` | One per component: the vectors with `{city}`, `{trade}`, `{brand}` placeholders put back, so any homepage gets them. Fixed-wording rows (phone CTA label, form heading) use `copy_mode: "template"`. |
| `components.md` | The homepage page-type column for the components matrix and one `## <component>` entry per component (length, voice, do/don't, link flags). Merge into the project's file; don't replace it. |
| `matrix-row.csv` | The homepage as a topical-map row (keyword, `homepage` type, URL slug `/`, H1, title, meta, `sections_copy_needed_json`, `vector_ids`). |
| `research-map.json` | Vector_ID → the research items it answers. Not read by the app; it's the audit trail. |
| `facts-needed.md` | Every business fact the brief relies on that the user hasn't supplied yet. |

With a project slug: write into `projects/<slug>/` (brief to `runs/<date>/<keyword-slug>/brief.md`). Before changing a file that already exists there (components.md, a template, an example with the same id), show the diff and ask. Never overwrite silently.

### 8. Show it

Publish a review page as an artifact where the artifacts tool is available (private to the user), or write `plan.html` beside the bundle. It shows:

1. The page as a stack of components in order, each with its vector count and word budget.
2. The research-to-vector map: each ranked item → vector → component, with unplaced items listed.
3. The brief table.
4. The facts still needed.

Then give the bundle path and the next step in content-pipeline (upload the brief, or enable the example and run the brief agent on another homepage row).

## Don't

- Don't invent business facts: no figures, licenses, awards, projects or reviews the user didn't give. The competitor corpus showed shared license numbers and filler stats; the model is the structure, never the claims.
- Don't copy a sentence, story or stat from any competitor page into a structure or an example.
- Don't write testimonials or ask the writer to. Reviews are pasted from real sources.
- Don't put an item in a component it doesn't answer, to fill the layout.
- Don't use creators' wording for vectors; use the audience's.
- Don't repeat the brand name as the subject of every paragraph. H1, hero opening, and at most once per major component.
- Don't give a homepage vector a link it doesn't need. The homepage links down to service pages.
- Don't change Vector_ID ranges; the templates, examples and `vector_ids` column depend on them.
