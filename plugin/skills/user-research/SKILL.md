---
name: user-research
description: Research what real users of a topic want, what stops them, and what sets them off, stack rank it, and map it to the questions our content must answer. Takes an entity, a keyword, or a group of them; searches Google, forums, Reddit, YouTube and short video; reads the pages, watches the videos and reads the comments; produces a stack rank of motivations, frictions and intrinsic nudges per user segment. Use when the user asks for user research, audience research, voice-of-customer, pain points, a stack rank of customer problems, "what questions do people have about X", or wants content questions validated before briefing.
---

# User research

## Goal

Three stack ranks, per user segment: their motivations, their frictions and their intrinsic nudges, each ordered by how much it matters to them next to everything else they are dealing with. Then a question map built on those ranks: the questions that, answered in our content, give validated value to the user. Every row traces back to something someone actually expressed, with the source to prove it.

Two voices are read and kept apart:

- **Creators**: authors of the pages and videos. What they chose to address tells you which needs they believe their audience has. This is reverse-engineered, so it is a hypothesis.
- **Audience**: commenters, thread posters, repliers. They state their own needs in their own words. This is direct evidence and outranks the creator voice.

## Inputs

- One or more entities or keywords that name a thing or a topic. Ask if none were given.
- Country and language. Default United States, English.
- Depth. Default: up to 10 keywords, 10 pages, 10 threads, 8 videos. Raise it only if the user asks.
- The project or site this is for, if any, so the questions can be judged for fit.

The skill carries no knowledge of any niche, site or audience. Everything domain-specific comes from these inputs and from the evidence found. If the conversation holds research from another topic, do not carry its segments or findings over.

## Tools

- **SerpApi MCP**, tool `search` (`params.engine`, plus that engine's query field) and tool `extract` (`params.url`) for reading a page. Each `search` call costs 1 search. Engine schemas are at the resource `serpapi://engines/<engine>`; read one before first using that engine.
  - `google` (`q`): organic results, `related_questions` (People Also Ask), `related_searches`.
  - `google_forums` (`q`): forum and Reddit threads.
  - `google_videos`, `google_short_videos` (`q`): video and short-video results across platforms.
  - `youtube`, `youtube_video`, `youtube_video_transcript`: fallback only, when Monid is not connected or its quota is spent. Say so when used.
- **Monid MCP** (`https://mcp.monid.ai/v1`): the reader for Reddit, TikTok and YouTube. Use it first for all three.
  - Free endpoints cover, per platform: Reddit search, subreddit posts, post, comments, user; TikTok search, video, comments, transcript; YouTube search, video, comments, transcript.
  - Find the endpoint with `monid_discover`, check its input and price with `monid_inspect`, then call `monid_run`. Discover and inspect cost nothing. The free endpoints are provider `sft`, paths `/free/<platform>/<action>`.
  - Free tier: 50 calls an hour and 200 a day across the three platforms, up to 50 comments per call. Count calls as you go.
  - Keep search queries to one to three words; longer ones often return nothing.
  - The free comment endpoints are shallow and do not page. Reddit: top comments down to two levels of replies, so long threads come back partial. TikTok: up to 20 top-level comments and no replies, only a reply count. Report how many comments were read against how many the thread has.
  - Full threads need paid endpoints (Reddit comments with five reply levels; replies under one TikTok or YouTube comment), priced in fractions of a cent. When a thread that matters is cut short, name the endpoint and the estimated cost and ask.
  - Pass `maxCost: 0` on every `monid_run` unless the user has approved a spend, and then pass the approved amount. If the free quota runs out or only a paid endpoint fits, stop and ask; never spend from the wallet unasked.
- **Keywords Everywhere MCP**. Costs one credit per keyword returned, so set `num` deliberately.
  - `get_related_keywords` (`keyword`, `num`): related keyword suggestions.
  - `get_pasf_keywords` (`keyword`, `num`): People Also Search For.
  - `get_keyword_data` (`kw` list of up to 100, `country`, `currency`): volume, CPC, competition and trend.
  - `get_credit_balance`: free; call it before a large lookup.
- **`agent-browser`** (CLI, with its own skill; read that first): for anything the APIs cannot read. Forum threads, review pages, Instagram, videos with no transcript, pages that block `extract`. Reddit and Quora block it; do not retry them there or try to get round the block.

Setup, once per machine: `SERPAPI_API_KEY`, `KEYWORDS_EVERYWHERE_API_KEY` and `MONID_API_KEY` set in the shell that starts Claude Code (a Monid server added without a key signs in through `/mcp` instead); `agent-browser` installed. If a tool answers "invalid API key", the shell that launched Claude Code predates the keys: reload the shell profile and start Claude Code again.

If a server is missing, say which one and what the run loses without it. Do not substitute a different search tool silently.

## Definitions

Use these meanings. Do not swap in looser ones.

### Motivation

The truth of what gets someone to consider a product or an action. It is constant and usually static. Establish whether it is present or absent from evidence; never assume it, which is the usual mistake.

To identify a motivation and rank it against the others:

- What is the job (the task, the thing to get done)?
- How important is the job?
- How urgent is the job?
- What else is more urgent or more important to this person?
- What are the benefits of action?
- What are the consequences of inaction?
- How good is the alternative?

### Friction

Whatever is stopping people from doing the thing. The aim is to reduce it.

To identify a friction and rank it against the others:

- Do I understand this?
- When do I need to make a decision?
- How complex is the decision?
- What is the cost of making the wrong decision?
- Do I understand what my very next action is?
- How difficult is it to initiate that action?
- How difficult do I think it is to complete that action?
- What else is going on in my life, in my work, in front of me?
- What do I stand to lose?
- How inconsistent is this with my expectations, habits or experiences?
- How much thought do I need to put into this before initiating action?

### Intrinsic nudge

Also called the struggling moment, trigger, prompt or awareness. A nudge that comes from within the person: a personal motivation, a habit, a self-imposed rule. It is the moment that makes them go looking now, as opposed to the motivation, which was there all along.

### Segments

The user in any domain is never one person, and segmenting is how you get to the core of what each group needs. Its purpose is focus: a good segmentation tells you which needs the content or product must meet and which trade-offs to make. A segment that would not change what you make is not worth drawing.

**A segment is a group of people who share a need, not a group who share a trait.** Ask what problem or job brings this person to the topic, and group people by the answer.

Traits are the wrong basis. The classic bad segmentation is a grid of them (teens, young adults and parents across regions; small, mid-size and large companies across sectors). A trait does not cause the need. Inside any one box the needs still differ widely: not all parents want the same thing, nor all teenagers, nor all small businesses. Traits describe who tends to turn up in a segment; they never define it.

Avoid these bases as far as you can:

- **Demographics**: age, gender, location, income, role, life stage, company size, sector.
- **Psychographics**: attitudes, values, personality or lifestyle types.
- **Composite personas**: an invented character ("Busy Aisha, 34") who bundles traits and needs that the evidence never showed together.
- **Adoption-lifecycle labels**: innovators, early adopters, early majority, laggards. They sort people by when they adopt, not by what they need.

Candidate dimensions, best first:

1. **Need**: the specific problem the person is trying to solve.
2. **Category of need**: the higher-level kind of problem, use case or solution wanted, when specific needs are too many or too thinly evidenced to stand alone.
3. **Distribution**: how these people can be reached, such as where they search, where they gather and who they ask. Use it to split or describe a need-based segment, not in place of one.

How to form them:

- Start from the canonical needs, not from the people. Group the motivations, frictions and nudges that travel together: voiced by the same speakers, in the same threads, for the same reason.
- Name each segment by its need, as "people who are trying to ..." or "people who cannot ...". If the natural name is a kind of person ("mothers", "students", "over-50s"), it is a trait; look for the need underneath, and expect that one trait hides several needs and one need spans several traits.
- Assign each piece of evidence by the need it expresses, not by who said it. One person can sit in more than one segment.
- Test each one: do its members share the top of their stack, and does that top differ from the other segments'? Two segments with the same top are one segment. A segment that would not change what we write gets merged.
- Keep the speaker's stated situation as a descriptor ("often said by people who ..."). It is useful colour and a clue to the need.
- Pick the two dimensions that best separate the needs you found, each with two or three categories, so the segments form a small matrix (2x2, 3x2 or 3x3). The usual pairing is the core need or job on one axis and either a category of need or distribution on the other. A segment is one cell. Prefer a few well-evidenced cells to many thin ones, and leave a cell empty when the evidence does not fill it.

**These are hypotheses.** A handful of pages, videos and threads is a narrow window on a market. Present every segment as a hypothesis, with the evidence behind it, how confident you are, and what would confirm or break it. Do not write as if the market has been mapped. Do not invent segments up front, and do not average across them.

### Stack rank

A stack rank gives each item a position in the user's own priority list, not a score for the item taken by itself. The idea comes from Customer Problem Stack Ranking (Shreyas Doshi): a problem can be real and still sit near the bottom of everything the person is carrying, and work aimed at a bottom-of-stack problem gets a tepid response however well it is done.

The trap to avoid is the focusing illusion: nothing is as important as it seems while you are talking about it. Every source in this research is already about the topic, so each one makes its own subject look urgent. To zoom out:

- Rank items against each other, never one at a time. The question is always "is this above or below that for this segment", using the motivation and friction questions above (importance, urgency, what else is more pressing, cost of inaction, cost of a wrong decision).
- Weight what people raise unprompted over what they say in reply to a creator's prompt. A comment that brings up a problem the video never mentioned is stronger evidence than agreement with the video's own hook.
- Record what the topic competes with in people's lives (work, exams, children, money, health) whenever they mention it. That is the rest of the stack.
- Breadth beats volume: an item voiced in many independent sources outranks one repeated many times in a single thread. Likes and upvotes show agreement and break ties. An independent source is one video's comment section, one thread, one review page or one search results page; fifty comments under one video count once. Count audience sources and creator sources separately, and say in the report what the count means.
- Rank per segment first. An overall rank is a summary of the segment ranks, never a replacement for them.

This is a rank inferred from what people said in public, not one they produced themselves. A true stack rank comes from asking the segment to order the list. Say so in the output, and hand over the statements in a form that could be put to real users.

## Steps

1. **Expand the keywords.** Call `get_related_keywords` and `get_pasf_keywords` on each input (default `num: 20`), then `get_keyword_data` on the combined list. Drop off-topic and near-duplicate keywords. Keep the top keywords by volume up to the depth limit, making sure every input entity is still represented. Before spending, tell the user how many keywords will be looked up.

2. **Discover sources.** State the planned number of SerpApi searches first; get agreement if it is over 50. For each kept keyword:
   - `google`: keep the organic URLs, and record every `related_questions` and `related_searches` entry as audience evidence.
   - `google_forums`: keep the threads.
   - Monid search on Reddit, YouTube and TikTok. `google_short_videos` adds Shorts and Reels.

   Then go where this topic's audience actually talks, which differs by domain: review sites and marketplaces for products, Q&A sites and niche forums for technical or professional topics, map and directory reviews for local services. Find them with `google` queries (a `site:` filter, or the keyword plus "reviews" or "forum"). Reviews count as audience voice.

   Deduplicate into one source list with: URL, platform, type (page, thread, video), the keyword that found it. Prefer sources with visible discussion (comment counts, reply counts) over ones with none, and trim to the depth limit. Show the list.

3. **Read creator content.**
   - Pages: `extract`. Fall back to `agent-browser` if blocked.
   - Videos: transcript first (Monid for YouTube and TikTok). Then watch in `agent-browser` when there is no transcript, or when the video shows more than it says (demos, on-screen text, before-and-after): play it, screenshot at intervals, read captions and on-screen text. Say which videos were watched and which were read from transcript only.

   For each source, note what the creator is addressing: the motivations they appeal to, the frictions they try to remove, the nudges they speak to ("if you've ever..."). Headings, hooks, the first 30 seconds and the promises in titles are the strongest signals.

4. **Read the audience.**
   - Reddit, YouTube, TikTok: the post and its comments from Monid, paging while they stay on-topic.
   - Other forums and review pages: open in `agent-browser` and read the post, comments and replies.

   For each comment worth keeping, record the quote, who seems to be speaking (the segment clues), the upvote or like count, whether it was unprompted or a reply to the creator's prompt, and anything the person says is competing for their time or attention.

5. **Extract.** Turn each piece of evidence into one or more items:
   `type` (motivation, friction, nudge) · `statement` in the user's terms · `situation` (what the speaker says about their own circumstances, if anything) · `voice` (creator, audience) · `quote` · `source URL` · `explicit` or `inferred`.

6. **Canonicalise.** Merge items that say the same thing in different words into one canonical motivation, friction or nudge. Keep the count of independent sources and the best quotes.

7. **Hypothesise segments.** Follow "Segments": group the canonical needs that travel together, name each group by its need, and assign the evidence by the need expressed. For each segment note its category of need, where its people were found and could be reached, the situations its speakers describe, and your confidence.

8. **Stack rank.** For each segment, order its motivations, its frictions and its nudges from top to bottom, following the rules under "Stack rank". Give each position a one-line reason that compares it with its neighbours. Items only creators raise go at the bottom, marked unvalidated. Leave a segment's list short when the evidence is thin; do not pad it from other segments. Then write the overall rank for each type.

9. **Map to questions.** Write the question each ranked item puts to our content, phrased as the user would ask it. One item can raise several questions; several items can share one. Mark each `asked` (someone asked it outright) or `implied` (inferred from a need). The question map follows the stack rank: a question inherits the position of the item it answers.

## Output

Deliver the report as a page, not as markdown. Where a tool for publishing Claude artifacts is available, publish it as an artifact (it starts private to the user) and give the link. Where there is none, write one self-contained HTML file. Either way, save the evidence items as a JSON file beside it. Ranked items read best as rows with the rank, the statement, a bar for the number of sources, the reason and a quote; keep tables for the question map and the source list.


1. **Summary**: three to five sentences on who the users are and what sits at the top of their stacks.
2. **Segment hypotheses**: `segment, named by its need` · `category of need` · `where they can be reached` · `who tends to be in it` (descriptors only) · `evidence` · `confidence, and what would confirm or break it`. Say plainly that these are hypotheses from a narrow sample.
   Show them as a two-axis matrix, drawn as a grid of equal boxes with thin borders:
   - **Each axis is one dimension.** Write the dimension's name as a small axis title: centred under the grid for the horizontal axis, and beside the grid, reading upwards, for the vertical one (for example "Core job to be done" across and "Distribution" down).
   - **Category labels sit outside the boxes**: one under each column and one to the left of each row, in plain larger text. Nothing but the cell's mark goes inside a box.
   - **Each box is one segment**, the meeting of its row and column. Put a large number in it. Number the cells from the segment you judge biggest to the smallest, 1 first, going by how widely its need was voiced. Say in the caption that the numbers are a size estimate from this sample.
   - **Leave a cell blank and lightly shaded** when no evidence of that combination was found. Do not put an X in it: in this style of matrix an X means "we will not target this", and which segments to target or skip is the user's decision, not the research's.
   - **Below the matrix, a numbered key**: for each numbered cell, the segment's name (its need), the top of its stack in a line or two, where its people can be reached, who tends to be in it, and its confidence.
   - Never build an axis from demographics, psychographics, personas or adoption stages. If only one usable dimension emerges, draw a single row and say that a second dimension was not supported by the evidence.
   - On a narrow screen keep the matrix as a matrix and let it scroll sideways; the key stacks beneath.
3. **Stack ranks, overall**: one ranked table each for motivations, frictions and intrinsic nudges.
   `rank` · `canonical statement` · `segments` · `why it sits here` · `voice` · `independent sources` · `best quote`.
4. **Stack ranks, per segment**: for each segment, its top motivations, frictions and nudges in order, with what the topic competes with for that segment.
5. **Question map**, in stack-rank order:
   `question` · `answers which item` · `segments` · `asked / implied` · `sources` · `related keyword and volume`.
6. **To validate**: the ranked statements rewritten as plain one-line options a real user could order, since this rank is inferred and not self-reported.
7. **Sources**: every URL read, with platform, how it was read (extract, transcript, watched, browser), and what was skipped or blocked.
8. **Spend**: SerpApi searches, keyword credits and Monid calls used.

Offer to run `keyword-map` or `serp-brief` on the top questions.

## Don't

- Don't assume a motivation. No evidence, no row.
- Don't present an inferred item as something a user said. Keep `explicit` and `inferred` apart, and `creator` and `audience` apart.
- Don't invent quotes, counts or volumes. Quote exactly, link the source, and leave a cell empty when there is no data.
- Don't blend segments into one average user.
- Don't define a segment by demographics, psychographics, a composite persona or an adoption-lifecycle label. Define it by the need, and keep traits as descriptors.
- Don't present segments as a map of the market. They are hypotheses from a few sources.
- Don't judge whether a need is already met, answered or covered by existing content. A handful of threads and pages cannot show what exists on the internet, so no "unanswered", "gap" or "nobody covers this" claims.
- Don't rate items one at a time. Rank them against each other.
- Don't bring in assumptions about the domain from memory or from another project. If the evidence doesn't show it, it isn't in the report.
- Don't count one thread's echo as many sources: several comments under one post are one source with several voices.
- Don't reuse creators' wording in the question map. The questions are for our own content.
- Don't post, comment, vote or log in anywhere. Read only.
