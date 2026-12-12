// Client-side DELETE handler that proxies to the pipeline. The pipeline's
// status and JSON body pass through unchanged, except 401/403, which become
// the admin UI's own auth body.

import { tombstoneEntity } from "@/lib/api";
import { PipelineAuthError, authErrorResponse } from "@/lib/auth/errors";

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
