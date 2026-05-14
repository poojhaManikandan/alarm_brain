from datetime import datetime, timedelta, timezone

from app.models import (
    AlarmDecision,
    AlarmStatus,
    DecisionAction,
    PrioritizedAlarm,
    RawAlarmEvent,
    Severity,
)


SEVERITY_WEIGHTS: dict[Severity, int] = {
    Severity.info: 10,
    Severity.low: 25,
    Severity.medium: 50,
    Severity.high: 75,
    Severity.critical: 100,
}


class AlarmEngine:
    def __init__(self, duplicate_window_seconds: int = 60, suppression_score: int = 30):
        self.duplicate_window = timedelta(seconds=duplicate_window_seconds)
        self.suppression_score = suppression_score
        self._active_by_key: dict[str, PrioritizedAlarm] = {}
        self._active_by_id: dict[str, PrioritizedAlarm] = {}
        self._events_received = 0
        self._alarms_broadcast = 0
        self._alarms_suppressed = 0
        self._alarms_resolved = 0

    def process(self, event: RawAlarmEvent) -> AlarmDecision:
        self._events_received += 1
        key = self._dedupe_key(event)
        existing = self._active_by_key.get(key)

        if self._is_clear_event(event):
            if existing is None:
                self._alarms_suppressed += 1
                return AlarmDecision(
                    action=DecisionAction.suppress,
                    reason="Normal reading received; no active alarm requires operator attention.",
                )

            existing.status = AlarmStatus.resolved
            existing.last_seen = event.timestamp
            existing.value = event.value
            existing.threshold = event.threshold
            existing.unit = event.unit
            existing.metadata = event.metadata
            self._alarms_resolved += 1
            self._remove_active_alarm(existing)

            return AlarmDecision(
                action=DecisionAction.resolve,
                reason="Latest machine reading is back inside the safe operating range.",
                alarm=existing,
            )

        score = self._score(event)

        if existing and self._is_duplicate(existing, event):
            existing.occurrence_count += 1
            existing.last_seen = event.timestamp
            existing.priority_score = max(existing.priority_score, score)
            existing.value = event.value
            existing.threshold = event.threshold
            existing.unit = event.unit
            existing.metadata = event.metadata

            if existing.severity in {Severity.high, Severity.critical}:
                self._alarms_broadcast += 1
                return AlarmDecision(
                    action=DecisionAction.broadcast,
                    reason="Repeated high-impact alarm updated instead of creating a duplicate.",
                    alarm=existing,
                )

            self._alarms_suppressed += 1
            return AlarmDecision(
                action=DecisionAction.suppress,
                reason="Duplicate alarm suppressed within the configured duplicate window.",
                alarm=existing,
            )

        if score < self.suppression_score:
            self._alarms_suppressed += 1
            return AlarmDecision(
                action=DecisionAction.suppress,
                reason="Low-priority alarm suppressed by backend scoring policy.",
            )

        alarm = PrioritizedAlarm(
            machine_id=event.machine_id,
            source=event.source,
            alarm_code=event.alarm_code,
            message=event.message,
            severity=event.severity,
            priority_score=score,
            occurrence_count=1,
            first_seen=event.timestamp,
            last_seen=event.timestamp,
            value=event.value,
            threshold=event.threshold,
            unit=event.unit,
            metadata=event.metadata,
        )
        self._active_by_key[key] = alarm
        self._active_by_id[alarm.id] = alarm
        self._alarms_broadcast += 1

        return AlarmDecision(
            action=DecisionAction.broadcast,
            reason="Alarm passed backend prioritization policy.",
            alarm=alarm,
        )

    def acknowledge(self, alarm_id: str, operator_id: str, note: str | None) -> PrioritizedAlarm | None:
        alarm = self._active_by_id.get(alarm_id)
        if alarm is None:
            return None

        alarm.status = AlarmStatus.acknowledged
        alarm.acknowledged_by = operator_id
        alarm.acknowledged_at = datetime.now(timezone.utc)
        alarm.acknowledgement_note = note
        self._remove_active_alarm(alarm)
        return alarm

    def resolve(self, alarm_id: str) -> PrioritizedAlarm | None:
        alarm = self._active_by_id.get(alarm_id)
        if alarm is None:
            return None

        alarm.status = AlarmStatus.resolved
        alarm.last_seen = datetime.now(timezone.utc)
        self._alarms_resolved += 1
        self._remove_active_alarm(alarm)
        return alarm

    def active_alarms(self) -> list[PrioritizedAlarm]:
        alarms = [
            alarm
            for alarm in self._active_by_id.values()
            if alarm.status == AlarmStatus.active
        ]
        return sorted(alarms, key=lambda alarm: (-alarm.priority_score, alarm.last_seen))

    def metrics(self) -> dict[str, int]:
        return {
            "events_received": self._events_received,
            "alarms_broadcast": self._alarms_broadcast,
            "alarms_suppressed": self._alarms_suppressed,
            "alarms_resolved": self._alarms_resolved,
            "active_alarms": len(self.active_alarms()),
        }

    def _score(self, event: RawAlarmEvent) -> int:
        score = SEVERITY_WEIGHTS[event.severity]

        if event.value is not None and event.threshold is not None and event.threshold != 0:
            deviation_ratio = abs(event.value - event.threshold) / abs(event.threshold)
            score += min(25, int(deviation_ratio * 100))

        if event.metadata.get("safety_related") is True:
            score += 20

        if event.metadata.get("production_blocking") is True:
            score += 15

        return min(score, 150)

    def _is_duplicate(self, alarm: PrioritizedAlarm, event: RawAlarmEvent) -> bool:
        return event.timestamp - alarm.last_seen <= self.duplicate_window

    def _dedupe_key(self, event: RawAlarmEvent) -> str:
        return f"{event.machine_id}:{event.source}:{event.alarm_code}"

    def _remove_active_alarm(self, alarm: PrioritizedAlarm) -> None:
        key = f"{alarm.machine_id}:{alarm.source}:{alarm.alarm_code}"
        self._active_by_key.pop(key, None)

    def _is_clear_event(self, event: RawAlarmEvent) -> bool:
        if event.metadata.get("state") == "normal":
            return True

        if event.metadata.get("is_normal") is True:
            return True

        if event.value is None or event.threshold is None:
            return False

        direction = event.metadata.get("alarm_direction") or self._infer_alarm_direction(event.alarm_code)

        if direction == "high":
            return event.value <= event.threshold

        if direction == "low":
            return event.value >= event.threshold

        return False

    def _infer_alarm_direction(self, alarm_code: str) -> str | None:
        code = alarm_code.upper()

        if "LOW" in code:
            return "low"

        if any(token in code for token in ("HIGH", "CRITICAL", "OVER", "OVERLOAD", "VIBRATION")):
            return "high"

        return None
