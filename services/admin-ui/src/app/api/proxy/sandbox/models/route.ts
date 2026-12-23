// Forwards GET /sandbox/models (add-chat-model-selection D7, D11). The list carries
// no base URL or key, and the pipeline allows it to a caller with the chat or the
// agent action, so the picker works on either page.

import { pipelineFetch } from "@/lib/api";
import { PipelineAuthError, authErrorResponse } from "@/lib/auth/errors";

export const dynamic = "force-dynamic";

const MODELS_ACTION = "list the sandbox models";

export async function GET(req: Request): Promise<Response> {
  let upstream: Response;
  try {
    upstream = await pipelineFetch("/sandbox/models", MODELS_ACTION, { signal: req.signal });
  } catch (error) {
    if (error instanceof PipelineAuthError) return authErrorResponse(error);
    return Response.json(
      { detail: { code: "pipeline_unreachable", message: "The pipeline could not be reached." } },
      { status: 502, headers: { "cache-control": "no-store" } },
    );
  }
  return new Response(await upstream.text(), {
    status: upstream.status,
    headers: {
      "cache-control": "no-store",
      "content-type": upstream.headers.get("content-type") ?? "application/json",
    },
  });
}
