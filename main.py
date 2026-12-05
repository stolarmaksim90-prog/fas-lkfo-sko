import asyncio
from datetime import datetime, timedelta
import logging
import os
from pathlib import Path
from typing import Optional

from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup, WebAppInfo

from database import Database

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
WEBAPP_PORT = int(os.getenv("PORT") or os.getenv("WEBAPP_PORT", "8080"))
BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "webapp" / "index.html"

if not BOT_TOKEN:
    raise RuntimeError("Не задана переменная окружения BOT_TOKEN")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)
db = Database(str(BASE_DIR / "schedule.db"))


def main_keyboard() -> ReplyKeyboardMarkup:
    buttons = []
    if WEBAPP_URL:
        buttons.append(
            [KeyboardButton(text="📱 Открыть Mini App", web_app=WebAppInfo(url=WEBAPP_URL))]
        )
    buttons.append([KeyboardButton(text="📅 Сегодня"), KeyboardButton(text="📆 Завтра")])
    buttons.append([KeyboardButton(text="🗓 Все предстоящие")])
    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)


def format_events_text(title: str, events: list[dict]) -> str:
    if not events:
        return f"{title}\n\nСобытий пока нет."
    lines = [title, ""]
    for item in events:
        time_part = f"🕒 {item['event_time']} — " if item.get("event_time") else ""
        date_part = f"[{item['event_date']}] " if item.get("event_date") else ""
        desc_part = f"\n   _{item['description']}_" if item.get("description") else ""
        lines.append(f"• {date_part}{time_part}*{item['title']}*{desc_part}")
    return "\n".join(lines)


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    await message.answer(
        "Привет! Я помогу следить за распорядком дня и предстоящими событиями.",
        reply_markup=main_keyboard(),
    )


@router.message(F.text == "📅 Сегодня")
async def show_today(message: Message) -> None:
    today_str = datetime.now().strftime("%Y-%m-%d")
    events = await db.get_events_by_date(today_str)
    await message.answer(
        format_events_text(f"📅 События на сегодня ({today_str}):", events),
        parse_mode="Markdown",
    )


@router.message(F.text == "📆 Завтра")
async def show_tomorrow(message: Message) -> None:
    tomorrow_str = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    events = await db.get_events_by_date(tomorrow_str)
    await message.answer(
        format_events_text(f"📆 События на завтра ({tomorrow_str}):", events),
        parse_mode="Markdown",
    )


@router.message(F.text == "🗓 Все предстоящие")
async def show_upcoming(message: Message) -> None:
    today_str = datetime.now().strftime("%Y-%m-%d")
    events = await db.get_upcoming_events(from_date=today_str)
    await message.answer(
        format_events_text("🗓 Все предстоящие события:", events),
        parse_mode="Markdown",
    )


async def handle_index(request: web.Request) -> web.StreamResponse:
    if not INDEX_FILE.exists():
        return web.Response(status=404, text="Файл webapp/index.html не найден")
    return web.FileResponse(INDEX_FILE)


async def handle_get_events(request: web.Request) -> web.Response:
    period = request.query.get("period", "upcoming").strip().lower()
    specific_date: Optional[str] = request.query.get("date")
    today = datetime.now()
    today_str = today.strftime("%Y-%m-%d")
    tomorrow_str = (today + timedelta(days=1)).strftime("%Y-%m-%d")

    if specific_date:
        events = await db.get_events_by_date(specific_date)
    elif period == "today":
        events = await db.get_events_by_date(today_str)
    elif period == "tomorrow":
        events = await db.get_events_by_date(tomorrow_str)
    elif period == "month":
        events = await db.get_upcoming_events(from_date=today_str, days_ahead=30)
    else:
        # По умолчанию отдаём все предстоящие события с сегодняшнего дня
        events = await db.get_upcoming_events(from_date=today_str)

    return web.json_response({"events": events})


async def handle_create_event(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Некорректный JSON"}, status=400)

    title = str(data.get("title", "")).strip()
    event_date = str(data.get("event_date", "")).strip()
    event_time = str(data.get("event_time", "09:00")).strip()
    description = str(data.get("description", "")).strip()
    user_id = int(data.get("user_id") or 0)

    if not title or not event_date:
        return web.json_response(
            {"error": "Обязательны поля title и event_date (YYYY-MM-DD)"},
            status=400,
        )

    event_id = await db.add_event(
        user_id=user_id,
        title=title,
        event_date=event_date,
        event_time=event_time,
        description=description,
    )
    return web.json_response({"id": event_id, "status": "created"}, status=201)


async def handle_delete_event(request: web.Request) -> web.Response:
    event_id_raw = request.match_info.get("event_id", "")
    if not event_id_raw.isdigit():
        return web.json_response({"error": "Некорректный ID события"}, status=400)

    deleted = await db.delete_event(int(event_id_raw))
    if not deleted:
        return web.json_response({"error": "Событие не найдено"}, status=404)
    return web.json_response({"status": "deleted"})


async def start_web_server() -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/events", handle_get_events)
    app.router.add_post("/api/events", handle_create_event)
    app.router.add_delete("/api/events/{event_id}", handle_delete_event)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=WEBAPP_PORT)
    await site.start()
    logger.info("Mini App сервер запущен на порту %s", WEBAPP_PORT)
    return runner


async def main() -> None:
    await db.init()
    runner = await start_web_server()
    logger.info("Бот, БД и Mini App сервер запущены!")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())