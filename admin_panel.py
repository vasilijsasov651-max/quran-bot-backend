import os
import json
import asyncio
import datetime
import requests
import aiosqlite
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

ADMIN_ID = int(os.environ.get("ADMIN_ID", "").strip() or "0")
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
WEBAPP_URL = os.environ.get("WEBAPP_URL", "https://vercel.app")
DB_PATH = "quran_app.db"

ALL_LANGS = ["ru", "en", "ar", "fa", "ur", "id", "ms", "uz", "kk", "tg", "tr", "az", "bn"]
MAX_POST_TITLE_LEN = 120
MAX_POST_DESC_LEN = 1500

admin_router = Router()


class AdminStates(StatesGroup):
    waiting_post_title = State()
    waiting_post_desc = State()
    waiting_broadcast = State()
    waiting_grant_id = State()


def admin_menu_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Поставить свой пост на сегодня", callback_data="adm_new_post")],
        [InlineKeyboardButton(text="🤲 Модерация Стены Дуа", callback_data="adm_mod_dua")],
        [InlineKeyboardButton(text="📊 Статистика приложения", callback_data="adm_stats")],
        [InlineKeyboardButton(text="📣 Сделать рассылку всем", callback_data="adm_broadcast")],
        [InlineKeyboardButton(text="🎁 Выдать безлимит (30 дней)", callback_data="adm_grant")],
    ])


def translate_post_all_langs(title_ru: str, desc_ru: str) -> dict:
    host = "generativelanguage.googleapis" + ".com"
    url = f"https://{host}/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_KEY}"

    prompt = f"""
Переведи этот исламский пост (заголовок и описание) на следующие 13 языков: {", ".join(ALL_LANGS)}.
Верни ТОЛЬКО валидный JSON без markdown-обёртки в формате:
{{"ru": {{"title": "...", "desc": "..."}}, "en": {{"title": "...", "desc": "..."}} ...}}
Каждый язык ОБЯЗАТЕЛЕН, не пропускай ни один.
Сохрани исламскую терминологию и смысл.

Заголовок: {title_ru}
Описание: {desc_ru}
""".strip()

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.3,
            "maxOutputTokens": 3000,
            "thinkingConfig": {"thinkingBudget": 0},
        },
    }

    fallback = {code: {"title": title_ru, "desc": desc_ru} for code in ALL_LANGS}

    try:
        res = requests.post(url, json=payload, timeout=30)
        data = res.json()
        if res.status_code != 200 or "candidates" not in data:
            err = data.get("error", {}).get("message", str(res.status_code))
            print(f"[admin_panel] translate API error: {err}")
            return fallback

        raw = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        raw = raw.replace("```json", "").replace("```", "").strip()
        parsed = json.loads(raw)

        if not isinstance(parsed, dict):
            print("[admin_panel] translate: parsed is not dict")
            return fallback

        result = {}
        for code in ALL_LANGS:
            entry = parsed.get(code)
            if isinstance(entry, dict) and entry.get("title") and entry.get("desc"):
                result[code] = {"title": str(entry["title"]), "desc": str(entry["desc"])}
            else:
                result[code] = {"title": title_ru, "desc": desc_ru}

        print(f"[admin_panel] translate OK: {len(result)}/{len(ALL_LANGS)} langs")
        return result

    except Exception as e:
        print(f"[admin_panel] translate exception: {e}")
        return fallback


@admin_router.message(Command("admin"))
async def open_admin_panel(message: Message, state: FSMContext):
    await state.clear()
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer(
        "🔐 <b>Панель управления приложением</b>\nВыберите действие:",
        parse_mode="HTML",
        reply_markup=admin_menu_kb(),
    )


@admin_router.callback_query(F.data == "adm_stats")
async def show_stats(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        return await callback.answer("Нет доступа", show_alert=True)
    await callback.answer()

    today_str = datetime.date.today().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        users_cnt = (await (await db.execute("SELECT COUNT(*) FROM users")).fetchone())[0]
        active_today = (await (await db.execute("SELECT COUNT(*) FROM users WHERE last_daily_bonus = ?", (today_str,))).fetchone())[0]
        questions_cnt = (await (await db.execute("SELECT COUNT(*) FROM chat_history")).fetchone())[0]
        duas_cnt = (await (await db.execute("SELECT COUNT(*) FROM dua_requests WHERE status = 'active'")).fetchone())[0]
        likes_cnt = (await (await db.execute("SELECT COUNT(*) FROM post_likes")).fetchone())[0]

    text = (
        f"📊 <b>Статистика проекта Nur & Quran:</b>\n\n"
        f"👥 Всего пользователей: <b>{users_cnt}</b> (сегодня активны: <b>{active_today}</b>)\n"
        f"📖 Вопросов задано ИИ: <b>{questions_cnt}</b>\n"
        f"❤️ Всего лайков постов: <b>{likes_cnt}</b>\n"
        f"🤲 Активных молитв на Стене Дуа: <b>{duas_cnt}</b>"
    )
    await callback.message.answer(text, parse_mode="HTML")


@admin_router.callback_query(F.data == "adm_mod_dua")
async def moderate_dua_list(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        return await callback.answer("Нет доступа", show_alert=True)
    await callback.answer()

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await (await db.execute(
            "SELECT id, author_name, target_name, request_text FROM dua_requests "
            "WHERE status = 'active' ORDER BY id DESC LIMIT 10"
        )).fetchall()

    if not rows:
        return await callback.message.answer("На Стене Дуа пока нет активных молитв.")

    for r in rows:
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🗑 Удалить молитву", callback_data=f"del_dua:{r['id']}")
        ]])
        await callback.message.answer(
            f"🤲 <b>#{r['id']}</b> (от {r['author_name']} за {r['target_name']}):\n{r['request_text']}",
            parse_mode="HTML",
            reply_markup=kb,
        )


@admin_router.callback_query(F.data.startswith("del_dua:"))
async def delete_dua_item(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        return await callback.answer("Нет доступа", show_alert=True)
    try:
        dua_id = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        return await callback.answer("Ошибка данных", show_alert=True)

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("UPDATE dua_requests SET status = 'deleted' WHERE id = ?", (dua_id,))
        await db.commit()
        rows_updated = cur.rowcount

    await callback.answer("Молитва удалена" if rows_updated else "Молитва не найдена")
    try:
        await callback.message.edit_text(
            f"🗑 Молитва #{dua_id} удалена со стены." if rows_updated
            else f"⚠️ Молитва #{dua_id} не найдена в базе."
        )
    except Exception:
        pass


@admin_router.callback_query(F.data == "adm_new_post")
async def start_new_post(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        return await callback.answer("Нет доступа", show_alert=True)
    await callback.answer()
    await state.set_state(AdminStates.waiting_post_title)
    await callback.message.answer(
        f"✍️ Введите <b>заголовок</b> поста на сегодня (на русском языке, до {MAX_POST_TITLE_LEN} символов):",
        parse_mode="HTML",
    )


@admin_router.message(AdminStates.waiting_post_title)
async def receive_post_title(message: Message, state: FSMContext):
    if not message.text:
        return await message.answer("Пожалуйста, отправьте текстовое сообщение (заголовок поста).")
    title = message.text.strip()
    if not title:
        return await message.answer("Заголовок не может быть пустым. Введите текст:")
    if len(title) > MAX_POST_TITLE_LEN:
        return await message.answer(f"Слишком длинный заголовок ({len(title)} > {MAX_POST_TITLE_LEN}). Сократите:")
    await state.update_data(title=title)
    await state.set_state(AdminStates.waiting_post_desc)
    await message.answer(
        f"📝 Теперь введите <b>основной текст</b> поста (на русском языке, до {MAX_POST_DESC_LEN} символов):",
        parse_mode="HTML",
    )


@admin_router.message(AdminStates.waiting_post_desc)
async def receive_post_desc(message: Message, state: FSMContext):
    if not message.text:
        return await message.answer("Пожалуйста, отправьте текстовое сообщение (текст поста).")
    desc = message.text.strip()
    if not desc:
        return await message.answer("Текст не может быть пустым. Введите текст:")
    if len(desc) > MAX_POST_DESC_LEN:
        return await message.answer(
            f"Слишком длинный текст ({len(desc)} > {MAX_POST_DESC_LEN}). Сократите:"
        )

    data = await state.get_data()
    title_ru = data.get("title", "")

    await message.answer("⏳ Перевожу пост на 13 языков и публикую...")

    translations = await asyncio.to_thread(translate_post_all_langs, title_ru, desc)

    today_str = datetime.date.today().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO custom_daily_posts (post_date, translations_json) VALUES (?, ?)",
            (today_str, json.dumps(translations, ensure_ascii=False)),
        )
        await db.commit()

    await state.clear()

    langs_ok = sum(1 for code in ALL_LANGS if translations.get(code, {}).get("title") == translations.get("ru", {}).get("title"))
    missing = [code for code in ALL_LANGS if translations.get(code, {}).get("title") == title_ru and code != "ru"]

    note = ""
    if missing:
        note = f"\n\n⚠️ Не переведено на: {', '.join(missing[:5])}{'…' if len(missing) > 5 else ''}"

    await message.answer(
        f"✅ <b>Пост на сегодня опубликован!</b> Он уже отображается на главном экране Mini App.{note}",
        parse_mode="HTML",
    )


@admin_router.callback_query(F.data == "adm_broadcast")
async def start_broadcast(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        return await callback.answer("Нет доступа", show_alert=True)
    await callback.answer()
    await state.set_state(AdminStates.waiting_broadcast)
    await callback.message.answer("📣 Отправьте текст сообщения для рассылки всем пользователям бота:")


@admin_router.message(AdminStates.waiting_broadcast)
async def send_broadcast(message: Message, state: FSMContext):
    text = message.text or message.caption or ""
    if not text.strip():
        return await message.answer("Отправьте текстовое сообщение для рассылки.")
    await state.clear()

    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🌙 Открыть приложение", web_app=WebAppInfo(url=WEBAPP_URL))
    ]])

    async with aiosqlite.connect(DB_PATH) as db:
        users = await (await db.execute("SELECT user_id FROM users")).fetchall()

    sent = 0
    for (uid,) in users:
        try:
            await message.bot.send_message(uid, text, reply_markup=kb)
            sent += 1
            await asyncio.sleep(0.05)
        except Exception:
            pass

    await message.answer(
        f"✅ Рассылка завершена! Доставлено: <b>{sent}</b> из <b>{len(users)}</b>.",
        parse_mode="HTML",
    )


@admin_router.callback_query(F.data == "adm_grant")
async def start_grant(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        return await callback.answer("Нет доступа", show_alert=True)
    await callback.answer()
    await state.set_state(AdminStates.waiting_grant_id)
    await callback.message.answer(
        "🎁 Введите числовой <b>Telegram ID</b> пользователя, которому нужно выдать безлимит на 30 дней и +100 ✨:",
        parse_mode="HTML",
    )


@admin_router.message(AdminStates.waiting_grant_id)
async def process_grant(message: Message, state: FSMContext):
    if not message.text:
        return await message.answer("Отправьте числовой ID текстом.")
    text = message.text.strip()
    if not text.isdigit():
        return await message.answer("Введите только цифры (ID пользователя).")

    uid = int(text)
    until = (datetime.date.today() + datetime.timedelta(days=30)).isoformat()

    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "UPDATE users SET unlimited_until = ?, internal_stars = internal_stars + 100 WHERE user_id = ?",
            (until, uid),
        )
        await db.commit()
        rows_updated = cursor.rowcount

    await state.clear()

    if rows_updated == 0:
        await message.answer(
            f"⚠️ Пользователь с ID <code>{uid}</code> не найден в базе. "
            f"Возможно, он ещё не открывал приложение.",
            parse_mode="HTML",
        )
    else:
        await message.answer(
            f"✅ Пользователю <code>{uid}</code> выдан безлимит до <b>{until}</b> и +100 ✨.",
            parse_mode="HTML",
        )
