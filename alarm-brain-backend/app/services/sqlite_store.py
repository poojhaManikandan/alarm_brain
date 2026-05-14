import json
import sqlite3
from pathlib import Path

from app.models import AlarmDecision, RawAlarmEvent


DB_PATH = Path(__file__).resolve().parents[2] / "alarm_brain.sqlite3"


class SQLiteStore:
    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = db_path

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS alarm_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    received_at TEXT NOT NULL,
                    machine_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    alarm_code TEXT NOT NULL,
                    message TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    value REAL,
                    threshold REAL,
                    unit TEXT,
                    metadata_json TEXT NOT NULL,
                    action TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    alarm_id TEXT,
                    priority_score INTEGER
                );

                CREATE TABLE IF NOT EXISTS alarm_acknowledgements (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    alarm_id TEXT NOT NULL,
                    operator_id TEXT NOT NULL,
                    note TEXT,
                    acknowledged_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS alarm_resolutions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    alarm_id TEXT NOT NULL,
                    machine_id TEXT NOT NULL,
                    alarm_code TEXT NOT NULL,
                    resolved_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_alarm_events_alarm_id
                ON alarm_events(alarm_id);

                CREATE INDEX IF NOT EXISTS idx_alarm_events_received_at
                ON alarm_events(received_at);
                """
            )

    def record_decision(self, event: RawAlarmEvent, decision: AlarmDecision) -> None:
        alarm = decision.alarm

        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO alarm_events (
                    received_at, machine_id, source, alarm_code, message,
                    severity, value, threshold, unit, metadata_json,
                    action, reason, alarm_id, priority_score
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.timestamp.isoformat(),
                    event.machine_id,
                    event.source,
                    event.alarm_code,
                    event.message,
                    event.severity.value,
                    event.value,
                    event.threshold,
                    event.unit,
                    json.dumps(event.metadata),
                    decision.action.value,
                    decision.reason,
                    alarm.id if alarm else None,
                    alarm.priority_score if alarm else None,
                ),
            )

    def record_acknowledgement(
        self,
        alarm_id: str,
        operator_id: str,
        note: str | None,
        acknowledged_at: str,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO alarm_acknowledgements (
                    alarm_id, operator_id, note, acknowledged_at
                )
                VALUES (?, ?, ?, ?)
                """,
                (alarm_id, operator_id, note, acknowledged_at),
            )

    def record_resolution(
        self,
        alarm_id: str,
        machine_id: str,
        alarm_code: str,
        resolved_at: str,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO alarm_resolutions (
                    alarm_id, machine_id, alarm_code, resolved_at
                )
                VALUES (?, ?, ?, ?)
                """,
                (alarm_id, machine_id, alarm_code, resolved_at),
            )

    def recent_events(self, limit: int = 50) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT received_at, machine_id, source, alarm_code, message,
                       severity, value, threshold, unit, metadata_json,
                       action, reason, alarm_id, priority_score
                FROM alarm_events
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        return [dict(row) for row in rows]

    def summary(self) -> dict:
        with self._connect() as connection:
            events = connection.execute("SELECT COUNT(*) FROM alarm_events").fetchone()[0]
            acknowledgements = connection.execute(
                "SELECT COUNT(*) FROM alarm_acknowledgements"
            ).fetchone()[0]
            resolutions = connection.execute(
                "SELECT COUNT(*) FROM alarm_resolutions"
            ).fetchone()[0]

        return {
            "database": str(self.db_path),
            "events_stored": events,
            "acknowledgements_stored": acknowledgements,
            "resolutions_stored": resolutions,
        }

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection
