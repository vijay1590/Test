# IoT Automation App

A minimal FastAPI-based IoT automation server with WebSocket updates, device management, and a simple rules engine. Frontend is vanilla HTML/JS.

## Run

1. Create a virtual environment (if not already):

```bash
python3 -m venv .venv
# If that fails (ensurepip missing), use get-pip.py inside the venv or install python3-venv.
```

2. Activate and install deps:

```bash
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

3. Start the server:

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Open http://localhost:8000 in your browser.

## API
- GET `/api/devices`
- POST `/api/devices` { name, type }
- PUT `/api/devices/{id}/state` { key, value }
- GET `/api/rules`
- POST `/api/rules` { when: { device_id, key, op, value }, then: { device_id, key, value } }

## Notes
- All data is in-memory. Restarting the server resets state.
- WebSocket at `/ws` broadcasts changes and a snapshot on connect.