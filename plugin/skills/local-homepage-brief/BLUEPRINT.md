# Local lead-gen homepage model

Reverse-engineered from 41 live homepages of one local lead-gen network (cabinets, concrete, drywall, gates, ADUs, roofing, flooring, windows, painting, railings, moulding, skylights; mostly Southern California). It combines two analyses: a parse of the live pages (headings, copy, word counts, buttons, forms, schema) and an editorial synthesis of the same corpus. Counts like "39/41" are measured; word budgets marked *editorial* are planning targets.

What to take from it: the component order, what each component answers, and the copy shapes. What not to take: any claim. The corpus reuses one license number across unrelated trades and carries stats and reviews that look like filler.

## Page order

Header and footer aren't briefed (they come from brand.md: name, address and phone, nav, license line, hours).

| # | Component | Vector IDs | In the corpus | Page role |
|---|---|---|---|---|
| 1 | `home-hero` | 1–9 | 41/41 | Macro: who, where, why trust them, quote form |
| 2 | `home-trust` | 10–19 | most v2 pages | Macro: 3 short differentiators |
| 3 | `home-intro` | 20–29 | some | Macro: the company in its city (optional) |
| 4 | `home-projects` | 30–39 | 25/41 (13 with price cards) | Macro: proof by real jobs |
| 5 | `home-services` | 40–59 | 39/41 | Macro: what they do, linked to service pages |
| 6 | `home-commercial` | 60–69 | 28/41 | Macro: commercial or industry use cases |
| 7 | `home-problems` | 70–79 | 11/41 | Macro: symptoms → fixes |
| 8 | `home-types` | 80–89 | 29/41 | Macro: materials, types, styles |
| 9 | `home-why` | 90–99 | 20/41 | Macro: why this contractor |
| 10 | `home-process` | 100–109 | 24/41 | Macro: what happens after you call |
| 11 | `home-pricing` | 110–119 | 22/41 | Macro: cost, and regulation where it matters |
| 12 | `home-reviews` | 120–129 | ~30/41 | Proof (pasted, never written) |
| 13 | `home-areas` | 130–139 | 6/41 | Micro: where they work |
| 14 | `home-cta` | 140–149 | 9/41 | Conversion band |
| 15 | `home-faq` | 150–179 | 39/41 | Micro: remaining questions and objections |

Two template generations exist. **v1**: H1, one positioning line, 2 paragraphs (120–170 words), phone button, form. **v2** (newer, the default here): a stat strip with pipes under the H1, 4 proof pillars, project cards with price and turnaround. Use v1's hero only when the business has too few verified figures for 4 pillars.

## Trade emphasis

H = carries weight, M = include if research places items there, L = usually drop. *Editorial.*

| Component | Repair-led (drywall, roofing, windows, gates repair) | Custom fabrication (cabinets, countertops, railings, moulding) | Build and regulated (ADU, custom homes) | Commercial-heavy (commercial concrete, roofing) |
|---|---|---|---|---|
| problems | H | M | L | M |
| types | H | H | M | H |
| commercial | M | H | M | H |
| process | H | H | H | H |
| pricing | H | H | H | H |
| regulation vector (in pricing) | M | L | H | H |
| projects | M | H | H | H |
| areas | M | M | H | M |

## Word budgets

Measured ranges from the corpus where available, *editorial* targets otherwise. Full page of all components: about 2,300–4,800 words; plan around 3,500 and drop what the research doesn't support.

| Component | H3s | Words | Target |
|---|---|---|---|
| home-hero | 4 pillars | v2 200–250 · v1 120–170 | 220 |
| home-trust | 3 tiles | 50–80 | 60 |
| home-intro | 0–2 | 100–250 | 180 |
| home-projects | 3 cards | 70–90 each | 240 |
| home-services | 4–10 | 40–90 each | 500 |
| home-commercial | 3–6 | 40–80 each | 300 |
| home-problems | 3–8 | 40–100 each | 350 |
| home-types | 3–10 | 25–45 each | 300 |
| home-why | 3–6 | 25–40 each | 180 |
| home-process | 4–7 | 25–60 each | 300 |
| home-pricing | 2–5 groups | 150–350 | 250 |
| home-areas | 0–2 | 80–200 | 140 |
| home-cta | 0 | 40–100 | 60 |
| home-faq | 5–15 Q | 20–50 per answer | 400 |

## Writing a contextual structure

The structure is the writer's instruction for what to say, not a description of the topic. Model every cell on this shape (a non-local example):

> "The best way to memorize vocabulary in a new language is X." Then describe the different popular methods people commonly use. Mention flashcards, spaced repetition, the keyword mnemonic method and reading in context. Briefly explain how to use each one. Mention for each method what kind of person succeeds with it, so the reader knows which is best for them.

So each cell has: the opening (quoted when it has a set shape), what to cover in order with the entities named, the format, who the reader is when it matters, the length, and where the facts come from. Order attributes as the pipeline does: unique to this business first, then root (what every {trade} job has), then rare.

Copy shapes that run through the whole corpus, to build into structures:

- **Paragraph formula** *(editorial)*: entity or service → its attributes or requirements → method or solution → local or customer context → practical benefit.
- **A number in the claim**: experienced → years, trusted → customer count, reliable → on-time rate, affordable → unit price, fast → duration, durable → lifespan, quality → specification. Only figures from brand.md.
- **Entity-attribute-value** instead of quality words: "reinforced concrete rated at 4,000 PSI for vehicle traffic", not "high-quality concrete". Values must be real for this business or general trade facts the writer can stand behind.
- **Named entities**: product brands, standards and code sections (ASTM, ADA, UL 325, CBC, Title 24), the city's building department, neighborhoods, streets, landmarks, techniques. Only ones that are true for this business and place.
- **First-person commercial verbs**: we provide (availability), we specialize in, our team uses (method), our crew installs (execution), we recommend (decision help), whether you need (breadth).
- **Risk reversal**: free consultation, fixed itemized quote, payment schedule, warranty and callback rate, permits handled.
- **Local anchors**: one per paragraph at most, in services, projects, problems (climate, soil, housing stock), process (codes) and FAQ.

---

## `home-hero` (1–9)

Answers: who is this, are they local, can I trust them, what will it cost me, how do I get a quote. The H1, title and meta come from the matrix row.

| ID | Contextual Vector | Hierarchy | Contextual Structure | Connection |
|---|---|---|---|---|
| 1 | Why {city} property owners hire {brand} | Subheadline (under H1) | One line of 12–20 words: three proof points separated by " \| ": how long they have served {city}, a verified project count, and a license class or certification. Take every figure from brand.md; if one is missing use the next verified proof point, never a made-up one. | |
| 2 | {Top friction #1, as a pillar}: default "What does a {trade} job cost with {brand}?" | H3 pillar · 1 of 4 | Header of 3–9 words that leads with the answer, e.g. "$X to $Y, {differentiator}". Then 40–75 words: the typical range for the main service, the payment schedule (deposit, on delivery, after sign-off) and why the price holds (no material markup, fixed quote). One local anchor. Only prices and terms from brand.md. | |
| 3 | {Top friction #2}: default "How fast can {brand} start and finish?" | H3 pillar · 2 of 4 | Header of 3–9 words with a time in it ("One Room in 2 Days, a Whole Home in 5"). Then 40–75 words: typical duration for a small and a large job, emergency response time if the business offers one, and what keeps jobs on schedule (stocked parts, own crew, own shop). | |
| 4 | {Top friction #3}: default "Who does the work, and are they licensed?" | H3 pillar · 3 of 4 | Header of 3–9 words naming the crew or license ("C-6 Licensed, In-House Crew"). Then 40–75 words: license class and board, crew size and roles, the method or equipment that sets the work apart, and that permits are pulled with {city_dept} before work starts. | |
| 5 | {Top friction #4}: default "What happens if something goes wrong later?" | H3 pillar · 4 of 4 | Header of 3–9 words with the warranty length. Then 40–75 words: what the warranty covers, how fast callbacks are handled, and the callback rate if brand.md gives one. | |
| 6 | Phone CTA | Button | Fixed wording: `Talk to a {trade} expert`. | |
| 7 | Quote form heading | Form heading | Fixed wording: `Get a FREE {trade} quote`. Form fields: name, email, phone, "What {trade} service do you need?". | |

v1 variant (few verified figures): replace 2–5 with vector 8, "What {brand} does in {city}", hierarchy `Hero body`, structure: two paragraphs, 120–170 words in total. Paragraph 1 names the business, its services in rank order and the property types it serves in {city} and {region}. Paragraph 2 covers its experience, the methods and materials it uses, and the local conditions it knows (climate, housing stock, codes).

## `home-trust` (10–19)

Answers: in one glance, what's different about them. The corpus calls it "The {brand} advantage / difference".

| ID | Contextual Vector | Hierarchy | Contextual Structure |
|---|---|---|---|
| 10 | The {brand} difference | Eyebrow + subhead | Eyebrow "The {brand} difference", then a subhead of 5–9 words stating the benefit for {city} homes and businesses. |
| 11–13 | {Differentiator}: one per tile | Tile · 1–3 | A 2–3-word title (a benefit, e.g. "Free on-site visits") and one 12–17-word sentence that says what the customer gets. Pick the three differentiators the research ranks highest that the pillars didn't already cover. No repeated figures from the hero. |

## `home-intro` (20–29), optional

Use when the research shows people want to know who's behind the business (a founder, a family firm) or when the hero is v2 and the page lacks a plain description. Skip it if it would repeat the hero.

| ID | Contextual Vector | Hierarchy | Contextual Structure |
|---|---|---|---|
| 20 | Your local {trade} contractor in {city} | H2 · 1 | 100–250 words in three short paragraphs: (1) who they are, founding year, services; (2) their record in {city}: project count, property types, neighborhoods; (3) how they work: craftsmanship, communication, what they won't do. A founder story can replace (1) when brand.md has one. Don't repeat the hero's figures. |

## `home-projects` (30–39)

Answers: have they done a job like mine, and what did it cost? Only real projects from the user. With none, drop the component.

| ID | Contextual Vector | Hierarchy | Contextual Structure |
|---|---|---|---|
| 30 | {brand} recent projects in {city} | H2 · 1 | One line introducing the work, then the three cards. "See all projects" links to the gallery. |
| 31–33 | {Job type}: one card per project | Card label (tab) · 1–3 | 70–90 words: (1) the property and a local landmark, (2) the problem the owners had, in their terms, (3) what the crew built, naming materials, finishes and brands, (4) the permit, if one was pulled, (5) a one-line result. Then two labelled lines: "Turnaround time: …" and "Final price: …", from the project record. Choose projects that match the top-ranked segments' jobs. |

## `home-services` (40–59)

Answers: do they do what I need. One H3 per service, in the order of the research rank (then keyword volume), each linking to its service page.

| ID | Contextual Vector | Hierarchy | Contextual Structure | Connection |
|---|---|---|---|---|
| 40 | {Residential / custom} {trade} services in {city} | H2 · 1 | One or two sentences: the range of services and the property types served. | |
| 41–50 | {Service}: one per service | H3 · 1–10 | Two paragraphs of 20–45 words. Paragraph 1 opens with the problem this service prevents, in the customer's words from the research: "To prevent {failure they fear}, our {role} {does the service} to {spec}." Paragraph 2 lists the specifics (materials, brands, code or standard) and names 2–3 neighborhoods or nearby cities where it fits. End the component with a button whose label is an action ("Start your {service} project"). | service page URL, or `hold: service page for {service} not built yet` |

## `home-commercial` (60–69)

Answers: do they work for businesses like mine, and will they disrupt my operations?

| ID | Contextual Vector | Hierarchy | Contextual Structure | Connection |
|---|---|---|---|---|
| 60 | Commercial {trade} services across {region} | H2 · 1 | One or two sentences on the commercial properties served and how work is scheduled around business hours. | |
| 61–66 | {Industry or commercial service} | H3 · 1–6 | Two paragraphs of 20–40 words. Open with the share of the business's work in this industry if brand.md gives one. Cover what that industry needs (durability, sanitation, ADA or Title 24 compliance, high cycles), the specification that meets it, and the operations promise (after-hours work, phased jobs, emergency response). | commercial service page, if any |

## `home-problems` (70–79)

Answers: what's wrong with my {thing} and can they fix it. It's the component for nudges: people arrive with a symptom, not a service name.

| ID | Contextual Vector | Hierarchy | Contextual Structure | Connection |
|---|---|---|---|---|
| 70 | What {trade} problems do we fix in {city}? (or "The {N} most common {X} failures in {city}") | H2 · 1 | One sentence that tells the reader to find their symptom below. | |
| 71–78 | {Symptom, in the customer's words} | H3 · 1–8 | 40–100 words: symptom → likely cause → what happens if it's left → how the crew fixes it (method, materials) → how it performs after. Mention local causes the research or trade facts support (soil, salt air, sun, older housing stock). Assume the reader doesn't know the trade's terms; name the term once and explain it. | repair service page |

## `home-types` (80–89)

Answers: which material, type or style is right for me. Use when the research shows a decision friction.

| ID | Contextual Vector | Hierarchy | Contextual Structure |
|---|---|---|---|
| 80 | Types of {product} we install in {city} (or "Popular {product} styles in {region}") | H2 · 1 | One sentence on how to choose. |
| 81–89 | {Type or material} | H3 · 1–9 | 25–45 words: "Known for {defining feature}, {type} {benefit}." Then where it suits best (rooms, uses, climate), one limitation, and "we recommend it when …". For materials, add a pros/cons pair. |

## `home-why` (90–99)

Answers: why them and not another contractor. Every claim needs evidence.

| ID | Contextual Vector | Hierarchy | Contextual Structure |
|---|---|---|---|
| 90 | Why choose {brand}? | H2 · 1 | No body, or one line. |
| 91–96 | We {verb} {benefit} | H3 · 1–6 | 25–40 words: claim → the evidence (a verified figure or a concrete practice) → how it works day to day → what the customer gets. Pick the differentiators that answer ranked trust frictions; skip any the hero and trust strip already made. No superlatives without a source. |

## `home-process` (100–109)

Answers: what happens after I call, and what will I have to do.

| ID | Contextual Vector | Hierarchy | Contextual Structure |
|---|---|---|---|
| 100 | How the {trade} process works with {brand} (or "What to expect when you hire us") | H2 · 1 | One sentence that says how many steps and how long the whole job takes. |
| 101–107 | Step {n}: {name} | H3 · 1–7 | 25–60 words per step: who does it (named role), what they do, the tools or methods, and why the step matters to the customer. Default steps: free on-site consultation; design, renderings or engineering; fixed-price itemized proposal with the payment schedule; permits with {city_dept}; fabrication or site prep; installation; inspection, walkthrough and cleanup. Use the trade's real steps, not generic project management. Put the step that answers the top-ranked process friction (cleanup, permits, timeline) in plain view. |

## `home-pricing` (110–119)

Answers: what will it cost, and am I allowed to do it.

| ID | Contextual Vector | Hierarchy | Contextual Structure |
|---|---|---|---|
| 110 | How much does {trade} cost in {city}? | H2 · 1 | Open with "Most {main service} in {city} costs $X to $Y per {unit}." when brand.md gives a range. Then 15–25 words on the cost drivers, and "Browse the ranges below and request a free itemized quote." Without verified ranges, explain the cost drivers and units with no figures, and say the quote is free. |
| 111–114 | {Service category} prices | H3 · 1–4 | A list, one line per item: "{Item} — $X to $Y {per unit} installed". Include common add-ons. Only items and ranges from the price sheet. |
| 115 | Do I need a permit for {service} in {city}? | H3 · 5 (build and regulated trades) | "Yes / Usually / No, …" first, then the authority ({city_dept}), what triggers a permit, any exceptions, and that the business handles the application. Facts only from an authoritative source the user or research gives. |

## `home-reviews` (120–129)

Not briefed for writing. Reviews are pasted verbatim from real sources (Google, Yelp) with the reviewer's name and city. List the component in `sections_copy_needed_json` only if the app's page builder needs the slot, with no vectors. If the research found a trust friction about fake reviews, add a FAQ vector on where to read verified reviews.

## `home-areas` (130–139)

Answers: do they come to me.

| ID | Contextual Vector | Hierarchy | Contextual Structure |
|---|---|---|---|
| 130 | Serving {city} and {region} | H2 · 1 | 80–200 words: the primary city, then neighborhoods, then nearby cities grouped by region ("North {region}: …"), and the response time or availability for each band. Tie it back to the macro context in the first sentence (the contextual bridge). |

## `home-cta` (140–149)

| ID | Contextual Vector | Hierarchy | Contextual Structure |
|---|---|---|---|
| 140 | Ready to start your {trade} project in {city}? | H2 · 1 | 40–100 words: the customer's objective (the top motivation, in their words) → the expertise that gets it → what the first call or visit covers → the free estimate → the phone number. Open with the top nudge when one exists ("If your gate is stuck open tonight, …"). |

## `home-faq` (150–179)

Answers: everything still in the way. Up to 15 questions; the question map's top-ranked **asked** questions first, then the defaults below for any the research didn't cover. Each question is a vector in the FAQ slot.

| ID | Contextual Vector | Hierarchy | Contextual Structure |
|---|---|---|---|
| 150 | Section heading: {trade} FAQs | H2 · 1 | No body. |
| 151–165 | {Question from the question map, in the user's words} | FAQ · 1–15 | Answer first: "Yes." / "No." or the question restated as a statement ("{Service} in {city} usually takes …"). Then the concrete fact or range, what changes it, and what the business recommends. 20–50 words. Prices, code rules and service areas as short lists. |

Default FAQ questions (use the ones the research leaves uncovered): how much {service} costs in {city}; how long it takes; whether a permit is needed with {city_dept}; whether {brand} is licensed and insured; the best material for {city}'s climate; repair or replace; the warranty; whether they work on commercial properties; which areas they serve; how to get a quote.

---

## Worked example (shape only)

Focus keyword "gate repair Burbank", repair-led. Research (invented for the example): segment 1 "people whose automatic gate stopped working", top friction "don't know if it's the motor or something cheap", top nudge "gate stuck open overnight". Facts marked as from brand.md are assumed supplied.

| Vector_ID | Component | Contextual Vector | Contextual Hierarchy | Contextual Structure | Contextual Connection |
|---|---|---|---|---|---|
| 3 | home-hero | How fast can someone fix my gate? | H3 pillar · 1 of 4 | Header of 3–9 words with the response time from brand.md ("24/7 Repairs, 2-Hour Response"). Then 40–75 words: when a technician arrives after a call, the share of emergency repairs finished the same visit (brand.md), and that common parts ride on every truck. Name one Burbank neighborhood. | |
| 71 | home-problems | Gate opens, then reverses on its own | H3 · 1 of 3 | Open with "That's almost always the safety sensors, not the motor." Then 40–80 words: what knocks photo eyes out of line (vibration, ground movement, a bumped post), why replacing the motor won't fix it, and how the technician cleans and realigns them in one visit. Assume the reader can't tell a sensor from an operator. | https://example.com/electric-gate-repair |
| 152 | home-faq | Is it the motor or something cheaper? | FAQ · 2 | "Most of the time it's something cheaper." Then the common cheaper causes in order (sensors, control board, wiring, remote or receiver) and the repair price ranges from the price sheet. Recommend a diagnostic visit before buying a motor. 30–50 words. | |
