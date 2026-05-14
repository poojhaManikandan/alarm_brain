from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class Severity(str, Enum):
    info = "info"
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class AlarmStatus(str, Enum):
    active = "active"
    acknowledged = "acknowledged"
    resolved = "resolved"


class DecisionAction(str, Enum):
    broadcast = "broadcast"
    suppress = "suppress"
    resolve = "resolve"


class RawAlarmEvent(BaseModel):
    machine_id: str = Field(..., min_length=1, examples=["MIXER-01"])
    source: str = Field(..., min_length=1, examples=["temperature_sensor"])
    alarm_code: str = Field(..., min_length=1, examples=["TEMP_HIGH"])
    message: str = Field(..., min_length=1)
    severity: Severity = Severity.medium
    value: float | None = None
    threshold: float | None = None
    unit: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("machine_id", "source", "alarm_code", mode="before")
    @classmethod
    def normalize_identifier(cls, value: str) -> str:
        return str(value).strip().upper()


class PrioritizedAlarm(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    machine_id: str
    source: str
    alarm_code: str
    message: str
    severity: Severity
    priority_score: int
    occurrence_count: int
    status: AlarmStatus = AlarmStatus.active
    first_seen: datetime
    last_seen: datetime
    acknowledged_by: str | None = None
    acknowledged_at: datetime | None = None
    acknowledgement_note: str | None = None
    value: float | None = None
    threshold: float | None = None
    unit: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AlarmDecision(BaseModel):
    action: DecisionAction
    reason: str
    alarm: PrioritizedAlarm | None = None


class AlarmAckRequest(BaseModel):
    operator_id: str = Field(..., min_length=1)
    note: str | None = None
