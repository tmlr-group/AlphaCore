"""Thin versioned HTTP operations shared with native CLI/MCP clients."""

import asyncio
import threading

from fastapi import APIRouter, Body, HTTPException, Request
from starlette.concurrency import run_in_threadpool


def create_router(context_for):
    router = APIRouter(prefix="/api/research")

    @router.get("/operations")
    def operations(request: Request):
        service, actor = context_for(request)
        return service.capabilities(actor)

    @router.post("/operations/{operation}")
    async def execute(operation: str, request: Request, body: dict = Body(...)):
        service, actor = context_for(request)
        cancellation = threading.Event()

        async def watch_disconnect():
            while True:
                if await request.is_disconnected():
                    cancellation.set()
                    return
                await asyncio.sleep(0.1)

        watcher = asyncio.create_task(watch_disconnect())
        try:
            try:
                return await run_in_threadpool(
                    service.execute, operation, body, actor=actor, cancellation=cancellation
                )
            except RuntimeError as error:
                raise HTTPException(409, str(error)) from error
        finally:
            cancellation.set()
            watcher.cancel()

    return router
