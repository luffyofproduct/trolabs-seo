---
name: serp-brief
description: Build a content brief for one keyword from the live Google SERP. Reports what ranking pages cover, the entities and topics a page must include, the gaps competitors leave, and length targets. Use when the user wants a brief, an outline, or asks what a page needs to rank for a keyword.
---

# SERP brief

## Goal

A brief a writer can work from without opening the SERP: what the page must cover to be on-topic, where it can do better than what ranks, and the measurable targets it will be scored against.

## Inputs

- One keyword. One brief per keyword; run the skill again for the next one.
- Optional location (defaults to United States).

## Steps

1. Call `get_serp_signals` with the keyword. It costs 1 SerpAPI search and takes 20 to 60 seconds.
2. Check `serp_coverage` first. If fewer than half the pages were scored, say so: the targets rest on a thin sample.
3. Read the signals in this order:
   - `ai_overview_text` and `ai_overview_topics`: what Google itself summarises. These topics carry extra weight.
   - `topic_intelligence`: the ranked list of topics. The top of this list is the outline.
   - `consensus_topics`: topics most pages share. High `page_count` means table stakes.
   - `must_cover_entities`: named things at least half the ranking pages mention.
   - `gap_entities`: high-quality entities few pages mention. This is where the page can add something.
   - `top_passages`: the prose competitors win on. Use it to judge depth and angle, never to copy.
   - `summary` and `median_word_count`: the length, similarity and richness targets.

## Output

1. **Search intent** in one or two sentences, inferred from what ranks.
2. **Targets**: word count, similarity and entity richness, taken from `summary`.
3. **Outline**: H2s and H3s built from `topic_intelligence`, with table-stakes sections marked.
4. **Must-cover entities**, grouped by the section they belong in.
5. **Gaps to exploit**: the `gap_entities` and angles worth adding, with one line each on why.
6. **Who ranks**: the top pages with their word counts and scores.

## Don't

- Don't pad the outline with topics that are not in the signals.
- Don't name specific competitors' claims as facts for the writer to repeat.
