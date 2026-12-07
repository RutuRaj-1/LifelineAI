"""WebSocket hub. Events carry ids only; each client re-fetches over authorised REST.
Delivery re-validates live grants against the database so revocation takes immediate effect."""
import json
import logging
from datetime import datetime, timezone

from fastapi import WebSocket

from .db import SessionLocal
from .models import EmergencyCase, User
from .services import access_service

log = logging.getLogger("lifeline.ws")


class Hub:
    def __init__(self):
        self.clients: list[tuple[WebSocket, dict]] = []

    async def connect(self, ws: WebSocket, scope: dict):
        await ws.accept()
        self.clients.append((ws, scope))

    def disconnect(self, ws: WebSocket):
        self.clients = [(w, s) for w, s in self.clients if w is not ws]

    @staticmethod
    def _visible(scope: dict, info: dict, event: str = "") -> bool:
        user_id = scope.get("user_id")
        role = scope.get("role")
        if not user_id or not role:
            return False

        # Non-PHI structural household/delegation/institutional events use explicit recipient lists
        if "recipient_user_ids" in info:
            return user_id in (info.get("recipient_user_ids") or [])

        with SessionLocal() as db:
            from .services import institution_access_service

            user = db.get(User, user_id)
            if not user:
                return False

            if "user_ids" in info or "roles" in info:
                if user.id in (info.get("user_ids") or []):
                    return True
                if user.role in (info.get("roles") or []):
                    return True
                if "hospital_ids" in info:
                    membership = institution_access_service.get_active_staff_membership(db, user)
                    return bool(membership and membership.hospital_id in (info.get("hospital_ids") or []))
                return False

            # Case/patient events evaluate live authorization (no cached stale access)
            patient_id = info.get("patient_id")
            if role in ("patient", "family"):
                if not patient_id:
                    return False
                req_scope = info.get("required_scope") or "EMERGENCY_STATUS_READ"
                if "allowed_user_ids" in info and user_id not in (info.get("allowed_user_ids") or []):
                    return False
                return access_service.has_patient_scope(db, user, patient_id, req_scope)

            if role in ("hospital", "doctor"):
                membership = institution_access_service.get_active_staff_membership(db, user)
                if not membership or not membership.hospital:
                    return False
                hosp = membership.hospital
                if hosp.status != "VERIFIED" or getattr(hosp, "operational_status", "ACTIVE") != "ACTIVE":
                    return False
                if role == "hospital":
                    if info.get("hospital_id") is not None and membership.hospital_id == info["hospital_id"]:
                        return True
                    return False
                # Doctor WebSocket scoping: operational non-PHI shifts/availability or explicit case/target assignment
                if "target_doctor_user_id" in info:
                    return user.id == info.get("target_doctor_user_id")
                if "target_doctor_user_ids" in info:
                    return user.id in (info.get("target_doctor_user_ids") or [])
                if info.get("operational_broadcast") and info.get("hospital_id") == membership.hospital_id:
                    return True
                case_id = info.get("case_id")
                if case_id:
                    case = db.get(EmergencyCase, case_id)
                    if case:
                        return access_service.can_access_case(db, user, case)
                encounter_id = info.get("encounter_id")
                if encounter_id:
                    from .models import PatientEncounter

                    enc = db.get(PatientEncounter, encounter_id)
                    if enc:
                        return access_service.can_doctor_access_encounter(db, user, enc)
                return False

        return False

    async def emit(self, event: str, info: dict, **data):
        safe_info = {
            k: v
            for k, v in info.items()
            if k not in ("recipient_user_ids", "allowed_user_ids", "required_scope", "roles", "user_ids", "hospital_ids")
        }
        msg = json.dumps({"type": event, "ts": datetime.now(timezone.utc).isoformat(), **safe_info, "data": data})
        dead = []
        for ws, scope in list(self.clients):
            if not self._visible(scope, info, event=event):
                continue
            try:
                await ws.send_text(msg)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


hub = Hub()
