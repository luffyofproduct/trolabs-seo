---
name: score-draft
description: Score a draft or a live URL against the SERP for its keyword, then say exactly what to change to lift the scores. Use when the user wants a draft checked, asks whether a page is on-topic enough, or wants to improve content against ranking pages.
---

# Score draft

## Goal

A verdict on whether the draft meets the SERP's targets, and a short list of edits that will move the numbers.

## Inputs

- The keyword.
- The draft text, or a URL to fetch.
- The targets. If the conversation already has `get_serp_signals` output for this keyword, reuse it. Otherwise call it once (1 SerpAPI search).

## Steps

1. Call `score_content` with the keyword and the `content` or `url`.
2. Compare against the targets in the signals `summary`: similarity, richness and word count.
3. Compare the draft's `top_entities` with `must_cover_entities` and `gap_entities` to find what is missing.
4. Recommend edits, then re-score after the user revises. Stop when the targets are met; do not chase the top of the SERP.

## How each score lifts

- **Similarity** lifts by adding on-topic content, using the topic's related vocabulary, and cutting off-topic padding. Adding length alone does not lift it.
- **Entity richness** lifts by mentioning more real, named concepts in prose. Entities dropped into a list count for much less than entities worked into sentences.
- **Entity gaps** close by adding the specific missing entities where they naturally belong.
- **Word count** is a range to land in, not a goal. Under the range means sections are missing; far over means padding.

## Output

1. A table: `metric` · `draft` · `target` · `status`.
2. **Missing entities**, each with the section it belongs in.
3. **Edits**, most impactful first, each naming the passage and the change.

## Don't

- Don't rewrite the draft unless asked. Recommend edits.
- Don't suggest stuffing entities into a list to raise richness.
