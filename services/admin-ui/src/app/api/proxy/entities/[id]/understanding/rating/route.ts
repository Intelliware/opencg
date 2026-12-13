// Client-side write handler: rate a document's understanding. The pipeline's
// status and body pass through, so the rating control can show its errors.

import { pipelineFetch } from "@/lib/api";
import { PipelineAuthError, authErrorResponse } from "@/lib/auth/errors";

export async function POST(
  req: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  let res: Response;
  try {
    res = await pipelineFetch(
      `/entities/${encodeURIComponent(id)}/understanding/rating`,
      "rate this document's understanding",
      {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: await req.text(),
      },
    );
  } catch (error) {
    if (error instanceof PipelineAuthError) return authErrorResponse(error);
    throw error;
  }
  return new Response(await res.text(), {
    status: res.status,
    headers: { "content-type": res.headers.get("content-type") || "application/json" },
  });
}
