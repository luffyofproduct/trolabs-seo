---
name: keyword-map
description: Turn seed topics into a page plan. Discovers real search queries, clusters them by shared ranking URLs, and maps each cluster to one page. Use when the user wants keyword research, a keyword map, a content plan, or asks which pages to build for a topic.
---

# Keyword map

## Goal

A table of pages to build, each with a primary keyword and the supporting keywords that belong on the same page. One cluster is one page: keywords that share ranking URLs are answered by the same page in Google's eyes.

## Inputs

- Seed topics (1 to 5 plain phrases). Ask if none were given.
- Country and language. Default `gl: us`, `hl: en`.

## Steps

1. **Discover.** Call `discover_keywords` with the seeds in `simple` mode. It is free. Poll `get_job` (`app: keyword-research`) until done, then page through all rows with `offset`.
   - Only use `recursive` mode if the user asks for breadth, and call `estimate_keyword_discovery` first so they see the size.
2. **Prune before spending.** Clustering costs 1 SerpAPI search per keyword, so cut the list first:
   - Drop off-topic, branded-competitor and near-duplicate keywords (plural and word-order variants of one another).
   - Rows carry `similarity_score` against the seed; treat low scores as candidates to drop, not as a hard rule.
   - Tell the user how many keywords are left and what the clustering will cost. Call `get_credits` if the list is over 200.
3. **Cluster.** Call `cluster_keywords` with the pruned list. Poll `get_job` until done.
4. **Map.** For each cluster pick the primary keyword (the broadest phrasing that still matches the intent), then name the page type it needs (guide, listing, comparison, tool, FAQ).

## Output

A table: `page` · `primary keyword` · `supporting keywords` · `page type` · `notes`. Order by how central the cluster is to the seeds. List unclustered keywords separately, since each is its own small page or not worth a page.

End with the two or three clusters worth briefing first and offer to run `serp-brief` on them.

## Don't

- Don't cluster an unpruned discovery dump.
- Don't invent search volumes. This workflow has none; say so if asked.
