"""Optional native workspace authentication and administrative HTTP operations."""

from fastapi import APIRouter, Body, HTTPException, Request

from alphacore.security.accounts_and_permissions import AccessDenied, Principal


def create_router(access, default_workspace):
    router = APIRouter(prefix="/api/auth")

    @router.get("/config")
    def config():
        return {
            "profile": "multi_user" if access else "local",
            "default_workspace": default_workspace,
        }

    @router.post("/login")
    def login(body: dict = Body(...)):
        if access is None:
            raise HTTPException(409, "This server uses explicit local mode")
        if set(body) != {"username", "password"}:
            raise HTTPException(422, "login requires username and password")
        result = access.login(body["username"], body["password"])
        return {**result, "workspaces": access.workspaces(result["token"])}

    @router.post("/invitations/accept")
    def accept(body: dict = Body(...)):
        if access is None or set(body) != {"token", "password"}:
            raise HTTPException(422, "invitation acceptance requires token and password")
        return access.accept_invitation(body["token"], body["password"])

    @router.get("/session")
    def session(request: Request):
        actor = request.state.principal
        token = request.state.access_token
        return {
            "principal": actor.public(),
            "workspaces": access.workspaces(token)
            if access
            else [{"id": default_workspace, "name": "Local workspace", "role": "admin"}],
        }

    @router.post("/logout")
    def logout(request: Request):
        if access is None:
            return {"revoked": False, "profile": "local"}
        return access.revoke(
            request.state.principal, credential_id=request.state.principal.credential_id
        )

    @router.get("/members")
    def members(request: Request):
        if access is None:
            return []
        return access.members(request.state.principal)

    @router.post("/invitations")
    def invite(request: Request, body: dict = Body(...)):
        if access is None:
            raise HTTPException(409, "Invitations require multi-user mode")
        return access.invite(request.state.principal, **body)

    @router.post("/members/role")
    def role(request: Request, body: dict = Body(...)):
        if access is None:
            raise HTTPException(409, "Roles require multi-user mode")
        return access.set_role(request.state.principal, **body)

    @router.post("/keys")
    def key(request: Request, body: dict = Body(...)):
        if access is None:
            raise HTTPException(409, "Service keys require multi-user mode")
        return access.create_key(request.state.principal, **body)

    @router.post("/keys/revoke")
    def revoke(request: Request, body: dict = Body(...)):
        if access is None:
            raise HTTPException(409, "Service keys require multi-user mode")
        return access.revoke(request.state.principal, **body)

    return router


def authenticate_request(request, access, default_workspace):
    if access is None:
        return Principal.local(default_workspace), None
    header = request.headers.get("authorization", "")
    if not header.startswith("Bearer "):
        raise AccessDenied("Sign in or provide a scoped service credential")
    token = header[7:]
    selected = request.headers.get("x-workspace-id", default_workspace)
    return access.authenticate(token, selected), token
