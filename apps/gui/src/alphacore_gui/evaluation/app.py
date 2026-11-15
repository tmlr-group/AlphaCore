"""Independent evaluation HTTP application over Diana's public services."""

import os
import re
import threading
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from alphacore.access import AccessDenied, AccessStore
from alphacore.callouts import CalloutTargets
from alphacore.generation.connections import ProviderGrants
from alphacore.objectstores import ObjectStoreTargets
from alphacore.observation_targets import ObservationTargets

from .providers import load_diana


def create_app(
    *,
    results_dir=None,
    configs_dir=None,
    dotenv_path=None,
    frontend_dir=None,
    identity_dir=None,
    workspace_id="local",
    callout_targets=None,
    workspace_policy=None,
    monitor_interval=0,
    monitor_token_ref="DIANA_MONITOR_TOKEN",
    deliver_alerts=False,
    object_targets=None,
    export_interval=0,
    export_token_ref="DIANA_EXPORT_TOKEN",
    engine_status=None,
    observation_targets=None,
    observation_interval=0,
    observation_token_ref="DIANA_OBSERVATION_TOKEN",
    evaluation_interval=0,
    evaluation_token_ref="DIANA_EVALUATION_TOKEN",
):
    if evaluation_interval and (
        type(evaluation_interval) not in {int, float} or not 0 < evaluation_interval <= 3600
    ):
        raise ValueError("Evaluation interval must be in (0,3600] seconds")
    if not isinstance(evaluation_token_ref, str) or not re.fullmatch(
        r"[A-Z][A-Z0-9_]{2,127}", evaluation_token_ref
    ):
        raise ValueError("Evaluation service credential requires an environment reference")
    if observation_interval and (
        type(observation_interval) not in {int, float} or not 0 < observation_interval <= 3600
    ):
        raise ValueError("observation interval must be in (0,3600] seconds")
    if not isinstance(observation_token_ref, str) or not re.fullmatch(
        r"[A-Z][A-Z0-9_]{2,127}", observation_token_ref
    ):
        raise ValueError("observation service credential requires an environment reference")
    provider = load_diana()
    if identity_dir is not None and getattr(provider, "RESEARCH_API_VERSION", None) != 1:
        raise RuntimeError("Multi-user mode requires the scoped Diana research provider")
    from .analysis_api import create_router as create_analysis_router
    from .api import create_router

    default_results, default_configs = provider.default_dashboard_paths()
    results_dir = default_results if results_dir is None else Path(results_dir)
    configs_dir = default_configs if configs_dir is None else Path(configs_dir)
    access = AccessStore(identity_dir) if identity_dir is not None else None
    if access is not None:
        try:
            registered = access.root_for(workspace_id)
        except AccessDenied:
            workspace_id = access.register_workspace(workspace_id, workspace_id, results_dir)
        else:
            if registered != results_dir.expanduser().resolve():
                raise ValueError(
                    "workspace identity is bound to another results directory; "
                    "restore/rebind it explicitly"
                )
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
            results_dir,
            configs_dir,
            access,
            workspace_id,
            dotenv_path,
            callout_targets,
            workspace_policy,
            monitor_interval,
            monitor_token_ref,
            deliver_alerts,
            object_targets,
            export_interval,
            export_token_ref,
            engine_status,
            observation_targets,
            observation_interval,
            observation_token_ref,
            evaluation_interval,
            evaluation_token_ref,
        )
    except BaseException:
        resources.close()
        raise


def _create_application(
    provider,
    service,
    analyses,
    resources,
    frontend_dir,
    create_router,
    create_analysis_router,
    results_dir,
    configs_dir,
    access,
    workspace_id,
    dotenv_path,
    callout_targets,
    workspace_policy,
    monitor_interval,
    monitor_token_ref,
    deliver_alerts,
    object_targets,
    export_interval,
    export_token_ref,
    engine_status,
    observation_targets,
    observation_interval,
    observation_token_ref,
    evaluation_interval,
    evaluation_token_ref,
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
    app.state.access = access
    app.state.workspace_id = workspace_id
    if workspace_policy is not None and (
        not isinstance(workspace_policy, dict)
        or not {"providers", "callouts"} <= workspace_policy.keys()
        or set(workspace_policy) - {"providers", "callouts", "objects", "observations"}
        or not isinstance(workspace_policy["providers"], dict)
        or not isinstance(workspace_policy["callouts"], dict)
        or not isinstance(workspace_policy.get("objects", {}), dict)
        or not isinstance(workspace_policy.get("observations", {}), dict)
    ):
        raise ValueError("workspace policy requires providers and callouts mappings")
    policy = workspace_policy or {"providers": {}, "callouts": {}}
    ObjectStoreTargets(object_targets)
    ObservationTargets(observation_targets)
    if any(
        not isinstance(ids, list)
        or any(not isinstance(name, str) or name not in (observation_targets or {}) for name in ids)
        for ids in policy.get("observations", {}).values()
    ):
        raise ValueError("workspace observation grants must name configured destinations")
    if any(
        not isinstance(ids, list)
        or any(not isinstance(name, str) or name not in (object_targets or {}) for name in ids)
        for ids in policy.get("objects", {}).values()
    ):
        raise ValueError("workspace object grants must name configured destinations")
    grants_by_workspace = {
        name: ProviderGrants(profiles) for name, profiles in policy["providers"].items()
    }
    if any(
        not isinstance(ids, list)
        or any(not isinstance(name, str) or name not in (callout_targets or {}) for name in ids)
        for ids in policy["callouts"].values()
    ):
        raise ValueError("workspace callout grants must name configured destinations")
    native_services = {}
    native_lock = threading.Lock()

    def context_for(request):
        actor = request.state.principal
        if getattr(provider, "RESEARCH_API_VERSION", None) != 1:
            raise HTTPException(503, "Install the Diana native research provider")
        with native_lock:
            if actor.workspace_id not in native_services:
                root = access.root_for(actor.workspace_id) if access is not None else results_dir
                with ExitStack() as acquired:
                    if actor.workspace_id == workspace_id:
                        dashboard = service
                    else:
                        dashboard = provider.DashboardService(
                            root, Path(configs_dir) / actor.workspace_id, dotenv_path=dotenv_path
                        )
                        acquired.callback(dashboard.close)
                    grants = (
                        grants_by_workspace.get(actor.workspace_id, ProviderGrants([]))
                        if access
                        else None
                    )
                    permitted_targets = {
                        name: target
                        for name, target in (callout_targets or {}).items()
                        if access is None or name in policy["callouts"].get(actor.workspace_id, [])
                    }
                    targets = CalloutTargets(
                        permitted_targets,
                        resolve_credential=lambda name: dashboard.resolve_env_ref("$" + name),
                    )
                    objects = ObjectStoreTargets(
                        {
                            name: target
                            for name, target in (object_targets or {}).items()
                            if access is None
                            or name in policy.get("objects", {}).get(actor.workspace_id, [])
                        },
                        resolve_credential=lambda name: dashboard.resolve_env_ref("$" + name),
                    )
                    observations = ObservationTargets(
                        {
                            name: target
                            for name, target in (observation_targets or {}).items()
                            if access is None
                            or name in policy.get("observations", {}).get(actor.workspace_id, [])
                        },
                        resolve_credential=lambda name: dashboard.resolve_env_ref("$" + name),
                    )

                    def resolve_provider(name):
                        return (
                            dashboard.resolve_env_ref("$" + name)
                            if grants is None or grants.allows_credential(name)
                            else ""
                        )

                    native = provider.ResearchService(
                        root,
                        workspace_id=actor.workspace_id,
                        dashboard=dashboard,
                        resolve_credential=resolve_provider,
                        **(
                            {"engine_status": engine_status}
                            if engine_status is not None and actor.workspace_id == workspace_id
                            else {}
                        ),
                        targets=targets,
                        **(
                            {
                                "evaluation_interval": evaluation_interval
                                if actor.workspace_id == workspace_id
                                else 0,
                                "evaluation_actor_provider": (
                                    lambda: access.authenticate(
                                        dashboard.resolve_env_ref("$" + evaluation_token_ref),
                                        actor.workspace_id,
                                    )
                                )
                                if access
                                else None,
                            }
                            if evaluation_interval
                            else {}
                        ),
                        object_targets=objects,
                        **(
                            {
                                "observation_targets": observations,
                                "observation_interval": observation_interval
                                if actor.workspace_id == workspace_id
                                else 0,
                                "observation_actor_provider": (
                                    lambda: access.authenticate(
                                        dashboard.resolve_env_ref("$" + observation_token_ref),
                                        actor.workspace_id,
                                    )
                                )
                                if access
                                else None,
                            }
                            if observation_targets or observation_interval
                            else {}
                        ),
                        export_interval=export_interval
                        if actor.workspace_id == workspace_id
                        else 0,
                        export_actor_provider=(
                            lambda: access.authenticate(
                                dashboard.resolve_env_ref("$" + export_token_ref),
                                actor.workspace_id,
                            )
                        )
                        if access
                        else None,
                        identity_path=access.path if access else None,
                        local_mode=access is None,
                        provider_grants=grants,
                        people_provider=access.people if access else None,
                        monitor_interval=monitor_interval
                        if actor.workspace_id == workspace_id
                        else 0,
                        monitor_actor_provider=(
                            lambda: access.authenticate(
                                dashboard.resolve_env_ref("$" + monitor_token_ref),
                                actor.workspace_id,
                            )
                        )
                        if access
                        else None,
                        deliver_alerts=deliver_alerts,
                    )
                    acquired.callback(native.close)
                    native_services[actor.workspace_id] = native
                    resources.callback(acquired.pop_all().close)
        return native_services[actor.workspace_id], actor

    app.state.research_context = context_for

    @app.exception_handler(AccessDenied)
    async def access_error(request, error):
        return JSONResponse(status_code=403, content={"detail": str(error)})

    @app.exception_handler(ValueError)
    async def input_error(request, error):
        return JSONResponse(status_code=422, content={"detail": str(error)})

    @app.exception_handler(TypeError)
    async def type_error(request, error):
        return JSONResponse(status_code=422, content={"detail": str(error)})

    @app.exception_handler(FileNotFoundError)
    async def absent_error(request, error):
        return JSONResponse(status_code=404, content={"detail": str(error)})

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
            from .access_api import authenticate_request

            exempt = path in {"/api/auth/config", "/api/auth/login", "/api/auth/invitations/accept"}
            if not exempt:
                try:
                    actor, token = authenticate_request(request, access, workspace_id)
                    request.state.principal, request.state.access_token = actor, token
                except AccessDenied as error:
                    return JSONResponse(
                        status_code=401 if not request.headers.get("authorization") else 403,
                        content={"detail": str(error)},
                    )
                # Legacy result/job responses can contain protected scorer/config
                # fields. Scoped clients use the public native operation contract.
                native_path = path.startswith("/api/research/") or path.startswith("/api/auth/")
                if access is not None and not native_path:
                    if path == "/api/runs" and actor.workspace_id == workspace_id:
                        actor.require("read")
                    else:
                        return JSONResponse(
                            status_code=403,
                            content={
                                "detail": (
                                    "Use scoped native research operations "
                                    "for this workspace credential"
                                )
                            },
                        )
        return await call_next(request)

    # The launcher binds to loopback; reject other Host values before using
    # the request's origin. This also protects reads from DNS rebinding.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    from .access_api import create_router as create_access_router
    from .research_api import create_router as create_research_router
    from .review_api import create_router as create_review_router

    app.include_router(create_access_router(access, workspace_id))
    app.include_router(create_research_router(context_for))
    app.include_router(
        create_review_router(
            provider,
            results_dir,
            context_for=context_for
            if getattr(provider, "RESEARCH_API_VERSION", None) == 1
            else None,
        )
    )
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
