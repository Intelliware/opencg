// Client-side write handlers that proxy entity changes to the pipeline.

import { pipelineFetch, tombstoneEntity } from "@/lib/api";
import { PipelineAuthError, authErrorResponse } from "@/lib/auth/errors";

export async function DELETE(
  _req: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  let out;
  try {
    out = await tombstoneEntity(id);
  } catch (error) {
    if (error instanceof PipelineAuthError) return authErrorResponse(error);
    throw error;
  }
  if (!out) {
    return Response.json({ error: "tombstone failed" }, { status: 502 });
  }
  return Response.json(out, { status: 200 });
}

/** Edit or reset an entity's description: the pipeline's status and body pass through. */
export async function PATCH(
  req: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  let res: Response;
  try {
    res = await pipelineFetch(
      `/entities/${encodeURIComponent(id)}`,
      "edit this entity's description",
      {
        method: "PATCH",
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
