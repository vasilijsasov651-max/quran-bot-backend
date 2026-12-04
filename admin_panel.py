import os
import datetime
import aiosqlite
import google.generativeai as genai
from aiogram import Router, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

ADMIN_IDS = [int(os.environ.get("ADMIN_ID", "0"))]
DB_PATH = "quran_app.db"

admin_router = Router()

class AdminStates(StatesGroup):
    waiting_for_post_text = State()

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

async def init_admin_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS custom_daily_posts (
                post_date TEXT PRIMARY KEY,
                translations_json TEXT
            )
        """)
        await db.commit()

@admin_router.message(Command("admin"))
async def cmd_admin(message: types.Message):
    if not is_admin(message.from_user.id):
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Поставить свой пост на сегодня", callback_data="adm_new_post")],
        [InlineKeyboardButton(text="🤲 Модерация Стены Дуа", callback_data="adm_mod_dua")],
        [InlineKeyboardButton(text="📊 Статистика приложения", callback_data="adm_stats")]
    ])
    await message.answer("🔐 **Панель управления приложением**\nВыберите действие:", reply_markup=kb, parse_mode="Markdown")

@admin_router.callback_query(F.data == "adm_new_post")
async def start_new_post(callback: types.CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        return
    await callback.message.answer(
        "✍️ Отправьте заголовок и текст поста на русском языке в формате:\n\n"
        "`Заголовок поста | Основной текст поздравления или напоминания`\n\n"
        "ИИ автоматически переведёт его на все 13 языков и поставит в главный баннер Mini App на сегодня!",
        parse_mode="Markdown"
    )
    await state.set_state(AdminStates.waiting_for_post_text)
    await callback.answer()

@admin_router.message(AdminStates.waiting_for_post_text)
async def save_custom_post(message: types.Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    if "|" not in message.text:
        await message.answer("⚠️ Разделите заголовок и текст знаком `|`. Попробуйте ещё раз.")
        return

    title_ru, desc_ru = [part.strip() for part in message.text.split("|", 1)]
    await message.answer("⏳ Перевожу пост на 13 языков через ИИ...")

    model = genai.GenerativeModel("gemini-2.5-flash")
    prompt = f"""
    Переведи заголовок и текст исламского поста на 13 языков: ar, en, fa, ur, id, ms, uz, ru, kk, tg, tr, az, bn.
    Верни СТРОГО валидный JSON без markdown-разметки:
    {{"ru": {{"title": "...", "desc": "..."}}, "en": {{"title": "...", "desc": "..."}}, "ar": {{"title": "...", "desc": "..."}}, "fa": {{"title": "...", "desc": "..."}}, "ur": {{"title": "...", "desc": "..."}}, "id": {{"title": "...", "desc": "..."}}, "ms": {{"title": "...", "desc": "..."}}, "uz": {{"title": "...", "desc": "..."}}, "kk": {{"title": "...", "desc": "..."}}, "tg": {{"title": "...", "desc": "..."}}, "tr": {{"title": "...", "desc": "..."}}, "az": {{"title": "...", "desc": "..."}}, "bn": {{"title": "...", "desc": "..."}}}}
    
    Оригинал (ru):
    Заголовок: {title_ru}
    Текст: {desc_ru}
    """
    res = model.generate_content(prompt)
    clean_json = res.text.replace("```json", "").replace("```", "").strip()
    
    today_str = datetime.date.today().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR REPLACE INTO custom_daily_posts (post_date, translations_json) VALUES (?, ?)", (today_str, clean_json))
        await db.commit()

    await state.clear()
    await message.answer("✅ Готово! Ваш пост опубликован в главном окне Mini App на всех 13 языках.")

@admin_router.callback_query(F.data == "adm_mod_dua")
async def moderate_dua(callback: types.CallbackQuery):
    if not is_admin(callback.from_user.id):
        return
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await (await db.execute("SELECT id, author_name, target_name, request_text FROM dua_wall ORDER BY id DESC LIMIT 5")).fetchall()

    if not rows:
        await callback.message.answer("На Стене Дуа пока нет записей.")
        return

    for r in rows:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Удалить запись", callback_data=f"del_dua:{r['id']}")]])
        await callback.message.answer(f"🆔 #{r['id']} | От: {r['author_name']} ({r['target_name']})\n📝 {r['request_text']}", reply_markup=kb)
    await callback.answer()

@admin_router.callback_query(F.data.startswith("del_dua:"))
async def delete_dua(callback: types.CallbackQuery):
    if not is_admin(callback.from_user.id):
        return
    dua_id = int(callback.data.split(":")[1])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM dua_wall WHERE id = ?", (dua_id,))
        await db.commit()
    await callback.message.edit_text(f"🗑 Запись #{dua_id} удалена со Стены Дуа.")

@admin_router.callback_query(F.data == "adm_stats")
async def show_stats(callback: types.CallbackQuery):
    if not is_admin(callback.from_user.id):
        return
    async with aiosqlite.connect(DB_PATH) as db:
        users_count = (await (await db.execute("SELECT COUNT(*) FROM users")).fetchone())[0]
        questions_count = (await (await db.execute("SELECT COUNT(*) FROM chat_history")).fetchone())[0]
        duas_count = (await (await db.execute("SELECT COUNT(*) FROM dua_wall")).fetchone())[0]

    await callback.message.answer(f"📊 **Статистика приложения:**\n\n👥 Пользователей: **{users_count}**\n📖 Вопросов к ИИ: **{questions_count}**\n🤲 Молитв на Стене Дуа: **{duas_count}**", parse_mode="Markdown")
    await callback.answer()
