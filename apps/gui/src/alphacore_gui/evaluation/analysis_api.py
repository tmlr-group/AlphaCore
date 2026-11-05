"""HTTP presentation for Diana's canonical analysis jobs and exports."""

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from .providers import load_diana

models = load_diana().models


def create_router(jobs):
    router = APIRouter(prefix="/api/analyses", tags=["analysis"])

    def invoke(operation, *args):
        try:
            return operation(*args)
        except FileNotFoundError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(409, str(error)) from error

    @router.get("", response_model=list[models.AnalysisJobStatus])
    def list_analyses():
        return jobs.list()

    @router.post("", response_model=models.AnalysisJobStatus, status_code=201)
    def create_analysis(request: models.CreateAnalysisRequest):
        return invoke(jobs.create, request)

    @router.get("/{job_id}", response_model=models.AnalysisJobStatus)
    def get_analysis(job_id: str):
        return invoke(jobs.get, job_id)

    @router.get("/{job_id}/outputs")
    def get_outputs(job_id: str):
        return invoke(jobs.outputs, job_id)

    @router.get("/{job_id}/files/{name}")
    def get_output_file(job_id: str, name: str, download: bool = False):
        return FileResponse(
            invoke(jobs.file, job_id, name),
            filename=name if download else None,
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @router.get("/{job_id}/download")
    def download_outputs(job_id: str):
        return FileResponse(
            invoke(jobs.archive, job_id),
            media_type="application/zip",
            filename=f"analysis-{job_id}.zip",
        )

    return router
