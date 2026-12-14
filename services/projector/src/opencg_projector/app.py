"""Projector sidecar: POST /project, /healthz, /metrics.

It receives numbers only: no entity IDs, titles, payload or identity, so it
holds nothing an entitlement decision protects (design D4).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opencg_shared.logs import configure_logging
from opencg_shared.metrics import metrics_app, record_projection_request
from opencg_shared.otel import setup_otel
from opentelemetry import trace
from pydantic import BaseModel, Field
from starlette.routing import Route

from opencg_projector.projection import DEFAULT_SEED, InvalidInput, project

configure_logging("opencg-projector")
log = logging.getLogger(__name__)

# One worker: UMAP is CPU-bound, and a queue is better than parallel contention.
_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="projector")


def _warm_up() -> None:
    """Pay numba's first-call compile before /healthz passes."""
    import numpy as np

    rng = np.random.default_rng(0)
    project(rng.normal(size=(20, 8)).tolist(), seed=DEFAULT_SEED)


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_otel("opencg-projector", os.environ.get("OPENCG__TELEMETRY__SERVICE_NAMESPACE", "opencg"))
    await asyncio.get_running_loop().run_in_executor(_POOL, _warm_up)
    yield
    _POOL.shutdown(wait=False)


app = FastAPI(title="opencg-projector", lifespan=lifespan)

MAX_BODY_BYTES = 16 * 1024 * 1024


@app.middleware("http")
async def _cap_body(request: Request, call_next):
    """Refuse oversized bodies before any JSON parsing."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        record_projection_request("", "invalid")
        return JSONResponse({"detail": "request too large"}, status_code=413)
    return await call_next(request)


app.router.routes.append(Route("/metrics", metrics_app))


class ProjectRequest(BaseModel):
    # Shape is checked in `project()` so every refusal is the same 422 and counts.
    vectors: list[list[float]]
    seed: int | None = Field(default=None, ge=0, le=2**32 - 1)


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.exception_handler(RequestValidationError)
async def _invalid(request, exc):
    record_projection_request("", "invalid")
    return JSONResponse({"detail": "invalid request"}, status_code=422)


@app.exception_handler(Exception)
async def _unhandled(request, exc):
    record_projection_request("", "error")
    log.exception("projection failed")
    return JSONResponse({"detail": "projection failed"}, status_code=500)


@app.post("/project")
async def project_route(body: ProjectRequest):
    tracer = trace.get_tracer("opencg-projector")
    started = time.perf_counter()
    with tracer.start_as_current_span("projector.project") as span:
        span.set_attribute("vectors", len(body.vectors))
        try:
            method, coords = await asyncio.get_running_loop().run_in_executor(
                _POOL, project, body.vectors, body.seed
            )
        except InvalidInput as exc:
            record_projection_request("", "invalid")
            return JSONResponse({"detail": str(exc)}, status_code=422)
        span.set_attribute("projection_method", method)
    record_projection_request(method, "ok", time.perf_counter() - started)
    return {"method": method, "coords": coords}
