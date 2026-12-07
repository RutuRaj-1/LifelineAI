from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from .events import hub
from .security import decode_token
from .db import SessionLocal
from .models import Doctor, User

router = APIRouter()


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket, token: str = Query(...)):
    try:
        user_id = decode_token(token)
    except Exception:  # noqa: BLE001
        await ws.close(code=4401)
        return
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if not user:
            await ws.close(code=4401)
            return
        from .services import institution_access_service

        membership = institution_access_service.get_active_staff_membership(db, user)
        hospital_id = membership.hospital_id if membership else None
        scope = {"user_id": user.id, "role": user.role, "hospital_id": hospital_id}
    await hub.connect(ws, scope)
    try:
        while True:
            await ws.receive_text()  # client doesn't need to send anything; keeps the socket alive
    except WebSocketDisconnect:
        hub.disconnect(ws)
