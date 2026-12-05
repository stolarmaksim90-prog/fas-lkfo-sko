import sqlite3
from datetime import date, datetime, timedelta
from typing import List, Optional, Tuple

DB_NAME = "schedule_bot.db"


def get_connection() -> sqlite3.Connection:
    return sqlite3.connect(DB_NAME)


def init_db() -> None:
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            daily_enabled INTEGER NOT NULL DEFAULT 1,
            daily_time TEXT NOT NULL DEFAULT '08:00',
            last_daily_sent_date TEXT NOT NULL DEFAULT ''
        )
    """)

    cur.execute("PRAGMA table_info(users)")
    columns = [row[1] for row in cur.fetchall()]
    if "last_daily_sent_date" not in columns:
        cur.execute("ALTER TABLE users ADD COLUMN last_daily_sent_date TEXT NOT NULL DEFAULT ''")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_date TEXT NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            title TEXT NOT NULL,
            location TEXT NOT NULL,
            description TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            event_id INTEGER NOT NULL,
            remind_at TEXT NOT NULL,
            is_sent INTEGER NOT NULL DEFAULT 0,
            UNIQUE(user_id, event_id, remind_at)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS faq (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            keywords TEXT NOT NULL
        )
    """)

    cur.execute("SELECT COUNT(*) FROM events")
    if cur.fetchone()[0] == 0:
        today_str = date.today().isoformat()
        tomorrow_str = (date.today() + timedelta(days=1)).isoformat()

        demo_events = [
            (
                today_str, "09:00", "10:30",
                "Утренний обзор распорядка дня",
                "Аудитория 204 / Онлайн",
                "Постановка целей на день, проверка расписания и уточнение приоритетов."
            ),
            (
                today_str, "11:00", "12:30",
                "Практика по разработке и сопровождению ПО",
                "Кабинет 312",
                "Проектирование функционала, работа с требованиями и проверка сценариев."
            ),
            (
                today_str, "15:00", "16:00",
                "Консультация и разбор вопросов",
                "Кабинет 108",
                "Ответы на вопросы по расписанию, формату занятий и оформлению работ."
            ),
            (
                tomorrow_str, "10:00", "11:30",
                "Рабочая встреча по проекту",
                "Аудитория 204",
                "Обсуждение промежуточных этапов разработки и тестирование функций."
            ),
        ]
        cur.executemany(
            """
            INSERT INTO events (event_date, start_time, end_time, title, location, description)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            demo_events,
        )

    cur.execute("SELECT COUNT(*) FROM faq")
    if cur.fetchone()[0] == 0:
        demo_faq = [
            (
                "Как посмотреть список мероприятий?",
                "Нажмите кнопку «Список мероприятий» в меню, затем выберите «Сегодня», «Завтра», «Все предстоящие» или откройте Mini App.",
                "список мероприятий расписание сегодня завтра предстоящие дата"
            ),
            (
                "Как узнать подробности о событии?",
                "Откройте список мероприятий и нажмите на нужное событие — бот покажет время, место/ссылку и подробное описание.",
                "информация детали описание место аудитория ссылка событие"
            ),
            (
                "Как работают напоминания и автооповещение?",
                "В карточке события можно выбрать напоминание заранее, а в разделе «Автооповещение» — настроить ежедневную рассылку.",
                "напоминание автооповещение рассылка время сводка"
            ),
        ]
        cur.executemany(
            "INSERT INTO faq (question, answer, keywords) VALUES (?, ?, ?)",
            demo_faq,
        )

    conn.commit()
    conn.close()


def add_user(user_id: int) -> None:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (user_id,))
    conn.commit()
    conn.close()


def get_user_settings(user_id: int) -> Tuple[int, str]:
    add_user(user_id)
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT daily_enabled, daily_time FROM users WHERE user_id = ?",
        (user_id,),
    )
    row = cur.fetchone()
    conn.close()
    return row if row else (1, "08:00")


def set_daily_enabled(user_id: int, enabled: int) -> None:
    add_user(user_id)
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE users SET daily_enabled = ? WHERE user_id = ?",
        (enabled, user_id),
    )
    conn.commit()
    conn.close()


def set_daily_time(user_id: int, new_time: str) -> None:
    add_user(user_id)
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE users SET daily_time = ? WHERE user_id = ?",
        (new_time, user_id),
    )
    conn.commit()
    conn.close()


def create_event(
    event_date: str,
    start_time: str,
    end_time: str,
    title: str,
    location: str,
    description: str,
) -> int:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO events (event_date, start_time, end_time, title, location, description)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (event_date, start_time, end_time, title, location, description),
    )
    new_id = cur.lastrowid
    conn.commit()
    conn.close()
    return int(new_id)


def delete_event(event_id: int) -> bool:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM reminders WHERE event_id = ?", (event_id,))
    cur.execute("DELETE FROM events WHERE id = ?", (event_id,))
    deleted = cur.rowcount > 0
    conn.commit()
    conn.close()
    return deleted


def get_events_by_date(target_date: str) -> List[Tuple]:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, event_date, start_time, end_time, title, location, description
        FROM events
        WHERE event_date = ?
        ORDER BY start_time ASC, id ASC
        """,
        (target_date,),
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def get_upcoming_events(from_date: Optional[str] = None) -> List[Tuple]:
    start_date = from_date or date.today().isoformat()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, event_date, start_time, end_time, title, location, description
        FROM events
        WHERE event_date >= ?
        ORDER BY event_date ASC, start_time ASC, id ASC
        """,
        (start_date,),
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def get_event_by_id(event_id: int) -> Optional[Tuple]:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, event_date, start_time, end_time, title, location, description
        FROM events
        WHERE id = ?
        """,
        (event_id,),
    )
    row = cur.fetchone()
    conn.close()
    return row


def get_all_faq() -> List[Tuple]:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, question, answer FROM faq ORDER BY id ASC")
    rows = cur.fetchall()
    conn.close()
    return rows


def get_faq_by_id(faq_id: int) -> Optional[Tuple]:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, question, answer FROM faq WHERE id = ?", (faq_id,))
    row = cur.fetchone()
    conn.close()
    return row


def find_faq_answer(user_query: str) -> Optional[Tuple[str, str]]:
    words = [w.lower() for w in user_query.split() if len(w) >= 3]
    if not words:
        return None

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT question, answer, keywords FROM faq")
    rows = cur.fetchall()
    conn.close()

    best_item = None
    best_score = 0

    for question, answer, keywords in rows:
        text_pool = f"{question.lower()} {answer.lower()} {keywords.lower()}"
        score = sum(1 for word in words if word in text_pool)
        if score > best_score:
            best_score = score
            best_item = (question, answer)

    return best_item if best_score > 0 else None


def create_reminder(user_id: int, event_id: int, minutes_before: int) -> Tuple[bool, str]:
    event = get_event_by_id(event_id)
    if not event:
        return False, "Мероприятие не найдено."

    _, ev_date, start_time, _, title, _, _ = event
    event_start = datetime.strptime(f"{ev_date} {start_time}", "%Y-%m-%d %H:%M")
    remind_dt = event_start - timedelta(minutes=minutes_before)

    if remind_dt <= datetime.now():
        return False, "Время напоминания уже прошло."

    remind_str = remind_dt.strftime("%Y-%m-%d %H:%M")
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT OR IGNORE INTO reminders (user_id, event_id, remind_at, is_sent)
        VALUES (?, ?, ?, 0)
        """,
        (user_id, event_id, remind_str),
    )
    inserted = cur.rowcount > 0
    conn.commit()
    conn.close()

    if inserted:
        return True, f"Напоминание о «{title}» поставлено на {remind_str}."
    return False, f"Напоминание на {remind_str} уже существует."


def get_user_reminders(user_id: int) -> List[Tuple]:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT r.id, r.remind_at, e.title, e.start_time
        FROM reminders r
        JOIN events e ON r.event_id = e.id
        WHERE r.user_id = ? AND r.is_sent = 0
        ORDER BY r.remind_at ASC
        """,
        (user_id,),
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def get_due_reminders(now_str: str) -> List[Tuple]:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT r.id, r.user_id, e.title, e.start_time, e.location
        FROM reminders r
        JOIN events e ON r.event_id = e.id
        WHERE r.is_sent = 0 AND r.remind_at <= ?
        """,
        (now_str,),
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def mark_reminder_sent(reminder_id: int) -> None:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE reminders SET is_sent = 1 WHERE id = ?", (reminder_id,))
    conn.commit()
    conn.close()


def get_users_for_daily_digest(current_date: str, current_hm: str) -> List[int]:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT user_id FROM users
        WHERE daily_enabled = 1
          AND daily_time <= ?
          AND last_daily_sent_date != ?
        """,
        (current_hm, current_date),
    )
    rows = [r[0] for r in cur.fetchall()]
    conn.close()
    return rows


def mark_daily_digest_sent(user_id: int, current_date: str) -> None:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE users SET last_daily_sent_date = ? WHERE user_id = ?",
        (current_date, user_id),
    )
    conn.commit()
    conn.close()