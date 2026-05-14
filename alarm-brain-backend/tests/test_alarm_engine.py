from datetime import datetime, timezone

from app.models import DecisionAction, RawAlarmEvent, Severity
from app.services.alarm_engine import AlarmEngine


def make_event(**overrides):
    data = {
        "machine_id": "pump-01",
        "source": "pressure_sensor",
        "alarm_code": "PRESSURE_HIGH",
        "message": "Pressure exceeded threshold",
        "severity": Severity.high,
        "value": 122,
        "threshold": 100,
        "timestamp": datetime.now(timezone.utc),
    }
    data.update(overrides)
    return RawAlarmEvent(**data)


def test_broadcasts_high_priority_alarm():
    engine = AlarmEngine()

    decision = engine.process(make_event())

    assert decision.action == DecisionAction.broadcast
    assert decision.alarm is not None
    assert decision.alarm.priority_score >= 75


def test_suppresses_low_priority_alarm():
    engine = AlarmEngine()

    decision = engine.process(make_event(severity=Severity.info, value=None, threshold=None))

    assert decision.action == DecisionAction.suppress
    assert decision.alarm is None


def test_suppresses_duplicate_medium_alarm():
    engine = AlarmEngine()
    event = make_event(severity=Severity.medium)

    first = engine.process(event)
    second = engine.process(event)

    assert first.action == DecisionAction.broadcast
    assert second.action == DecisionAction.suppress
    assert second.alarm is not None
    assert second.alarm.occurrence_count == 2


def test_acknowledges_alarm():
    engine = AlarmEngine()
    decision = engine.process(make_event())

    alarm = engine.acknowledge(decision.alarm.id, "operator-1", "Checking line")

    assert alarm is not None
    assert alarm.acknowledged_by == "operator-1"
    assert engine.active_alarms() == []


def test_resolves_alarm_and_removes_it_from_active_list():
    engine = AlarmEngine()
    decision = engine.process(make_event())

    alarm = engine.resolve(decision.alarm.id)

    assert alarm is not None
    assert alarm.status == "resolved"
    assert engine.active_alarms() == []


def test_normal_reading_resolves_active_alarm():
    engine = AlarmEngine()
    decision = engine.process(make_event())

    clear_decision = engine.process(
        make_event(
            severity=Severity.info,
            value=92,
            threshold=100,
            metadata={"alarm_direction": "high"},
        )
    )

    assert clear_decision.action == DecisionAction.resolve
    assert clear_decision.alarm is not None
    assert clear_decision.alarm.id == decision.alarm.id
    assert engine.active_alarms() == []


def test_normal_reading_without_active_alarm_is_suppressed():
    engine = AlarmEngine()

    decision = engine.process(
        make_event(
            severity=Severity.info,
            value=92,
            threshold=100,
            metadata={"alarm_direction": "high"},
        )
    )

    assert decision.action == DecisionAction.suppress
    assert decision.alarm is None


def test_new_event_can_reappear_after_previous_alarm_is_resolved():
    engine = AlarmEngine()
    event = make_event()
    first = engine.process(event)

    engine.resolve(first.alarm.id)
    second = engine.process(event)

    assert second.action == DecisionAction.broadcast
    assert second.alarm is not None
    assert second.alarm.id != first.alarm.id


def test_active_alarms_are_sorted_by_priority():
    engine = AlarmEngine()

    medium = engine.process(make_event(alarm_code="MOTOR_OVERLOAD", severity=Severity.medium))
    critical = engine.process(make_event(alarm_code="TEMP_CRITICAL", severity=Severity.critical))

    active = engine.active_alarms()

    assert active[0].id == critical.alarm.id
    assert active[1].id == medium.alarm.id
