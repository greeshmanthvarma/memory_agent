"""Streamable HTTP Remote MCP endpoints mounted at both /mcp and /api/mcp."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.db_models import ApiKeyModel, UserModel
from app.mcp.server import MCP_PROTOCOL_VERSION, MCP_SERVER_INFO, handle_mcp_jsonrpc
from app.services.api_key_service import get_mcp_auth_context

mcp_router = APIRouter(tags=["mcp"])


@mcp_router.get("/mcp")
@mcp_router.get("/api/mcp")
async def mcp_server_metadata():
    """Public discovery metadata for Coherence's Remote MCP Server."""
    return {
        "protocol": "model-context-protocol",
        "transport": "streamable-http",
        "protocolVersion": MCP_PROTOCOL_VERSION,
        "serverInfo": MCP_SERVER_INFO,
        "auth": {
            "type": "bearer",
            "header": "Authorization",
            "prefix": "coh_",
            "scopes": ["memory:read", "memory:write"],
        },
        "endpoints": ["/mcp", "/api/mcp"],
    }


@mcp_router.post("/mcp")
@mcp_router.post("/api/mcp")
async def mcp_jsonrpc_endpoint(
    request: Request,
    auth: tuple[UserModel, ApiKeyModel] = Depends(get_mcp_auth_context),
    db: AsyncSession = Depends(get_db),
):
    """Handle single or batched JSON-RPC 2.0 MCP requests over Streamable HTTP."""
    user, api_key = auth
    try:
        payload: Any = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error: invalid JSON"}},
        )

    if isinstance(payload, list):
        if not payload:
            return JSONResponse(
                status_code=400,
                content={"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Empty JSON-RPC batch"}},
            )
        responses = []
        for item in payload:
            resp = await handle_mcp_jsonrpc(item, user=user, api_key=api_key, db=db)
            if resp is not None:
                responses.append(resp)
        if not responses:
            return Response(status_code=202)
        return JSONResponse(content=responses)

    resp = await handle_mcp_jsonrpc(payload, user=user, api_key=api_key, db=db)
    if resp is None:
        return Response(status_code=202)
    return JSONResponse(content=resp)
