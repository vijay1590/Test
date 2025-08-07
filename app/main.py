from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
import asyncio
import json
import uuid

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


# -----------------------------
# Data Models
# -----------------------------
class DeviceCreate(BaseModel):
    name: str
    type: str = Field(description="Device type, e.g., switch, sensor, light")


class Device(BaseModel):
    id: str
    name: str
    type: str
    state: Dict[str, Any] = Field(default_factory=dict)


Operator = Literal["==", "!=", ">", "<", ">=", "<="]


class RuleCondition(BaseModel):
    device_id: str
    key: str
    op: Operator
    value: Any


class RuleAction(BaseModel):
    device_id: str
    key: str
    value: Any


class RuleCreate(BaseModel):
    when: RuleCondition
    then: RuleAction


class Rule(RuleCreate):
    id: str


# -----------------------------
# In-memory Stores
# -----------------------------
class Store:
    def __init__(self) -> None:
        self.devices: Dict[str, Device] = {}
        self.rules: Dict[str, Rule] = {}
        self._lock = asyncio.Lock()

    async def add_device(self, device: Device) -> Device:
        async with self._lock:
            self.devices[device.id] = device
            return device

    async def upsert_device_state(self, device_id: str, key: str, value: Any) -> Device:
        async with self._lock:
            if device_id not in self.devices:
                raise KeyError("Device not found")
            device = self.devices[device_id]
            device.state[key] = value
            self.devices[device_id] = device
            return device

    async def add_rule(self, rule: Rule) -> Rule:
        async with self._lock:
            self.rules[rule.id] = rule
            return rule


store = Store()


# -----------------------------
# WebSocket Connection Manager
# -----------------------------
class ConnectionManager:
    def __init__(self) -> None:
        self.active_connections: List[WebSocket] = []
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self.active_connections.append(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            if websocket in self.active_connections:
                self.active_connections.remove(websocket)

    async def broadcast(self, message: Dict[str, Any]) -> None:
        data = json.dumps(message)
        stale: List[WebSocket] = []
        for connection in list(self.active_connections):
            try:
                await connection.send_text(data)
            except Exception:
                stale.append(connection)
        for ws in stale:
            await self.disconnect(ws)


manager = ConnectionManager()


# -----------------------------
# FastAPI App
# -----------------------------
app = FastAPI(title="IoT Automation Server", version="0.1.0")

# Allow same-origin and local dev
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.get("/", response_class=HTMLResponse)
async def root() -> HTMLResponse:
    from pathlib import Path

    index_path = Path("app/static/index.html")
    if not index_path.exists():
        return HTMLResponse("<h1>Frontend not found</h1>", status_code=500)
    return HTMLResponse(index_path.read_text(encoding="utf-8"))


# -----------------------------
# Device Endpoints
# -----------------------------
@app.get("/api/devices", response_model=List[Device])
async def list_devices() -> List[Device]:
    return list(store.devices.values())


@app.post("/api/devices", response_model=Device, status_code=201)
async def create_device(payload: DeviceCreate) -> Device:
    device_id = str(uuid.uuid4())
    device = Device(id=device_id, name=payload.name, type=payload.type, state={})
    await store.add_device(device)
    await manager.broadcast({"type": "device_created", "device": device.model_dump()})
    return device


class StateUpdate(BaseModel):
    key: str
    value: Any


@app.put("/api/devices/{device_id}/state", response_model=Device)
async def update_device_state(device_id: str, update: StateUpdate) -> Device:
    try:
        device = await store.upsert_device_state(device_id, update.key, update.value)
    except KeyError:
        raise HTTPException(status_code=404, detail="Device not found")

    await manager.broadcast({
        "type": "device_state_updated",
        "device_id": device_id,
        "key": update.key,
        "value": update.value,
    })

    # Evaluate rules synchronously when a device updates
    triggered = await evaluate_rules_on_update(device_id, update.key, update.value)
    if triggered:
        await manager.broadcast({
            "type": "rules_triggered",
            "events": [t for t in triggered],
        })

    return device


# -----------------------------
# Rules Endpoints
# -----------------------------
@app.get("/api/rules", response_model=List[Rule])
async def list_rules() -> List[Rule]:
    return list(store.rules.values())


@app.post("/api/rules", response_model=Rule, status_code=201)
async def create_rule(payload: RuleCreate) -> Rule:
    rule = Rule(id=str(uuid.uuid4()), when=payload.when, then=payload.then)
    await store.add_rule(rule)
    await manager.broadcast({"type": "rule_created", "rule": rule.model_dump()})
    return rule


# -----------------------------
# WebSocket
# -----------------------------
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await manager.connect(websocket)
    try:
        # Send initial snapshot
        await manager.broadcast({
            "type": "snapshot",
            "devices": [d.model_dump() for d in store.devices.values()],
            "rules": [r.model_dump() for r in store.rules.values()],
        })

        while True:
            # Keep the connection alive; clients do not need to send messages
            await websocket.receive_text()
    except WebSocketDisconnect:
        await manager.disconnect(websocket)
    except Exception:
        await manager.disconnect(websocket)


# -----------------------------
# Rule Evaluation
# -----------------------------
async def evaluate_rules_on_update(device_id: str, key: str, value: Any) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []

    def compare(left: Any, op: Operator, right: Any) -> bool:
        try:
            # Attempt numeric comparison when possible
            if isinstance(left, (int, float)) or isinstance(right, (int, float)):
                left_f = float(left)
                right_f = float(right)
                if op == "==":
                    return left_f == right_f
                if op == "!=":
                    return left_f != right_f
                if op == ">":
                    return left_f > right_f
                if op == "<":
                    return left_f < right_f
                if op == ">=":
                    return left_f >= right_f
                if op == "<=":
                    return left_f <= right_f
            # Fallback to string comparison
            if op == "==":
                return str(left) == str(right)
            if op == "!=":
                return str(left) != str(right)
            if op == ">":
                return str(left) > str(right)
            if op == "<":
                return str(left) < str(right)
            if op == ">=":
                return str(left) >= str(right)
            if op == "<=":
                return str(left) <= str(right)
        except Exception:
            return False
        return False

    # Evaluate all rules whose condition references this device+key
    for rule in list(store.rules.values()):
        cond = rule.when
        if cond.device_id != device_id or cond.key != key:
            continue
        if compare(value, cond.op, cond.value):
            # Perform action
            action = rule.then
            try:
                updated = await store.upsert_device_state(action.device_id, action.key, action.value)
                events.append({
                    "rule_id": rule.id,
                    "action": {
                        "device_id": action.device_id,
                        "key": action.key,
                        "value": action.value,
                    },
                })
                await manager.broadcast({
                    "type": "device_state_updated",
                    "device_id": action.device_id,
                    "key": action.key,
                    "value": action.value,
                })
            except KeyError:
                events.append({
                    "rule_id": rule.id,
                    "error": f"Target device {action.device_id} not found",
                })

    return events


# -----------------------------
# Health
# -----------------------------
@app.get("/healthz")
async def health() -> JSONResponse:
    return JSONResponse({"status": "ok"})