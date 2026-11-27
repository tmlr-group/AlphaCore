"""Compatibility REST paths over the same scoped native operations as CLI/MCP."""

from fastapi import APIRouter, Body, Depends, HTTPException, Request


def create_router(provider, results_dir, *, context_for=None):
    router = APIRouter(prefix="/api/research")
    supported = getattr(provider, "REVIEW_API_VERSION", None) == 1
    workspace = provider.ReviewWorkspace(results_dir) if supported and context_for is None else None

    def request_call(request: Request):
        def invoke(operation, /, **kwargs):
            try:
                if context_for is not None:
                    service, actor = context_for(request)
                    return service.execute(operation, kwargs, actor=actor)
                if workspace is None:
                    raise HTTPException(503, "Install the Diana native review provider")
                return getattr(workspace, operation)(**kwargs)
            except provider.ReviewConflict as exc:
                raise HTTPException(409, str(exc)) from exc
            except FileNotFoundError as exc:
                raise HTTPException(404, str(exc)) from exc
            except (ValueError, TypeError, KeyError) as exc:
                raise HTTPException(422, str(exc)) from exc

        return invoke

    @router.get("/capabilities")
    def capabilities(request: Request):
        return {
            "version": 1,
            "native_review": supported,
            "identity": getattr(
                getattr(request.state, "principal", None), "profile", "local_descriptive_labels"
            ),
        }

    @router.get("/observations")
    def observations(
        run_id: str,
        cursor: str | None = None,
        limit: int = 50,
        search: str = "",
        invoke=Depends(request_call),
    ):
        return invoke("observe", run_id=run_id, cursor=cursor, limit=limit, search=search)

    @router.post("/inspect")
    def inspect(body: dict = Body(...), invoke=Depends(request_call)):
        return invoke("inspect", source=body)

    @router.get("/rubrics")
    def rubrics(invoke=Depends(request_call)):
        return invoke("list_rubrics")

    @router.post("/rubrics")
    def put_rubric(body: dict = Body(...), invoke=Depends(request_call)):
        return invoke("put_rubric", **body)

    @router.get("/queues")
    def queues(invoke=Depends(request_call)):
        return invoke("list_queues")

    @router.post("/queues")
    def create_queue(body: dict = Body(...), invoke=Depends(request_call)):
        return invoke("create_queue", **body)

    @router.get("/queues/{queue_id}/items/{position}")
    def queue_item(queue_id: str, position: int, invoke=Depends(request_call)):
        return invoke("queue_item", queue_id=queue_id, position=position)

    @router.post("/reviews")
    def save_review(body: dict = Body(...), invoke=Depends(request_call)):
        return invoke("save_review", **body)

    @router.get("/cases")
    def cases(invoke=Depends(request_call)):
        return invoke("list_cases")

    @router.post("/cases")
    def create_case(body: dict = Body(...), invoke=Depends(request_call)):
        return invoke("create_case", **body)

    @router.post("/case-revisions")
    def revise_case(body: dict = Body(...), invoke=Depends(request_call)):
        return invoke("revise_case", **body)

    @router.get("/cases/{case_id}/history")
    def case_history(case_id: str, invoke=Depends(request_call)):
        return invoke("case_history", case_id=case_id)

    @router.post("/imports")
    def import_cases(body: dict = Body(...), invoke=Depends(request_call)):
        return invoke("import_cases", **body)

    @router.post("/freezes")
    def freeze(body: dict = Body(...), invoke=Depends(request_call)):
        return invoke("freeze", **body)

    @router.get("/freezes")
    def freezes(invoke=Depends(request_call)):
        return invoke("list_freezes")

    @router.get("/freezes/{identity}")
    def frozen(identity: str, invoke=Depends(request_call)):
        return invoke("frozen", identity=identity)

    return router
