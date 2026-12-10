import { NextRequest } from "next/server";

export const runtime = "nodejs";
export const maxDuration = 15;
export const dynamic = "force-dynamic";

const id = "[0-9a-f-]{36}";
const routePolicy: Record<string, RegExp> = {
  GET: new RegExp(`^(session|conversations|jobs/${id}|conversations/${id}(?:/handoff\\.txt)?)$`),
  POST: /^(session|session\/reset|conversations)$/,
  PATCH: new RegExp(`^conversations/${id}/actions$`),
};
const limit = 12 * 1024;

function failure(status: number, code: string, message: string) {
  return Response.json({ code, message }, { status, headers: { "Cache-Control": "no-store" } });
}

async function boundedBody(request: NextRequest): Promise<ArrayBuffer | undefined> {
  if (!request.body) return;
  const reader = request.body.getReader();
  const bytes = new Uint8Array(limit);
  let offset = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return bytes.slice(0, offset).buffer;
      if (offset + value.byteLength > limit) {
        await reader.cancel();
        throw new RangeError("Demo input exceeded limit");
      }
      bytes.set(value, offset);
      offset += value.byteLength;
    }
  } finally {
    reader.releaseLock();
  }
}

async function forward(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const path = (await context.params).path.join("/");
  const method = request.method;
  if (!routePolicy[method]?.test(path)) return failure(404, "NOT_FOUND", "This demo route is unavailable.");
  const backend = process.env.WORKSPACE_API_URL;
  const key = process.env.WORKSPACE_BROKER_SECRET;
  if (!backend || !key || key.length < 32) {
    return failure(503, "RETRY_LATER", "The demo desk is temporarily unavailable. You can use a saved example.");
  }
  if (method !== "GET") {
    const origin = request.headers.get("origin");
    const expected = process.env.WORKSPACE_ALLOWED_ORIGIN || request.nextUrl.origin;
    if (origin !== expected) return failure(403, "INVALID_ORIGIN", "Open this demo from the GaadiDesk site.");
    if (!request.headers.get("content-type")?.startsWith("application/json")) {
      return failure(415, "INVALID_INPUT", "Use a JSON request.");
    }
  }
  const headers = new Headers({ "X-Gaadidesk-Broker": key });
  const cookie = request.cookies.get("gaadidesk_session")?.value;
  if (cookie && /^[0-9a-f-]{36}\.[0-9a-f]{64}$/.test(cookie)) headers.set("Cookie", `gaadidesk_session=${cookie}`);
  const ip = process.env.VERCEL === "1" ? request.headers.get("x-vercel-forwarded-for") : null;
  headers.set("X-Gaadidesk-Visitor", ip?.slice(0, 128) ?? "local");
  for (const name of ["Content-Type", "If-Match", "Idempotency-Key"]) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  let body: ArrayBuffer | undefined;
  if (method !== "GET") {
    try {
      body = await boundedBody(request);
    } catch {
      return failure(413, "INPUT_LIMIT", "Use a smaller demo message.");
    }
  }
  try {
    const target = new URL(`/api/workspace/v1/${path}`, backend);
    target.search = request.nextUrl.search;
    const response = await fetch(target, {
      method, headers, body, redirect: "error", cache: "no-store", signal: AbortSignal.timeout(7000),
    });
    const sent = new Headers({ "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" });
    for (const name of ["Content-Type", "Content-Disposition", "Retry-After"]) {
      const value = response.headers.get(name);
      if (value) sent.set(name, value);
    }
    for (const item of response.headers.getSetCookie()) sent.append("Set-Cookie", item);
    if (!(sent.get("Content-Type")?.includes("json") || sent.has("Content-Disposition"))) {
      return failure(503, "RETRY_LATER", "The live desk is warming up. Saved examples are available.");
    }
    return new Response(response.body, { status: response.status, headers: sent });
  } catch {
    return failure(503, "RETRY_LATER", "The demo desk is temporarily unavailable. You can use a saved example.");
  }
}

export { forward as GET, forward as POST, forward as PATCH };
