"""HTTP request and response declarations; Diana owns every domain operation."""

from fastapi import APIRouter, HTTPException, Query

from .providers import load_diana

models = load_diana().models

CompareRunEntry = models.CompareRunEntry
CreateJobRequest = models.CreateJobRequest
DeployAndRunRequest = models.DeployAndRunRequest
JobStatus = models.JobStatus
RunDetailResponse = models.RunDetailResponse
RunSummaryResponse = models.RunSummaryResponse
TaskResult = models.TaskResult


def create_router(service):
    router = APIRouter(prefix="/api")

    @router.get("/runs", response_model=list[RunSummaryResponse])
    def list_runs():
        return service.list_runs()

    @router.get("/runs/{run_id}", response_model=RunDetailResponse)
    def get_run(run_id: str):
        return service.get_run(run_id=run_id)

    @router.get("/runs/{run_id}/workflow")
    def get_workflow(run_id: str):
        if not callable(getattr(service, "get_workflow", None)):
            raise HTTPException(
                501, "Installed Diana provider does not support workflow inspection"
            )
        return service.get_workflow(run_id=run_id)

    @router.get("/runs/{run_id}/workflow/graph")
    def get_information_flow(
        run_id: str,
        task_id: str,
        sample_index: int = Query(0, ge=0),
        attempt_id: str | None = None,
        execution_index: int | None = Query(None, ge=0),
    ):
        if not callable(getattr(service, "get_information_flow", None)):
            raise HTTPException(
                501, "Installed Diana provider does not support workflow graph inspection"
            )
        return service.get_information_flow(
            run_id, task_id, sample_index, attempt_id, execution_index
        )

    @router.get("/runs/{run_id}/config")
    def get_run_config(run_id: str):
        return service.get_run_config(run_id=run_id)

    @router.get("/runs/{run_id}/tasks/{task_id}", response_model=TaskResult)
    def get_task(run_id: str, task_id: str):
        return service.get_task(run_id=run_id, task_id=task_id)

    @router.get("/compare", response_model=list[CompareRunEntry])
    def compare_runs(runs: str = Query(..., description="Comma-separated run IDs")):
        return service.compare_runs(runs=runs)

    @router.get("/env-keys")
    def list_env_keys():
        return service.list_env_keys()

    @router.get("/jobs")
    def list_jobs():
        return service.list_jobs()

    @router.post("/jobs", response_model=JobStatus, status_code=201)
    def create_job(req: CreateJobRequest):
        return service.create_job(req=req)

    @router.get("/jobs/{job_id}", response_model=JobStatus)
    def get_job(job_id: str):
        return service.get_job(job_id=job_id)

    @router.post("/jobs/{job_id}/cancel")
    def cancel_job(job_id: str):
        return service.cancel_job(job_id=job_id)

    @router.post("/jobs/{job_id}/resume", response_model=JobStatus, status_code=201)
    def resume_job(job_id: str):
        return service.resume_job(job_id=job_id)

    @router.delete("/jobs/{job_id}")
    def delete_job(job_id: str):
        return service.delete_job(job_id=job_id)

    @router.delete("/runs/{run_id}")
    def delete_run(run_id: str, confirm: bool = Query(False)):
        return service.delete_run(run_id=run_id, confirm=confirm)

    @router.get("/jobs/{job_id}/logs")
    def get_job_logs(job_id: str):
        return service.get_job_logs(job_id=job_id)

    @router.get("/sandboxes")
    async def list_sandboxes():
        return await service.list_sandboxes()

    @router.get("/sandboxes/{sandbox_id}/probe")
    async def probe_sandbox(sandbox_id: str):
        return await service.probe_sandbox(sandbox_id=sandbox_id)

    @router.post("/sandboxes/deploy", status_code=201)
    def deploy_sandbox(
        model_api_base: str = "",
        model_api_key: str = "",
        model_name: str = "",
        agent_config_path: str | None = None,
        auto_clear_seconds: int = 28800,
    ):
        return service.deploy_sandbox(
            model_api_base=model_api_base,
            model_api_key=model_api_key,
            model_name=model_name,
            agent_config_path=agent_config_path,
            auto_clear_seconds=auto_clear_seconds,
        )

    @router.get("/sandboxes/deploy/{deploy_id}")
    def get_deploy_status(deploy_id: str):
        return service.get_deploy_status(deploy_id=deploy_id)

    @router.get("/sandboxes/deploy/{deploy_id}/logs")
    def get_deploy_logs(deploy_id: str):
        return service.get_deploy_logs(deploy_id=deploy_id)

    @router.get("/sandboxes/deploys")
    def list_deploys():
        return service.list_deploys()

    @router.post("/jobs/deploy-and-run", status_code=201)
    def deploy_and_run(req: DeployAndRunRequest):
        return service.deploy_and_run(req=req)

    return router
