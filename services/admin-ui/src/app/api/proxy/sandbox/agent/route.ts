// Streams POST /sandbox/agent from the pipeline to the browser (add-agent-sandbox D9).
// The body is passed through as it arrives, never buffered; the browser's abort
// is forwarded upstream so a stopped run stops the model loop.

import { pipelineFetch } from "@/lib/api";
import { PipelineAuthError, authErrorResponse } from "@/lib/auth/errors";

export const dynamic = "force-dynamic";

const SANDBOX_ACTION = "run an agent in the sandbox";

export async function POST(req: Request): Promise<Response> {
  const body = await req.text();
  let upstream: Response;
  try {
    upstream = await pipelineFetch("/sandbox/agent", SANDBOX_ACTION, {
      method: "POST",
      body,
      headers: { "content-type": "application/json", accept: "text/event-stream" },
      signal: req.signal,
    });
  } catch (error) {
    if (error instanceof PipelineAuthError) return authErrorResponse(error);
    if (req.signal.aborted) return new Response(null, { status: 499 });
    return Response.json(
      { detail: { code: "pipeline_unreachable", message: "The pipeline could not be reached." } },
      { status: 502 },
    );
  }
  const headers = new Headers({
    "cache-control": "no-store",
    "content-type": upstream.headers.get("content-type") ?? "application/json",
  });
  const retryAfter = upstream.headers.get("retry-after");
  if (retryAfter) headers.set("retry-after", retryAfter);
  if (upstream.ok) headers.set("x-accel-buffering", "no");
  return new Response(upstream.body, { status: upstream.status, headers });
}
