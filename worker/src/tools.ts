import { McpServer } from "@modelcontextprotocol/server";
import { z } from "zod";
import { APPS, JOB_APPS, type JobApp, jobState, json, request, serpScoreTool } from "./backend";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

// Every tool returns JSON as text; a thrown error becomes an isError result so
// the calling model sees the message and can decide what to do next.
async function run(fn: () => Promise<unknown>) {
  try {
    return { content: [{ type: "text" as const, text: JSON.stringify(await fn()) }] };
  } catch (e) {
    const error = e instanceof Error ? e.message : String(e);
    return { content: [{ type: "text" as const, text: JSON.stringify({ error }) }], isError: true };
  }
}

const jobApp = z.enum(JOB_APPS).describe("The app that issued the job_id");
const gl = z.string().default("us").describe("Country code, e.g. us, gb, sa");
const hl = z.string().default("en").describe("Language code, e.g. en, ar");
const mode = z
  .enum(["simple", "recursive"])
  .default("simple")
  .describe("simple = a-z/0-9 expansion; recursive = also re-expands the first results (much larger)");

export function createServer(): McpServer {
  const server = new McpServer({ name: "TroLabsSEO", version: "0.1.0" });

  // ---- Account -----------------------------------------------------------

  server.registerTool(
    "check_status",
    {
      description:
        "Check that each TroLabsSEO backend app is reachable. Free: spends no API credits. " +
        "Run this first if another tool reports an app as unreachable.",
    },
    () =>
      run(async () => {
        const probes: Record<(typeof APPS)[number], () => Promise<Response>> = {
          "serp-score": () => request("serp-score", "/mcp", { jsonrpc: "2.0", id: 1, method: "ping" }),
          "keyword-research": () => request("keyword-research", "/api/discover/estimate?topics=ping"),
          "emd-finder": () => request("emd-finder", "/api/ke/credits"),
        };
        const entries = await Promise.all(
          APPS.map(async (app) => {
            try {
              const res = await probes[app]();
              return [app, res.ok ? "up" : `error (HTTP ${res.status})`] as const;
            } catch (e) {
              return [app, e instanceof Error ? e.message : "unreachable"] as const;
            }
          }),
        );
        return Object.fromEntries(entries);
      }),
  );

  server.registerTool(
    "get_credits",
    {
      description:
        "Remaining balance on the paid data APIs: SerpAPI searches and Keywords Everywhere credits. " +
        "Free. Check before a large clustering or domain-finding job.",
    },
    () =>
      run(async () => {
        // SerpAPI's account payload includes the API key and account email, so
        // pass through only the usage fields.
        const usageFields = [
          "plan_name",
          "searches_per_month",
          "total_searches_left",
          "this_month_usage",
          "this_hour_searches",
          "account_rate_limit_per_hour",
        ];
        const [serpapi, keywordsEverywhere] = await Promise.allSettled([
          json<Record<string, unknown>>("keyword-research", "/api/serpapi/account").then((account) =>
            Object.fromEntries(usageFields.map((field) => [field, account[field]])),
          ),
          json("emd-finder", "/api/ke/credits"),
        ]);
        const settled = (r: PromiseSettledResult<unknown>) =>
          r.status === "fulfilled" ? r.value : { error: String(r.reason?.message ?? r.reason) };
        return { serpapi: settled(serpapi), keywords_everywhere: settled(keywordsEverywhere) };
      }),
  );

  // ---- serp-score --------------------------------------------------------

  server.registerTool(
    "get_serp_signals",
    {
      description:
        "Analyze the live Google SERP for a keyword and return what the ranking pages have in common: " +
        "topic_intelligence, consensus_topics, must_cover_entities, gap_entities, top_passages, " +
        "ranked_urls with per-page scores, word-count and similarity targets, and the AI Overview. " +
        "Use it to plan or brief a page. Costs 1 SerpAPI search. Takes 20-60 seconds.",
      inputSchema: {
        keyword: z.string().describe("Search keyword to analyze"),
        top_n: z.number().int().min(3).max(20).default(10).describe("How many ranking pages to score"),
        location: z.string().optional().describe("Google location bias, e.g. 'United States'"),
      },
    },
    (args) => run(() => serpScoreTool("get_serp_signals", args)),
  );

  server.registerTool(
    "score_content",
    {
      description:
        "Score a draft or a live URL against a keyword: semantic similarity, entity richness, " +
        "word count and top entities. Pass content OR url. Use it to check a draft against the " +
        "targets from get_serp_signals. Takes 5-15 seconds.",
      inputSchema: {
        keyword: z.string().describe("Search keyword the content targets"),
        content: z.string().optional().describe("Pasted text to score"),
        url: z.string().url().optional().describe("URL to fetch and score"),
      },
    },
    (args) => run(() => serpScoreTool("score_content", args)),
  );

  // ---- keyword-research --------------------------------------------------

  server.registerTool(
    "estimate_keyword_discovery",
    {
      description:
        "Estimate how many Google Suggest requests a discover_keywords run will make. Free and instant. " +
        "Use before recursive mode, which can run into thousands of requests.",
      inputSchema: {
        topics: z.array(z.string()).min(1).describe("Seed topics"),
        mode,
        max_recursive_seeds: z.number().int().min(1).default(50),
      },
    },
    ({ topics, mode, max_recursive_seeds }) =>
      run(() => {
        const query = new URLSearchParams({
          topics: topics.join("\n"),
          mode,
          max_recursive_seeds: String(max_recursive_seeds),
        });
        return json("keyword-research", `/api/discover/estimate?${query}`);
      }),
  );

  server.registerTool(
    "discover_keywords",
    {
      description:
        "Start a keyword discovery job: expands seed topics into real search queries by scraping " +
        "Google Suggest. Free (no API credits). Returns a job_id; poll it with get_job " +
        "(app: keyword-research). Simple mode takes about a minute per topic.",
      inputSchema: {
        topics: z.array(z.string()).min(1).describe("Seed topics, plain phrases without wildcards"),
        gl,
        hl,
        mode,
        max_recursive_seeds: z.number().int().min(1).default(50).describe("Recursive mode only"),
      },
    },
    (args) => run(() => json("keyword-research", "/api/discover/start", args)),
  );

  server.registerTool(
    "cluster_keywords",
    {
      description:
        "Start a clustering job: groups keywords that share ranking URLs, so each cluster is one page " +
        "to build. Costs 1 SerpAPI search per keyword, so check get_credits first on big lists. " +
        "Returns a job_id; poll it with get_job (app: keyword-research).",
      inputSchema: {
        keywords: z.array(z.string()).min(2).describe("Keywords to cluster"),
        gl,
        hl,
        device: z.enum(["mobile", "desktop"]).default("mobile"),
        location: z.string().default("United States"),
        max_organic_urls: z.number().int().min(1).max(20).default(10).describe("SERP depth compared"),
        common_urls: z.number().int().min(1).default(2).describe("Shared URLs needed to join a cluster"),
      },
    },
    ({ keywords, ...rest }) =>
      run(() =>
        json("keyword-research", "/api/cluster/start", {
          ...rest,
          keywords: keywords.map((keyword) => ({ keyword })),
        }),
      ),
  );

  server.registerTool(
    "cluster_serps",
    {
      description:
        "Start a clustering job over SERPs the caller already has: groups keywords that share ranking " +
        "URLs, with the same method as cluster_keywords. Free (no SerpAPI searches). Returns a job_id; " +
        "poll it with get_job (app: keyword-research).",
      inputSchema: {
        serps: z
          .array(z.object({ keyword: z.string(), urls: z.array(z.string()).describe("Organic URLs in ranking order") }))
          .min(2)
          .describe("One entry per keyword"),
        max_organic_urls: z.number().int().min(1).max(20).default(10).describe("SERP depth compared"),
        common_urls: z.number().int().min(1).default(2).describe("Shared URLs needed to join a cluster"),
      },
    },
    (args) => run(() => json("keyword-research", "/api/cluster/from-serps/start", args)),
  );

  // ---- emd-finder --------------------------------------------------------

  server.registerTool(
    "find_domains",
    {
      description:
        "Start an exact/partial-match domain search: turns keywords into domain candidates, checks " +
        "availability, and attaches monthly search volume. Volume costs 1 Keywords Everywhere credit " +
        "per uncached keyword (set fetch_msv false to skip it); availability checks are free. " +
        "Returns a job_id; poll it with get_job (app: emd-finder).",
      inputSchema: {
        topics: z.array(z.string()).min(1).describe("Seed keywords"),
        tlds: z.array(z.string()).min(1).default(["com"]).describe("TLDs without the dot"),
        expand: z
          .boolean()
          .default(true)
          .describe("true = discover related keywords first; false = check only the exact seeds"),
        fetch_msv: z.boolean().default(true).describe("Attach monthly search volume (paid)"),
        max_keywords: z.number().int().min(1).default(200).describe("Keep the top N keywords by volume"),
        exclude_informational: z.boolean().default(true).describe("Drop how-to and question keywords"),
        local_only: z.boolean().default(false).describe("Keep only keywords with a city, state or 'near me'"),
        gl,
        hl,
        mode,
      },
    },
    (args) => run(() => json("emd-finder", "/api/find/start", args)),
  );

  server.registerTool(
    "list_domain_searches",
    {
      description: "List past find_domains runs, newest first, with their job_id and result counts. Free.",
    },
    () => run(() => json("emd-finder", "/api/history")),
  );

  // ---- Jobs --------------------------------------------------------------

  server.registerTool(
    "get_job",
    {
      description:
        "Get the state of a job started by discover_keywords, cluster_keywords or find_domains. " +
        "Waits up to wait_seconds for it to finish, then returns status running, done (with a page " +
        "of result rows and the total count), failed or not_found. Call again while it is running; " +
        "use offset to page through large results.",
      inputSchema: {
        app: jobApp,
        job_id: z.string(),
        wait_seconds: z.number().int().min(0).max(50).default(25),
        offset: z.number().int().min(0).default(0),
        limit: z.number().int().min(1).max(500).default(100),
      },
    },
    ({ app, job_id, wait_seconds, offset, limit }) =>
      run(async () => {
        const deadline = Date.now() + wait_seconds * 1000;
        let state = await jobState(app, job_id);
        while (state.status === "running" && Date.now() < deadline) {
          await sleep(2000);
          state = await jobState(app, job_id);
        }
        if (state.status !== "done") return state;
        const rows = state.rows.slice(offset, offset + limit);
        return { status: "done", total: state.rows.length, offset, returned: rows.length, rows };
      }),
  );

  server.registerTool(
    "cancel_job",
    {
      description: "Ask a running job to stop. Credits already spent are not refunded.",
      inputSchema: { app: jobApp, job_id: z.string() },
    },
    ({ app, job_id }: { app: JobApp; job_id: string }) =>
      run(() => json(app, `/api/jobs/${encodeURIComponent(job_id)}/cancel`, {})),
  );

  return server;
}
