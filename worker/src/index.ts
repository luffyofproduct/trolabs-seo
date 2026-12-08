import { timingSafeEqual } from "node:crypto";
import { createMcpHandler } from "agents/mcp/server";
import { createServer } from "./tools";

const handler = createMcpHandler(createServer);

// Single-user auth: the caller must present the shared MCP_TOKEN as a Bearer token.
function authorized(request: Request, token: string): boolean {
  const encoder = new TextEncoder();
  const given = encoder.encode(request.headers.get("authorization") ?? "");
  const expected = encoder.encode(`Bearer ${token}`);
  return given.byteLength === expected.byteLength && timingSafeEqual(given, expected);
}

export default {
  fetch(request, env, ctx) {
    if (new URL(request.url).pathname !== "/mcp") {
      return new Response("TroLabsSEO MCP gateway. The MCP endpoint is /mcp.\n");
    }
    // Fail closed: without a configured token nobody gets in.
    if (!env.MCP_TOKEN || !authorized(request, env.MCP_TOKEN)) {
      return new Response("Unauthorized\n", { status: 401, headers: { "WWW-Authenticate": "Bearer" } });
    }
    return handler(request, env, ctx);
  },
} satisfies ExportedHandler<Env>;
