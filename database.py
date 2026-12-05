from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
import aiosqlite


class Database:
    def __init__(self, db_path: str = "schedule.db") -> None:
        self.db_path = db_path

    async def init(self) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    event_date TEXT NOT NULL,
                    event_time TEXT NOT NULL,
                    notified INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            await db.commit()

    async def add_event(
        self,
        user_id: int,
        title: str,
        event_date: str,
        event_time: str,
        description: str = "",
    ) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """
                INSERT INTO events (user_id, title, description, event_date, event_time, notified)
                VALUES (?, ?, ?, ?, ?, 0)
                """,
                (user_id, title.strip(), description.strip(), event_date.strip(), event_time.strip()),
            )
            await db.commit()
            return cursor.lastrowid

    async def delete_event(self, event_id: int, user_id: Optional[int] = None) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            if user_id is not None:
                cursor = await db.execute(
                    "DELETE FROM events WHERE id = ? AND user_id = ?",
                    (event_id, user_id),
                )
            else:
                cursor = await db.execute(
                    "DELETE FROM events WHERE id = ?",
                    (event_id,),
                )
            await db.commit()
            return cursor.rowcount > 0

    async def get_events_by_date(self, target_date: str, user_id: Optional[int] = None) -> List[Dict[str, Any]]:
        query = "SELECT id, user_id, title, description, event_date, event_time, notified FROM events WHERE event_date = ?"
        params: List[Any] = [target_date]

        if user_id is not None:
            query += " AND user_id = ?"
            params.append(user_id)

        query += " ORDER BY event_time ASC, id ASC"

        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(query, params) as cursor:
                rows = await cursor.fetchall()
                return [dict(row) for row in rows]

    async def get_upcoming_events(
        self,
        from_date: Optional[str] = None,
        days_ahead: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        start_str = from_date or datetime.now().strftime("%Y-%m-%d")
        query = (
            "SELECT id, user_id, title, description, event_date, event_time, notified "
            "FROM events WHERE event_date >= ?"
        )
        params: List[Any] = [start_str]

        if days_ahead is not None:
            end_str = (datetime.strptime(start_str, "%Y-%m-%d") + timedelta(days=days_ahead)).strftime("%Y-%m-%d")
            query += " AND event_date <= ?"
            params.append(end_str)

        if user_id is not None:
            query += " AND user_id = ?"
            params.append(user_id)

        query += " ORDER BY event_date ASC, event_time ASC, id ASC"

        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(query, params) as cursor:
                rows = await cursor.fetchall()
                return [dict(row) for row in rows]