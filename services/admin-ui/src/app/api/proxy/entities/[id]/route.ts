// Client-side handlers that proxy an entity's read and changes to the pipeline.

import { pipelineFetch, tombstoneEntity } from "@/lib/api";
import { PipelineAuthError, authErrorResponse } from "@/lib/auth/errors";

/** Read one entity under the caller's entitlement: the pipeline's status and body pass through. */
export async function GET(
  _req: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  let res: Response;
  try {
    res = await pipelineFetch(`/entities/${encodeURIComponent(id)}`, "view this entity", { cache: "no-store" });
  } catch (error) {
    if (error instanceof PipelineAuthError) return authErrorResponse(error);
    throw error;
  }
  return new Response(await res.text(), {
    status: res.status,
    headers: { "content-type": res.headers.get("content-type") || "application/json" },
  });
}

export async function DELETE(
  _req: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  try {
    const { status, body } = await tombstoneEntity(id);
    return Response.json(body, { status });
  } catch (error) {
    if (error instanceof PipelineAuthError) return authErrorResponse(error);
    throw error;
  }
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
