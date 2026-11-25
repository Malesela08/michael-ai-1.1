import sqlite3
import datetime
from contextlib import closing

from corpus_callosum import CorpusCallosum

from .hub import create_hub

if __package__:
    from .edge_to_cloud_sync import _database_path, _event_id
else:
    from edge_to_cloud_sync import _database_path, _event_id

class CorpusCallosumBridge:
    def __init__(self, db_path=None, cloud_url='http://localhost:8000/api/v1/telemetry/ingest'):
        self.db_path = str(_database_path(db_path))
        self.cloud_url = cloud_url
        self.init_db()

    def init_db(self):
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            cursor = conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS telemetry_logs (
                    timestamp TEXT PRIMARY KEY,
                    node_id TEXT,
                    domain TEXT,
                    event_type TEXT,
                    confidence_score REAL,
                    status TEXT,
                    event_id TEXT
                )
            ''')
            columns = {
                row[1] for row in cursor.execute("PRAGMA table_info(telemetry_logs)")
            }
            if "event_id" not in columns:
                cursor.execute("ALTER TABLE telemetry_logs ADD COLUMN event_id TEXT")

            rows = cursor.execute(
                """
                SELECT timestamp, node_id, domain, event_type, confidence_score, status
                FROM telemetry_logs WHERE event_id IS NULL
                """
            ).fetchall()
            for row in rows:
                cursor.execute(
                    "UPDATE telemetry_logs SET event_id = ? WHERE timestamp = ?",
                    (_event_id(row), row[0]),
                )
            cursor.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS telemetry_event_id "
                "ON telemetry_logs(event_id)"
            )

    def route_intent(self, node_id, domain, event_type, confidence):
        """Buffer telemetry locally; synchronization runs separately."""
        timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
        status = "ALERT" if confidence > 0.85 else "NORMAL"

        row = (timestamp, node_id, domain, event_type, confidence, status)
        event_id = _event_id(row)
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT OR IGNORE INTO telemetry_logs
                    (timestamp, node_id, domain, event_type, confidence_score, status, event_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (*row, event_id),
            )
            cursor.execute(
                """
                SELECT timestamp, node_id, domain, event_type, confidence_score, status
                FROM telemetry_logs WHERE event_id = ?
                """,
                (event_id,),
            )
            row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Recorded telemetry event could not be read back.")

        print(f"[{timestamp}] [CORPUS CALLOSUM] Edge Local Log: {node_id} | Domain: {domain} | Event: {event_type} | Status: {status}")

if __name__ == "__main__":
    bridge = CorpusCallosumBridge()
    bridge.route_intent("EDGE_NODE_01", "Property_AI", "Perimeter_Breach", 0.92)


__all__ = ["CorpusCallosum", "CorpusCallosumBridge", "create_hub"]
