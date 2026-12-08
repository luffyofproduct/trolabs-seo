---
name: find-domains
description: Find available exact-match and partial-match domains for a set of keywords, ranked by search volume. Use when the user wants domain ideas for a niche, asks whether a keyword domain is free, or is scouting names for a new site.
---

# Find domains

## Goal

A shortlist of available domains that match real search queries, with the monthly search volume behind each.

## Inputs

- Seed keywords.
- TLDs. Default `com`; ask before adding others.
- Whether to expand. If the user gave an exact list to check, use `expand: false`.

## Steps

1. Volume lookups cost 1 Keywords Everywhere credit per uncached keyword. For a first look, or if the user only asks "is this taken", set `fetch_msv: false`: availability checks are free.
2. Call `find_domains`. Poll `get_job` (`app: emd-finder`) until done and page through the rows.
3. Keep rows where `available` is `available`. Treat `unknown` as unverified, not as available.
4. Rank by `msv`, then prefer `exact` over `partial` over `related` matches, and shorter names over longer ones.

## Output

A table: `domain` · `keyword` · `match` · `monthly searches` · `register link`. Put the user's own seeds first, then discovered keywords. Note how many candidates were checked and how many were taken.

For local-service niches, offer a second run with `local_only: true`.

## Don't

- Don't call a domain available without a row that says so.
- Don't register anything. Hand over the link.
