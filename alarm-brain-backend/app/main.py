import asyncio
import random
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.models import AlarmAckRequest, AlarmDecision, DecisionAction, RawAlarmEvent, Severity
from app.services.alarm_engine import AlarmEngine
from app.services.connection_manager import ConnectionManager
from app.services.sqlite_store import SQLiteStore


engine = AlarmEngine()
connections = ConnectionManager()
store = SQLiteStore()
simulator_task: asyncio.Task | None = None
simulator_running = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    global simulator_task, simulator_running
    store.initialize()
    yield
    simulator_running = False
    if simulator_task is not None:
        simulator_task.cancel()


app = FastAPI(
    title="Alarm Brain API",
    description="Backend-Decides alarm prioritization engine for industrial HMI systems.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "alarm-brain-backend"}


@app.post("/events", response_model=AlarmDecision)
async def ingest_event(event: RawAlarmEvent) -> AlarmDecision:
    return await process_and_broadcast(event)


@app.get("/alarms/active")
async def list_active_alarms():
    return {"alarms": [alarm.model_dump(mode="json") for alarm in engine.active_alarms()]}


@app.post("/alarms/{alarm_id}/ack")
async def acknowledge_alarm(alarm_id: str, request: AlarmAckRequest):
    alarm = engine.acknowledge(alarm_id, request.operator_id, request.note)

    if alarm is None:
        return {"status": "not_found", "alarm_id": alarm_id}

    store.record_acknowledgement(
        alarm_id=alarm.id,
        operator_id=request.operator_id,
        note=request.note,
        acknowledged_at=alarm.acknowledged_at.isoformat() if alarm.acknowledged_at else "",
    )

    await connections.broadcast(
        {
            "type": "alarm.acknowledged",
            "alarm": alarm.model_dump(mode="json"),
        }
    )
    return {"status": "acknowledged", "alarm": alarm}


@app.get("/metrics")
async def metrics():
    return engine.metrics()


@app.get("/database/info")
async def database_info():
    return store.summary()


@app.get("/events/recent")
async def recent_events(limit: int = 50):
    return {"events": store.recent_events(limit)}


@app.post("/simulator/start")
async def start_simulator():
    global simulator_task, simulator_running

    if simulator_running:
        return {"status": "already_running"}

    simulator_running = True
    simulator_task = asyncio.create_task(simulator_loop())
    return {"status": "started"}


@app.post("/simulator/stop")
async def stop_simulator():
    global simulator_running

    simulator_running = False
    return {"status": "stopped"}


@app.get("/simulator/status")
async def simulator_status():
    return {"running": simulator_running}


@app.websocket("/ws/alarms")
async def alarm_stream(websocket: WebSocket):
    await connections.connect(websocket)

    try:
        await websocket.send_json(
            {
                "type": "snapshot",
                "alarms": [alarm.model_dump(mode="json") for alarm in engine.active_alarms()],
                "metrics": engine.metrics(),
            }
        )

        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        connections.disconnect(websocket)


async def process_and_broadcast(event: RawAlarmEvent) -> AlarmDecision:
    decision = engine.process(event)
    store.record_decision(event, decision)

    if decision.action == DecisionAction.broadcast and decision.alarm is not None:
        await connections.broadcast(
            {
                "type": "alarm.broadcast",
                "alarm": decision.alarm.model_dump(mode="json"),
                "reason": decision.reason,
            }
        )

    if decision.action == DecisionAction.resolve and decision.alarm is not None:
        store.record_resolution(
            alarm_id=decision.alarm.id,
            machine_id=decision.alarm.machine_id,
            alarm_code=decision.alarm.alarm_code,
            resolved_at=decision.alarm.last_seen.isoformat(),
        )
        await connections.broadcast(
            {
                "type": "alarm.resolved",
                "alarm": decision.alarm.model_dump(mode="json"),
                "reason": decision.reason,
            }
        )

    return decision


async def simulator_loop() -> None:
    global simulator_running

    while simulator_running:
        await process_and_broadcast(random_industrial_event())
        await asyncio.sleep(random.uniform(1.5, 4.0))


def random_industrial_event() -> RawAlarmEvent:
    templates = [
        {
            "machine_id": "REACTOR-01",
            "source": "temperature_sensor",
            "alarm_code": "TEMP_CRITICAL",
            "message": "Reactor temperature above safe operating limit",
            "severity": Severity.critical,
            "value_range": (92, 118),
            "normal_range": (70, 89),
            "threshold": 90,
            "unit": "C",
            "metadata": {
                "zone": "Zone A",
                "safety_related": True,
                "production_blocking": True,
                "alarm_direction": "high",
            },
        },
        {
            "machine_id": "PUMP-02",
            "source": "pressure_sensor",
            "alarm_code": "PRESSURE_HIGH",
            "message": "Pump pressure exceeded threshold",
            "severity": Severity.high,
            "value_range": (105, 138),
            "normal_range": (72, 99),
            "threshold": 100,
            "unit": "bar",
            "metadata": {
                "zone": "Zone B",
                "production_blocking": True,
                "alarm_direction": "high",
            },
        },
        {
            "machine_id": "CONVEYOR-03",
            "source": "motor_drive",
            "alarm_code": "MOTOR_OVERLOAD",
            "message": "Conveyor motor current above expected load",
            "severity": Severity.medium,
            "value_range": (42, 66),
            "normal_range": (24, 39),
            "threshold": 40,
            "unit": "A",
            "metadata": {"zone": "Zone C", "alarm_direction": "high"},
        },
        {
            "machine_id": "STORAGE-04",
            "source": "level_sensor",
            "alarm_code": "LEVEL_LOW",
            "message": "Storage tank level below operating range",
            "severity": Severity.low,
            "value_range": (10, 24),
            "normal_range": (26, 66),
            "threshold": 25,
            "unit": "%",
            "metadata": {"zone": "Zone D", "alarm_direction": "low"},
        },
        {
            "machine_id": "COMPRESSOR-05",
            "source": "vibration_sensor",
            "alarm_code": "VIBRATION_HIGH",
            "message": "Compressor vibration trend is increasing",
            "severity": Severity.high,
            "value_range": (7, 13),
            "normal_range": (1, 5.8),
            "threshold": 6,
            "unit": "mm/s",
            "metadata": {"zone": "Zone B", "safety_related": True, "alarm_direction": "high"},
        },
    ]
    template = random.choice(templates)
    is_fault_reading = random.random() < 0.65
    value_key = "value_range" if is_fault_reading else "normal_range"
    value = round(random.uniform(*template[value_key]), 2)
    metadata = dict(template["metadata"])

    if is_fault_reading:
        severity = template["severity"]
        message = template["message"]
    else:
        severity = Severity.info
        message = f"{template['machine_id']} reading returned to normal range"
        metadata["state"] = "normal"

    return RawAlarmEvent(
        machine_id=template["machine_id"],
        source=template["source"],
        alarm_code=template["alarm_code"],
        message=message,
        severity=severity,
        value=value,
        threshold=template["threshold"],
        unit=template["unit"],
        timestamp=datetime.now(timezone.utc),
        metadata=metadata,
    )
