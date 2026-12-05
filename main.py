import asyncio
import os
from datetime import date, datetime, timedelta
from pathlib import Path

from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import (
    Message,
    CallbackQuery,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    WebAppInfo,
)
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from dotenv import load_dotenv

from database import (
    init_db,
    add_user,
    get_user_settings,
    set_daily_enabled,
    set_daily_time,
    create_event,
    delete_event,
    get_events_by_date,
    get_upcoming_events,
    get_event_by_id,
    get_all_faq,
    get_faq_by_id,
    find_faq_answer,
    create_reminder,
    get_user_reminders,
    get_due_reminders,
    mark_reminder_sent,
    get_users_for_daily_digest,
    mark_daily_digest_sent,
)

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
WEBAPP_URL = (os.getenv("WEBAPP_URL") or "").strip()
WEBAPP_PORT = int(os.getenv("PORT") or os.getenv("WEBAPP_PORT") or "8080")

if not BOT_TOKEN:
    raise RuntimeError("Не найден BOT_TOKEN в файле .env или переменных окружения!")

BASE_DIR = Path(__file__).resolve().parent
WEBAPP_INDEX = BASE_DIR / "webapp" / "index.html"

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

user_waiting_faq = set()
user_waiting_custom_time = set()


def main_menu() -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="📅 Список мероприятий"), KeyboardButton(text="❓ Ответы на вопросы")],
        [KeyboardButton(text="⏰ Напоминания"), KeyboardButton(text="⚙️ Автооповещение")],
    ]
    if WEBAPP_URL.startswith("https://"):
        rows.append([KeyboardButton(text="📱 Открыть Mini App", web_app=WebAppInfo(url=WEBAPP_URL))])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def period_keyboard() -> InlineKeyboardMarkup:
    today_str = date.today().isoformat()
    tomorrow_str = (date.today() + timedelta(days=1)).isoformat()
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Сегодня", callback_data=f"day:{today_str}"),
                InlineKeyboardButton(text="Завтра", callback_data=f"day:{tomorrow_str}"),
            ],
            [
                InlineKeyboardButton(text="🗓 Все предстоящие", callback_data="upcoming"),
            ],
        ]
    )


def events_keyboard(events: list, show_date: bool = False) -> InlineKeyboardMarkup:
    rows = []
    for ev in events:
        ev_id, ev_date, start_t, end_t, title, _, _ = ev
        prefix = f"{ev_date} " if show_date else ""
        rows.append([
            InlineKeyboardButton(
                text=f"{prefix}{start_t}–{end_t} | {title}",
                callback_data=f"ev:{ev_id}",
            )
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def event_card_keyboard(event_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔔 За 15 мин", callback_data=f"rem:{event_id}:15"),
                InlineKeyboardButton(text="🔔 За 30 мин", callback_data=f"rem:{event_id}:30"),
                InlineKeyboardButton(text="🔔 За 60 мин", callback_data=f"rem:{event_id}:60"),
            ]
        ]
    )


def faq_keyboard() -> InlineKeyboardMarkup:
    items = get_all_faq()
    rows = [
        [InlineKeyboardButton(text=q, callback_data=f"faq:{faq_id}")]
        for faq_id, q, _ in items
    ]
    rows.append([InlineKeyboardButton(text="✍️ Написать свой вопрос", callback_data="faq_ask")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def daily_keyboard(enabled: int) -> InlineKeyboardMarkup:
    toggle_btn = (
        InlineKeyboardButton(text="🔕 Выключить", callback_data="daily_toggle:0")
        if enabled
        else InlineKeyboardButton(text="🔔 Включить", callback_data="daily_toggle:1")
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [toggle_btn],
            [
                InlineKeyboardButton(text="08:00", callback_data="daily_time:08:00"),
                InlineKeyboardButton(text="09:00", callback_data="daily_time:09:00"),
                InlineKeyboardButton(text="20:00", callback_data="daily_time:20:00"),
            ],
            [
                InlineKeyboardButton(text="✏️ Своё время (ЧЧ:ММ)", callback_data="daily_custom_time"),
            ],
        ]
    )


def format_daily_digest(target_date: str, events: list) -> str:
    if not events:
        return f"☀️ <b>Ежедневное оповещение на {target_date}</b>\n\nНа сегодня мероприятий нет."

    lines = [f"☀️ <b>Ежедневное оповещение на {target_date}</b>\n"]
    for i, ev in enumerate(events, start=1):
        _, _, start_t, end_t, title, location, _ = ev
        lines.append(f"{i}. <b>{start_t}–{end_t}</b> — {title} ({location})")
    return "\n".join(lines)


def clear_states(user_id: int) -> None:
    user_waiting_faq.discard(user_id)
    user_waiting_custom_time.discard(user_id)


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    clear_states(message.from_user.id)
    add_user(message.from_user.id)
    await message.answer(
        f"Привет, {message.from_user.first_name}! 👋\n"
        "Я бот оповещения о распорядке дня. Выбери раздел в меню ниже:",
        reply_markup=main_menu(),
    )


@dp.message(F.text == "📅 Список мероприятий")
async def show_period_choice(message: Message) -> None:
    clear_states(message.from_user.id)
    await message.answer("Выбери период:", reply_markup=period_keyboard())


@dp.callback_query(F.data.startswith("day:"))
async def show_events_for_day(callback: CallbackQuery) -> None:
    target_date = callback.data.split(":", 1)[1]
    events = get_events_by_date(target_date)

    if not events:
        await callback.message.edit_text(
            f"📅 На {target_date} мероприятий нет.",
            reply_markup=period_keyboard(),
        )
        await callback.answer()
        return

    lines = [f"📅 <b>Мероприятия на {target_date}:</b>\n"]
    for i, ev in enumerate(events, start=1):
        _, _, start_t, end_t, title, location, _ = ev
        lines.append(f"{i}. <b>{start_t}–{end_t}</b> — {title} ({location})")
    lines.append("\nНажми на мероприятие ниже, чтобы открыть карточку и поставить напоминание:")

    await callback.message.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=events_keyboard(events, show_date=False),
    )
    await callback.answer()


@dp.callback_query(F.data == "upcoming")
async def show_upcoming_menu(callback: CallbackQuery) -> None:
    today_str = date.today().isoformat()
    events = get_upcoming_events(today_str)

    if not events:
        await callback.message.edit_text(
            "🗓 Предстоящих мероприятий нет.",
            reply_markup=period_keyboard(),
        )
        await callback.answer()
        return

    lines = ["🗓 <b>Все предстоящие мероприятия:</b>\n"]
    for i, ev in enumerate(events, start=1):
        _, ev_date, start_t, end_t, title, location, _ = ev
        lines.append(f"{i}. <b>{ev_date}</b> · <b>{start_t}–{end_t}</b> — {title} ({location})")
    lines.append("\nНажми на мероприятие ниже, чтобы открыть карточку и поставить напоминание:")

    await callback.message.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=events_keyboard(events, show_date=True),
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("ev:"))
async def show_event_details(callback: CallbackQuery) -> None:
    event_id = int(callback.data.split(":", 1)[1])
    ev = get_event_by_id(event_id)
    if not ev:
        await callback.answer("Событие не найдено", show_alert=True)
        return

    _, ev_date, start_t, end_t, title, location, description = ev
    text = (
        f"📌 <b>{title}</b>\n\n"
        f"🗓 <b>Дата:</b> {ev_date}\n"
        f"🕒 <b>Время:</b> {start_t} – {end_t}\n"
        f"📍 <b>Место:</b> {location}\n"
        f"📝 <b>Описание:</b> {description}\n\n"
        f"<i>Выбери, за сколько минут напомнить о начале:</i>"
    )
    await callback.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=event_card_keyboard(event_id),
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("rem:"))
async def set_event_reminder(callback: CallbackQuery) -> None:
    _, event_id_str, minutes_str = callback.data.split(":")
    ok, msg = create_reminder(callback.from_user.id, int(event_id_str), int(minutes_str))
    await callback.answer(msg, show_alert=not ok)
    if ok:
        await callback.message.answer(f"✅ {msg}")


@dp.message(F.text == "⏰ Напоминания")
async def show_my_reminders(message: Message) -> None:
    clear_states(message.from_user.id)
    reminders = get_user_reminders(message.from_user.id)

    if not reminders:
        await message.answer(
            "⏰ Активных напоминаний пока нет.\n"
            "Открой любое мероприятие в «📅 Список мероприятий», чтобы поставить напоминание.",
            reply_markup=main_menu(),
        )
        return

    lines = ["⏰ <b>Твои активные напоминания:</b>\n"]
    for _, remind_at, title, start_time in reminders:
        lines.append(f"• <b>{remind_at}</b> — «{title}» (начало в {start_time})")

    await message.answer("\n".join(lines), parse_mode="HTML", reply_markup=main_menu())


@dp.message(F.text == "⚙️ Автооповещение")
async def show_daily_settings(message: Message) -> None:
    clear_states(message.from_user.id)
    enabled, notify_time = get_user_settings(message.from_user.id)
    status = "включено ✅" if enabled else "выключено ❌"
    await message.answer(
        f"⚙️ <b>Автоматическое ежедневное оповещение</b>\n\n"
        f"• Статус: <b>{status}</b>\n"
        f"• Время отправки: <b>{notify_time}</b>",
        parse_mode="HTML",
        reply_markup=daily_keyboard(enabled),
    )


@dp.callback_query(F.data.startswith("daily_toggle:"))
async def toggle_daily(callback: CallbackQuery) -> None:
    enabled_val = int(callback.data.split(":", 1)[1])
    set_daily_enabled(callback.from_user.id, enabled_val)
    enabled, notify_time = get_user_settings(callback.from_user.id)
    status = "включено ✅" if enabled else "выключено ❌"
    await callback.message.edit_text(
        f"⚙️ <b>Автоматическое ежедневное оповещение</b>\n\n"
        f"• Статус: <b>{status}</b>\n"
        f"• Время отправки: <b>{notify_time}</b>",
        parse_mode="HTML",
        reply_markup=daily_keyboard(enabled),
    )
    await callback.answer("Сохранено")


@dp.callback_query(F.data.startswith("daily_time:"))
async def change_daily_time(callback: CallbackQuery) -> None:
    new_time = callback.data.split(":", 1)[1]
    set_daily_time(callback.from_user.id, new_time)
    enabled, notify_time = get_user_settings(callback.from_user.id)
    status = "включено ✅" if enabled else "выключено ❌"
    await callback.message.edit_text(
        f"⚙️ <b>Автоматическое ежедневное оповещение</b>\n\n"
        f"• Статус: <b>{status}</b>\n"
        f"• Время отправки: <b>{notify_time}</b>",
        parse_mode="HTML",
        reply_markup=daily_keyboard(enabled),
    )
    await callback.answer(f"Время установлено: {new_time}")


@dp.callback_query(F.data == "daily_custom_time")
async def ask_custom_time(callback: CallbackQuery) -> None:
    clear_states(callback.from_user.id)
    user_waiting_custom_time.add(callback.from_user.id)
    await callback.message.edit_text(
        "✏️ Введи время в формате <b>ЧЧ:ММ</b> (например, <code>07:30</code> или <code>18:15</code>):",
        parse_mode="HTML",
    )
    await callback.answer()


@dp.message(F.text == "❓ Ответы на вопросы")
async def show_faq_menu(message: Message) -> None:
    clear_states(message.from_user.id)
    await message.answer(
        "❓ <b>Ответы на вопросы</b>\n\nВыбери вопрос кнопкой или нажми «Написать свой вопрос»:",
        parse_mode="HTML",
        reply_markup=faq_keyboard(),
    )


@dp.callback_query(F.data.startswith("faq:"))
async def show_faq_answer(callback: CallbackQuery) -> None:
    faq_id = int(callback.data.split(":", 1)[1])
    item = get_faq_by_id(faq_id)
    if not item:
        await callback.answer("Ответ не найден", show_alert=True)
        return

    _, question, answer = item
    await callback.message.edit_text(
        f"❓ <b>{question}</b>\n\n💡 {answer}",
        parse_mode="HTML",
        reply_markup=faq_keyboard(),
    )
    await callback.answer()


@dp.callback_query(F.data == "faq_ask")
async def ask_custom_question(callback: CallbackQuery) -> None:
    clear_states(callback.from_user.id)
    user_waiting_faq.add(callback.from_user.id)
    await callback.message.edit_text(
        "✍️ Напиши свой вопрос или ключевые слова (например: <i>расписание</i>, <i>место</i>, <i>напоминание</i>):",
        parse_mode="HTML",
    )
    await callback.answer()


@dp.message(F.text)
async def handle_text_input(message: Message) -> None:
    user_id = message.from_user.id
    text = (message.text or "").strip()

    if user_id in user_waiting_custom_time:
        user_waiting_custom_time.discard(user_id)
        try:
            parsed = datetime.strptime(text, "%H:%M")
            formatted = parsed.strftime("%H:%M")
        except ValueError:
            await message.answer(
                "❌ Неверный формат времени. Введи в формате <b>ЧЧ:ММ</b>, например <code>08:30</code>.",
                parse_mode="HTML",
                reply_markup=main_menu(),
            )
            return

        set_daily_time(user_id, formatted)
        enabled, _ = get_user_settings(user_id)
        status = "включено ✅" if enabled else "выключено ❌"
        await message.answer(
            f"✅ Время ежедневного оповещения обновлено на <b>{formatted}</b> (статус: {status}).",
            parse_mode="HTML",
            reply_markup=daily_keyboard(enabled),
        )
        return

    if user_id in user_waiting_faq:
        user_waiting_faq.discard(user_id)
        found = find_faq_answer(text)

        if found:
            question, answer = found
            await message.answer(
                f"💡 <b>{question}</b>\n\n{answer}",
                parse_mode="HTML",
                reply_markup=faq_keyboard(),
            )
        else:
            await message.answer(
                "По твоему запросу пока нет точного ответа. Выбери вопрос из списка:",
                reply_markup=faq_keyboard(),
            )


async def background_notifications() -> None:
    now = datetime.now()
    current_date = now.date().isoformat()
    current_hm = now.strftime("%H:%M")
    current_full_hm = now.strftime("%Y-%m-%d %H:%M")

    due = get_due_reminders(current_full_hm)
    for rem_id, user_id, title, start_time, location in due:
        try:
            await bot.send_message(
                user_id,
                f"🔔 <b>Напоминание!</b>\n\n"
                f"📌 <b>{title}</b>\n"
                f"🕒 Начало в <b>{start_time}</b>\n"
                f"📍 {location}",
                parse_mode="HTML",
            )
            mark_reminder_sent(rem_id)
        except Exception as err:
            print(f"Ошибка отправки напоминания пользователю {user_id}: {err}")

    users_ids = get_users_for_daily_digest(current_date, current_hm)
    if users_ids:
        today_events = get_events_by_date(current_date)
        digest_text = format_daily_digest(current_date, today_events)
        for uid in users_ids:
            try:
                await bot.send_message(uid, digest_text, parse_mode="HTML")
                mark_daily_digest_sent(uid, current_date)
            except Exception as err:
                print(f"Ошибка отправки автооповещения пользователю {uid}: {err}")


# ==================== ВЕБ-СЕРВЕР ДЛЯ MINI APP ====================
async def handle_index(request: web.Request) -> web.Response:
    if not WEBAPP_INDEX.exists():
        return web.Response(text="Файл webapp/index.html не найден", status=404)
    return web.FileResponse(WEBAPP_INDEX)


async def api_get_events(request: web.Request) -> web.Response:
    day_mode = request.query.get("day", "upcoming")
    today_str = date.today().isoformat()

    if day_mode == "tomorrow":
        target_date = (date.today() + timedelta(days=1)).isoformat()
        rows = get_events_by_date(target_date)
        label_date = target_date
    elif day_mode == "today":
        rows = get_events_by_date(today_str)
        label_date = today_str
    else:
        rows = get_upcoming_events(today_str)
        label_date = today_str

    events_payload = [
        {
            "id": r[0],
            "event_date": r[1],
            "start_time": r[2],
            "end_time": r[3],
            "title": r[4],
            "location": r[5],
            "description": r[6],
        }
        for r in rows
    ]
    return web.json_response({"date": label_date, "events": events_payload})


async def api_create_event(request: web.Request) -> web.Response:
    data = await request.json()
    title = (data.get("title") or "").strip()
    event_date = (data.get("event_date") or "").strip()
    start_time = (data.get("start_time") or "").strip()
    end_time = (data.get("end_time") or "").strip()
    location = (data.get("location") or "Не указано").strip()
    description = (data.get("description") or "Без описания").strip()

    if not title or not event_date or not start_time or not end_time:
        return web.json_response({"ok": False, "message": "Не заполнены обязательные поля."}, status=400)

    new_id = create_event(event_date, start_time, end_time, title, location, description)
    return web.json_response({"ok": True, "id": new_id})


async def api_delete_event(request: web.Request) -> web.Response:
    event_id_raw = request.match_info.get("event_id", "")
    if not event_id_raw.isdigit():
        return web.json_response({"ok": False, "message": "Некорректный ID"}, status=400)

    deleted = delete_event(int(event_id_raw))
    if not deleted:
        return web.json_response({"ok": False, "message": "Событие не найдено"}, status=404)
    return web.json_response({"ok": True})


async def api_get_faq(request: web.Request) -> web.Response:
    rows = get_all_faq()
    faq_payload = [{"id": r[0], "question": r[1], "answer": r[2]} for r in rows]
    return web.json_response({"faq": faq_payload})


async def api_create_reminder(request: web.Request) -> web.Response:
    data = await request.json()
    user_id = int(data.get("user_id", 0))
    event_id = int(data.get("event_id", 0))
    minutes = int(data.get("minutes", 15))

    if not user_id:
        return web.json_response({"ok": False, "message": "Не удалось определить пользователя Telegram."})

    ok, msg = create_reminder(user_id, event_id, minutes)
    return web.json_response({"ok": ok, "message": msg})


async def api_user_data(request: web.Request) -> web.Response:
    user_id = int(request.query.get("user_id", "0"))
    if not user_id:
        return web.json_response({"daily_enabled": 1, "daily_time": "08:00", "reminders": []})

    enabled, notify_time = get_user_settings(user_id)
    rem_rows = get_user_reminders(user_id)
    reminders_payload = [
        {"id": r[0], "remind_at": r[1], "title": r[2], "start_time": r[3]}
        for r in rem_rows
    ]
    return web.json_response({
        "daily_enabled": enabled,
        "daily_time": notify_time,
        "reminders": reminders_payload,
    })


async def api_save_settings(request: web.Request) -> web.Response:
    data = await request.json()
    user_id = int(data.get("user_id", 0))
    if not user_id:
        return web.json_response({"ok": False})

    enabled = 1 if data.get("daily_enabled") else 0
    daily_time = (data.get("daily_time") or "08:00").strip()
    set_daily_enabled(user_id, enabled)
    set_daily_time(user_id, daily_time)
    return web.json_response({"ok": True})


async def start_web_server() -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/events", api_get_events)
    app.router.add_post("/api/events", api_create_event)
    app.router.add_delete("/api/events/{event_id}", api_delete_event)
    app.router.add_get("/api/faq", api_get_faq)
    app.router.add_post("/api/reminders", api_create_reminder)
    app.router.add_get("/api/user_data", api_user_data)
    app.router.add_post("/api/settings", api_save_settings)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", WEBAPP_PORT)
    await site.start()
    print(f"Веб-сервер Mini App запущен на порту {WEBAPP_PORT}")
    return runner


async def main() -> None:
    init_db()
    web_runner = await start_web_server()

    scheduler = AsyncIOScheduler()
    scheduler.add_job(background_notifications, "interval", seconds=30)
    scheduler.start()

    print("Бот, БД, планировщик и Mini App сервер запущены!")
    try:
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown()
        await web_runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())