// Runs the Worker under Node for local testing, for machines where the
// Cloudflare runtime (`wrangler dev`) cannot run. Reads env from .dev.vars.
//   node dev/serve.mjs   →   http://localhost:8787/mcp
import { build } from "esbuild";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { Readable } from "node:stream";

const env = Object.fromEntries(
  readFileSync(new URL("../.dev.vars", import.meta.url), "utf8")
    .split("\n")
    .filter((line) => line.includes("=") && !line.startsWith("#"))
    .map((line) => [line.slice(0, line.indexOf("=")), line.slice(line.indexOf("=") + 1)]),
);
globalThis.__TROLABS_ENV = env;

const outfile = new URL("../.wrangler/dev-node.mjs", import.meta.url).pathname;
await build({
  entryPoints: [new URL("../src/index.ts", import.meta.url).pathname],
  bundle: true,
  format: "esm",
  platform: "node",
  outfile,
  logLevel: "warning",
  // Stand-in for the Workers-only module that exposes bindings.
  alias: { "cloudflare:workers": new URL("./cloudflare-workers-stub.mjs", import.meta.url).pathname },
});
const worker = (await import(outfile)).default;

const port = Number(process.env.PORT ?? 8787);
createServer(async (req, res) => {
  const hasBody = req.method !== "GET" && req.method !== "HEAD";
  const request = new Request(`http://${req.headers.host}${req.url}`, {
    method: req.method,
    headers: req.headers,
    body: hasBody ? Readable.toWeb(req) : undefined,
    duplex: "half",
  });
  const response = await worker.fetch(request, env, { waitUntil() {}, passThroughOnException() {} });
  res.writeHead(response.status, Object.fromEntries(response.headers));
  if (response.body) Readable.fromWeb(response.body).pipe(res);
  else res.end();
}).listen(port, () => console.log(`TroLabsSEO gateway (Node dev) on http://localhost:${port}/mcp`));
