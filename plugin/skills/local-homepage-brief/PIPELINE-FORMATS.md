# content-pipeline formats

What the content-pipeline app parses, as of its `main` branch in December 2026 (`prompts/brief_semantic.md`, `scripts/_brief_templates.py`, `scripts/_examples.py`, `scripts/build_matrix.py`, `scripts/_topical_maps.py`, `ui/frontend/src/lib/exampleCompare.ts`). Before writing, `git -C ~/Dev/content-pipeline pull --ff-only` and re-check these files if the formats below no longer match. `scripts/check_bundle.py` validates a bundle against them.

## `brief.md`: the semantic brief

The app recognises a semantic brief by its `| Vector_ID |` table header. Header lines are `Label: value` pairs joined by ` · `. Table rows start with a numeric Vector_ID; the row has exactly six cells. Several URLs in one cell are joined with `<br>`. A `|` inside a cell breaks the table, so write "/" instead.

```
# Content brief: <keyword> (<component ids, comma-separated>)

Page: <page URL>
Topical map: <map> (core) · Central entity: <...> · Central search intent: <...>
Macro context: <entity + attribute pair>
Micro context: <...>
Components: <component ids, comma-separated> · Vector IDs: <ids, comma-separated>

| Vector_ID | Component | Contextual Vector | Contextual Hierarchy | Contextual Structure | Contextual Connection |
|---|---|---|---|---|---|
| 1 | home-hero | ... | Subheadline | ... | |
| 41 | home-services | ... | H3 · 1 of 6 | ... | https://example.com/ac-repair |
```

The writer places each vector in the component it names, writes headings at the level given (`##` H2, `###` H3), turns FAQ-slot vectors into `faq_items`, inserts every listed link once, and adds no others. A connection reading `hold: ...` is copied as-is and gets no link.

## `examples/<id>.json`: one-shot example

```json
{
  "name": "Homepage: <keyword>",
  "components": ["home-hero", "home-services", "..."],
  "enabled": true,
  "brief": "<the whole brief.md text>",
  "copy": "",
  "notes": "Built by local-homepage-brief from user research on <topic>. Vector_IDs are fixed per component (see brief templates). Facts come from brand.md; the example's facts, links and places stay with its own page."
}
```

`copy` is keyed by `Vector <id>` lines when filled later:

```
Vector 3
### 24/7 Repairs, 2-Hour Response
<the copy>

Vector 41
...
```

Leave it empty until the user has reviewed copy for this page; an example's copy is what the writer imitates in format and length.

## `brief_templates/<component>.json`

One file per component. Placeholders in braces are filled by the brief agent per node. Fields per vector: `id` (string of digits), `vector`, `hierarchy`, `structure`, `connection`, `copy_mode` (`write` or `template`), `copy_template` (only for `template`).

```json
{
  "vectors": [
    {"id": "6", "vector": "Phone CTA", "hierarchy": "Button", "structure": "Fixed wording.", "connection": "", "copy_mode": "template", "copy_template": "Talk to a {trade} expert"},
    {"id": "41", "vector": "{service}", "hierarchy": "H3 · 1 of {n}", "structure": "...", "connection": "service page for {service}", "copy_mode": "write", "copy_template": ""}
  ]
}
```

Write the template from the brief: put `{city}`, `{region}`, `{trade}`, `{brand}`, `{service}`, `{city_dept}` back where the brief named this node's, and keep the research-specific wording only when it would hold for any city in the trade. Repeating rows (one per service, one per FAQ) become one generic row per ID range used.

## `components.md`

Two parts to merge into the project's file.

1. A `homepage` column in the page-type matrix (header `## Page type → components matrix` or `## PLP type → components matrix`), with `✓` for each component the homepage gets:

```
| Component | homepage |
|---|:-:|
| `home-hero` | ✓ |
| `home-faq` | ✓ |
```

If the project's table already has other columns, add `homepage` as a new column and mark `—` for the other page types.

2. One `## <component id>` section per component. A leading bullet block sets link flags (`internal_links`, `external_links`, `max_internal_links`, `max_external_links`); the rest is free text the writer and the brief agent read: purpose, length, voice, required mentions, do and don't.

```
## home-services

- internal_links: true
- max_internal_links: 10

Purpose: what the business does, one H3 per service, linked to its service page.
Length: 40–90 words per service, two short paragraphs.
Voice: first person plural, plain, specific. Open with the problem the service prevents.
Do: name materials, brands and code standards the business really uses; one local anchor per service.
Don't: repeat the hero's figures; use "high-quality" or "top-notch" without a specification.
```

## `matrix-row.csv`: the homepage as a topical-map row

Columns from `scripts/_topical_maps.py` `TEMPLATE_COLUMNS`, plus `vector_ids`. `PLP type` is `homepage` so `load_page_type_matrix` resolves its components; `sections_copy_needed_json` lists them explicitly too.

```
Primary target keyword,section,PLP type,Page title,URL slug,H1 tag,Meta description,location,dejan_entity,page_context_json,sections_copy_needed_json,brief_path,cosine_similarity_target,entity_richness_target,word_count_target,vector_ids
"<keyword>",core,homepage,"<title>",/,"<H1>","<meta>",,,,"[{""module"": ""home-hero"", ""slot_id"": ""home-hero""}, ...]",runs/<date>/<keyword-slug>/brief.md,,,<words>,"1,2,3,..."
```

## `research-map.json`

Not read by the app. One entry per vector:

```json
[{"vector_id": "71", "component": "home-problems", "answers": [{"type": "nudge", "statement": "...", "segment": "...", "rank": 1, "sources": 4, "voice": "audience", "quote": "...", "url": "..."}], "source": "research"}]
```

`source` is `research` or `blueprint`. Add a final entry `{"unplaced": [...]}` listing research items that went in no component, with why.
