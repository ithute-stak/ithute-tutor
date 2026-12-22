from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from database.config.config import settings
from database.session import SessionLocal
from utils.auth.tokens import get_current_user
from utils.school_context import get_school_context
from ws.connection_manager import socket_manager

router = APIRouter(prefix="/ws", tags=["Websocket Connection"])


@router.websocket("/events")
async def websocket_endpoint(websocket: WebSocket):
    origin = websocket.headers.get("origin")
    if origin and origin.rstrip("/") != settings.TUTOR_FRONTEND_URL.rstrip("/"):
        await websocket.close(code=1008)
        return
    try:
        with SessionLocal() as db:
            user = get_current_user(websocket, db)
            context = await get_school_context(websocket, db, user)
    except HTTPException:
        await websocket.close(code=1008)
        return
    await socket_manager.connect(websocket, context)
    try:
        while True:
            message = await websocket.receive_json()
            if message.get("event", message.get("type")) == "PING":
                await websocket.send_json({"type": "PONG", "event": "PONG"})
    except (WebSocketDisconnect, ValueError, AttributeError):
        pass
    finally:
        socket_manager.disconnect(websocket)
