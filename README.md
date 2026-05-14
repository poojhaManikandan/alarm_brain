# Alarm Brain

Alarm Brain is a backend-decides alarm prioritization demo for industrial HMI systems.

## Structure

```text
alarm-brain-backend/      FastAPI backend, alarm engine, SQLite logging
prioritize_notification/  Static frontend dashboard
```

## Run Backend

```powershell
cd "alarm-brain-backend"
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8001
```

API docs:

```text
http://127.0.0.1:8001/docs
```

## Run Frontend

```powershell
cd "prioritize_notification"
python -m http.server 5500
```

Open:

```text
http://127.0.0.1:5500
```

## Main API Endpoints

```text
GET  /health
GET  /metrics
GET  /alarms/active
POST /events
POST /alarms/{alarm_id}/ack
GET  /database/info
GET  /events/recent
POST /simulator/start
POST /simulator/stop
GET  /simulator/status
WS   /ws/alarms
```

