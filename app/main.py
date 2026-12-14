"""Application entry point: `uvicorn app.main:app`."""
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from . import kosync, web
from .config import settings
from .db import init_db

STATIC = Path(__file__).parent / "static"
PROTOCOL_PREFIXES = ("/users/", "/syncs/", "/healthcheck")

init_db()

app = FastAPI(title="Dogear", docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    session_cookie="dogear_session",
    max_age=30 * 86400,
    same_site="lax",
    https_only=settings.secure_cookies,
)


@app.exception_handler(kosync.KosyncError)
async def _kosync_error(_: Request, exc: kosync.KosyncError):
    return kosync.error_response(exc.code)


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    # KOReader-facing routes answer in the protocol's own error format.
    if request.url.path.startswith(PROTOCOL_PREFIXES):
        return kosync.error_response(2003)
    return JSONResponse({"detail": "Invalid request", "errors": exc.errors()}, status_code=422)


app.include_router(kosync.router)
app.include_router(web.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
