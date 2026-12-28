import json
import sqlite3
from pathlib import Path
from typing import Any


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS videos (
                id TEXT PRIMARY KEY, original_name TEXT NOT NULL, source_path TEXT NOT NULL,
                status TEXT NOT NULL, metadata_json TEXT NOT NULL, error TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS clips (
                id TEXT PRIMARY KEY, video_id TEXT NOT NULL REFERENCES videos(id),
                start_time REAL NOT NULL, end_time REAL NOT NULL, path TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS highlight_jobs (
                video_id TEXT PRIMARY KEY REFERENCES videos(id), status TEXT NOT NULL,
                options_json TEXT NOT NULL, result_json TEXT, error TEXT,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""")

    def initialize_ingestion(self) -> None:
        with self._connect() as conn:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(videos)")}
            for name, definition in {"youtube_id": "TEXT", "progress": "INTEGER NOT NULL DEFAULT 0",
                                     "stage": "TEXT NOT NULL DEFAULT 'queued'"}.items():
                if name not in columns:
                    conn.execute(f"ALTER TABLE videos ADD COLUMN {name} {definition}")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS video_youtube_id ON videos(youtube_id)")
            conn.execute("""CREATE TABLE IF NOT EXISTS workflows (
                video_id TEXT PRIMARY KEY REFERENCES videos(id), thread_id TEXT NOT NULL,
                status TEXT NOT NULL, stage TEXT NOT NULL, options_json TEXT NOT NULL, error TEXT,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS livestreams (
                video_id TEXT PRIMARY KEY REFERENCES videos(id), status TEXT NOT NULL,
                stop_requested INTEGER NOT NULL DEFAULT 0)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS templates (
                name TEXT PRIMARY KEY, options_json TEXT NOT NULL)""")

    def add_livestream(self, video_id: str) -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO livestreams (video_id,status) VALUES (?, 'capturing')", (video_id,))

    def livestream_status(self, video_id: str, status: str) -> None:
        with self._connect() as conn:
            conn.execute('UPDATE livestreams SET status=? WHERE video_id=?', (status,video_id))

    def get_livestream(self, video_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute('SELECT * FROM livestreams WHERE video_id=?', (video_id,)).fetchone()
        return dict(row) if row else None

    def stop_livestream(self, video_id: str) -> bool:
        with self._connect() as conn:
            return conn.execute("UPDATE livestreams SET stop_requested=1 WHERE video_id=? AND status='capturing'", (video_id,)).rowcount == 1

    def livestream_stopped(self, video_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute('SELECT stop_requested FROM livestreams WHERE video_id=?', (video_id,)).fetchone()
        return bool(row and row[0])

    def get_workflow(self, video_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute('SELECT * FROM workflows WHERE video_id=?', (video_id,)).fetchone()
        if row is None:
            return {'video_id': video_id, 'status': 'not_started', 'stage': 'not_started'}
        result = dict(row)
        result['options'] = json.loads(result.pop('options_json'))
        return result

    def claim_workflow(self, video_id: str, thread_id: str, options: dict) -> bool:
        with self._connect() as conn:
            return conn.execute("""INSERT INTO workflows (video_id, thread_id, status, stage, options_json)
                VALUES (?, ?, 'queued', 'queued', ?) ON CONFLICT(video_id) DO UPDATE SET
                status='queued', error=NULL, updated_at=CURRENT_TIMESTAMP WHERE workflows.status='failed'""",
                (video_id, thread_id, json.dumps(options))).rowcount == 1

    def workflow_status(self, video_id: str, status: str, stage: str, error: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute('UPDATE workflows SET status=?, stage=?, error=?, updated_at=CURRENT_TIMESTAMP WHERE video_id=?',
                         (status, stage, error, video_id))

    def save_template(self, name: str, options: dict) -> None:
        with self._connect() as conn:
            conn.execute('INSERT INTO templates VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET options_json=excluded.options_json',
                         (name, json.dumps(options)))

    def list_templates(self) -> list[dict]:
        with self._connect() as conn:
            return [{'name': row['name'], 'options': json.loads(row['options_json'])} for row in conn.execute('SELECT * FROM templates ORDER BY name')]

    def claim_ingestion(self, video_id: str, youtube_id: str, url: str, source: Path) -> tuple[dict, bool]:
        with self._connect() as conn:
            cursor = conn.execute("""INSERT OR IGNORE INTO videos
                (id, original_name, source_path, status, metadata_json, youtube_id)
                VALUES (?, ?, ?, 'queued', ?, ?)""",
                (video_id, youtube_id, str(source), json.dumps({'url': url, 'duration': 0, 'width': 0, 'height': 0}), youtube_id))
            row = conn.execute("SELECT id FROM videos WHERE youtube_id=?", (youtube_id,)).fetchone()
        return self.get_video(row['id']), cursor.rowcount == 1

    def update_metadata(self, video_id: str, metadata: dict) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE videos SET metadata_json=?, original_name=? WHERE id=?",
                         (json.dumps(metadata), metadata.get('title', video_id), video_id))

    def progress(self, video_id: str, stage: str, value: int) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE videos SET stage=?, progress=? WHERE id=?", (stage, value, video_id))

    def list_videos(self) -> list[dict]:
        with self._connect() as conn:
            ids = [row['id'] for row in conn.execute("SELECT id FROM videos ORDER BY created_at DESC, rowid DESC LIMIT 100")]
        return [self.get_video(video_id) for video_id in ids]

    def retry_video(self, video_id: str) -> bool:
        with self._connect() as conn:
            return conn.execute("UPDATE videos SET status='queued', error=NULL WHERE id=? AND status='failed'", (video_id,)).rowcount == 1

    def recover_interrupted(self) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE videos SET status='failed', error='Processing interrupted; retry to resume' WHERE status IN ('queued', 'processing')")
            conn.execute("UPDATE livestreams SET status='failed' WHERE status='capturing'")
            conn.execute("UPDATE workflows SET status='failed', error='Workflow interrupted; retry to resume' WHERE status IN ('queued', 'processing')")
            conn.execute("UPDATE highlight_jobs SET status='failed', error='Analysis interrupted; retry to resume' WHERE status='processing'")

    def list_clips(self, video_id: str) -> list[dict]:
        with self._connect() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM clips WHERE video_id=? ORDER BY created_at, rowid", (video_id,))]

    def claim_highlights(self, video_id: str, options: dict[str, Any]) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("""INSERT INTO highlight_jobs (video_id, status, options_json)
                VALUES (?, 'processing', ?) ON CONFLICT(video_id) DO UPDATE SET
                status='processing', options_json=excluded.options_json, result_json=NULL,
                error=NULL, updated_at=CURRENT_TIMESTAMP WHERE highlight_jobs.status != 'processing'""",
                (video_id, json.dumps(options)))
            return cursor.rowcount == 1

    def finish_highlights(self, video_id: str, result: dict[str, Any] | None = None,
                          error: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute("""UPDATE highlight_jobs SET status=?, result_json=?, error=?,
                         updated_at=CURRENT_TIMESTAMP WHERE video_id=?""",
                         ('failed' if error else 'ready', json.dumps(result) if result is not None else None,
                          error, video_id))

    def get_highlights(self, video_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM highlight_jobs WHERE video_id=?", (video_id,)).fetchone()
        if row is None:
            return {"video_id": video_id, "status": "not_started", "highlights": [], "error": None}
        item = dict(row)
        item["options"] = json.loads(item.pop("options_json"))
        result = item.pop("result_json")
        item.update(json.loads(result) if result else {"highlights": []})
        return item

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def add_video(self, video_id: str, name: str, source: Path, metadata: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO videos (id, original_name, source_path, status, metadata_json) VALUES (?, ?, ?, 'queued', ?)",
                         (video_id, name, str(source), json.dumps(metadata)))

    def set_status(self, video_id: str, status: str, error: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE videos SET status=?, error=? WHERE id=?", (status, error, video_id))

    def get_video(self, video_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM videos WHERE id=?", (video_id,)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["metadata"] = json.loads(item.pop("metadata_json"))
        return item

    def add_clip(self, clip_id: str, video_id: str, start: float, end: float, path: Path) -> None:
        with self._connect() as conn:
            conn.execute("INSERT OR IGNORE INTO clips (id, video_id, start_time, end_time, path) VALUES (?, ?, ?, ?, ?)",
                         (clip_id, video_id, start, end, str(path)))

    def get_clip(self, clip_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone()
        return dict(row) if row else None
