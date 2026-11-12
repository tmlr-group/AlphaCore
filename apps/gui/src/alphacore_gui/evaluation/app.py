"""Independent evaluation HTTP application over Diana's public services."""

import os
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .providers import load_diana


def create_app(*, results_dir=None, configs_dir=None, dotenv_path=None, frontend_dir=None):
    provider = load_diana()
    from .analysis_api import create_router as create_analysis_router
    from .api import create_router

    default_results, default_configs = provider.default_dashboard_paths()
    results_dir = default_results if results_dir is None else Path(results_dir)
    configs_dir = default_configs if configs_dir is None else Path(configs_dir)
    resources = ExitStack()
    try:
        service = provider.DashboardService(results_dir, configs_dir, dotenv_path=dotenv_path)
        # Earlier dashboard API v1 providers did not own long-lived workers.
        close_service = getattr(service, "close", None)
        if close_service is not None:
            resources.callback(close_service)
        analyses = provider.AnalysisJobs(results_dir)
        resources.callback(analyses.close)
        return _create_application(
            provider,
            service,
            analyses,
            resources,
            frontend_dir,
            create_router,
            create_analysis_router,
        )
    except BaseException:
        resources.close()
        raise


def _create_application(
    provider, service, analyses, resources, frontend_dir, create_router, create_analysis_router
):

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            resources.close()

    app = FastAPI(title="AlphaDiana Dashboard", version="1.0.0", lifespan=lifespan)
    app.state.service = service
    app.state.analysis_jobs = analyses

    @app.exception_handler(provider.DashboardError)
    async def domain_error(request, error):
        return JSONResponse(status_code=error.status_code, content={"detail": error.detail})

    # Production serves the SPA on this origin. Only the development
    # launcher (or an explicit operator setting) enables a second origin.
    port = os.environ.get("ALPHADIANA_FRONTEND_PORT")
    origins = [f"http://localhost:{port}", f"http://127.0.0.1:{port}"] if port else []
    app.add_middleware(
        CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"]
    )

    @app.middleware("http")
    async def protect_dashboard_api(request: Request, call_next):
        path = request.url.path
        if request.method != "OPTIONS" and (path == "/api" or path.startswith("/api/")):
            origins_sent = request.headers.getlist("origin")
            same_origin = f"{request.url.scheme}://{request.headers['host']}"
            # CORS controls response reads, and some historical GET routes
            # can probe services or recover state.
            if origins_sent:
                allowed = len(origins_sent) == 1 and origins_sent[0] in {same_origin, *origins}
            else:
                allowed = request.headers.get("sec-fetch-site") not in {"cross-site", "same-site"}
            if not allowed:
                return JSONResponse(status_code=403, content={"detail": "Origin not allowed"})
        return await call_next(request)

    # The launcher binds to loopback; reject other Host values before using
    # the request's origin. This also protects reads from DNS rebinding.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.include_router(create_router(service))
    app.include_router(create_analysis_router(analyses))

    frontend = Path(frontend_dir) if frontend_dir is not None else Path(__file__).parent / "web"
    if (frontend / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=str(frontend / "assets")), name="assets")

        @app.get("/{path:path}")
        async def serve_spa(path: str):
            if path == "api" or path.startswith("api/"):
                raise HTTPException(404, "Not Found")
            file_path = (frontend / path).resolve()
            if path and file_path.is_relative_to(frontend.resolve()) and file_path.is_file():
                return FileResponse(file_path)
            return FileResponse(frontend / "index.html")

    return app
