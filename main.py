import os
import datetime
import asyncio
import aiosqlite
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import LabeledPrice, WebAppInfo, InlineKeyboardMarkup, InlineKeyboardButton

from quran_mentor import ask_quran_mentor, generate_personal_dua
from daily_card import get_daily_content
from admin_panel import admin_router, init_admin_db

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
WEBAPP_URL = os.environ.get("WEBAPP_URL", "https://" + "vercel.app")
DB_PATH = "quran_app.db"
DAILY_FREE_LIMIT = 3

SERVICES_CATALOG = {
    "pack_5": {"title": "Пакет +5 вопросов", "description": "5 дополнительных обращений к знатоку Корана + 20 звёзд.", "stars": 30, "questions_add": 5, "bonus_stars": 20},
    "unlimited_30d": {"title": "Безлимит на 30 дней", "description": "Неограниченное общение со знатоком Корана на 30 дней + 100 звёзд.", "stars": 150, "days_add": 30, "bonus_stars": 100},
    "dua_standard": {"title": "Персональное Дуа по Корану", "description": "Составление личной мольбы на арабском с транскрипцией и переводом.", "stars": 25, "bonus_stars": 15},
    "dua_community": {"title": "Личное Дуа + Молитва сообщества", "description": "Персональное Дуа + публикация на Стене Дуа на 7 дней.", "stars": 60, "bonus_stars": 40}
}

BUTTON_LABELS = {
    "ru": {"open": "🌙 Открыть приложение", "like": "❤️ Нравится (+5 ✨)"},
    "en": {"open": "🌙 Open App", "like": "❤️ Like (+5 ✨)"},
    "ar": {"open": "🌙 افتح التطبيق", "like": "❤️ أعجبني (+5 ✨)"},
    "fa": {"open": "🌙 باز کردن برنامه", "like": "❤️ پسندیدم (+5 ✨)"},
    "ur": {"open": "🌙 ایپ کھولیں", "like": "❤️ پسند کریں (+5 ✨)"},
    "id": {"open": "🌙 Buka Aplikasi", "like": "❤️ Suka (+5 ✨)"},
    "ms": {"open": "🌙 Buka Aplikasi", "like": "❤️ Suka (+5 ✨)"},
    "uz": {"open": "🌙 Ilovani ochish", "like": "❤️ Yoqdi (+5 ✨)"},
    "kk": {"open": "🌙 Қосымшаны ашу", "like": "❤️ Ұнады (+5 ✨)"},
    "tg": {"open": "🌙 Кушодани барнома", "like": "❤️ Маъқул (+5 ✨)"},
    "tr": {"open": "🌙 Uygulamayı Aç", "like": "❤️ Beğen (+5 ✨)"},
    "az": {"open": "🌙 Tətbiqi aç", "like": "❤️ Bəyəndim (+5 ✨)"},
    "bn": {"open": "🌙 অ্যাপ খুলুন", "like": "❤️ পছন্দ (+5 ✨)"}
}

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
dp.include_router(admin_router)

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                name TEXT DEFAULT '',
                age INTEGER DEFAULT 25,
                lang TEXT DEFAULT 'ru',
                day_offset INTEGER DEFAULT 0,
                internal_stars INTEGER DEFAULT 10,
                daily_free_left INTEGER DEFAULT 3,
                paid_questions_left INTEGER DEFAULT 0,
                unlimited_until TEXT DEFAULT '',
                last_active_date TEXT DEFAULT '',
                ton_wallet TEXT DEFAULT '',
                is_subscribed INTEGER DEFAULT 1
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS chat_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                question TEXT,
                answer TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS post_likes (
                post_key TEXT,
                user_id INTEGER,
                PRIMARY KEY (post_key, user_id)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS dua_wall (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                author_name TEXT,
                target_name TEXT,
                request_text TEXT,
                ameen_count INTEGER DEFAULT 1,
                is_pinned INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.commit()
    await init_admin_db()

@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌙 Открыть приложение", web_app=WebAppInfo(url=WEBAPP_URL))]
    ])
    await message.answer(
        "Ассаляму алейкум! 🌙\n\n"
        "Добро пожаловать в исламский календарь и помощник по Священному Корану.\n"
        "Нажмите кнопку ниже, чтобы войти:",
        reply_markup=kb
    )

@dp.pre_checkout_query()
async def process_pre_checkout(pre_checkout_query: types.PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)

@dp.message(F.successful_payment)
async def process_successful_payment(message: types.Message):
    user_id = message.from_user.id
    payload = message.successful_payment.invoice_payload

    if payload.startswith("dua_order:"):
        _, order_id, tier = payload.split(":")
        service = SERVICES_CATALOG[tier]
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            if tier == "dua_community":
                await db.execute("UPDATE dua_wall SET is_pinned = 1 WHERE id = ?", (int(order_id),))
            await db.execute("UPDATE users SET internal_stars = internal_stars + ? WHERE user_id = ?", (service["bonus_stars"], user_id))
            await db.commit()

            dua_row = await (await db.execute("SELECT * FROM dua_wall WHERE id = ?", (int(order_id),))).fetchone()
            user_row = await (await db.execute("SELECT lang FROM users WHERE user_id = ?", (user_id,))).fetchone()

        dua_text = generate_personal_dua(
            user_name=dua_row["author_name"] or "Раб Аллаха",
            target_name=dua_row["target_name"],
            situation=dua_row["request_text"],
            lang_code=user_row["lang"] if user_row else "ru"
        )
        await message.answer(f"🤲 **Ваше персональное Дуа готово:**\n\n{dua_text}", parse_mode="Markdown")
        return

    service = SERVICES_CATALOG.get(payload)
    if not service:
        return

    async with aiosqlite.connect(DB_PATH) as db:
        if payload == "pack_5":
            await db.execute("UPDATE users SET paid_questions_left = paid_questions_left + ?, internal_stars = internal_stars + ? WHERE user_id = ?", (5, service["bonus_stars"], user_id))
        elif payload == "unlimited_30d":
            until_date = (datetime.date.today() + datetime.timedelta(days=30)).isoformat()
            await db.execute("UPDATE users SET unlimited_until = ?, internal_stars = internal_stars + ? WHERE user_id = ?", (until_date, service["bonus_stars"], user_id))
        await db.commit()

    await message.answer(f"Баракаллаху фикум! ✨ Услуга «{service['title']}» активирована.")

@dp.callback_query(F.data.startswith("chat_like:"))
async def handle_chat_like(callback: types.CallbackQuery):
    post_key = callback.data.split(":")[1]
    user_id = callback.from_user.id
    async with aiosqlite.connect(DB_PATH) as db:
        exists = await (await db.execute("SELECT 1 FROM post_likes WHERE post_key = ? AND user_id = ?", (post_key, user_id))).fetchone()
        if exists:
            await callback.answer("Вы уже отметили сегодняшний пост ❤️")
            return
        await db.execute("INSERT INTO post_likes (post_key, user_id) VALUES (?, ?)", (post_key, user_id))
        await db.execute("UPDATE users SET internal_stars = internal_stars + 5 WHERE user_id = ?", (user_id,))
        await db.commit()
    await callback.answer("Баракаллаху фикум! Вам начислено +5 ✨ звёзд!", show_alert=True)
async def daily_morning_broadcaster():
    last_sent_date = ""
    while True:
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        today_str = now_utc.date().isoformat()
        if now_utc.hour == 6 and last_sent_date != today_str:
            last_sent_date = today_str
            cards_cache = {}
            async with aiosqlite.connect(DB_PATH) as db:
                db.row_factory = aiosqlite.Row
                users = await (await db.execute("SELECT user_id, lang, day_offset FROM users WHERE is_subscribed = 1")).fetchall()

            for u in users:
                lang = u["lang"] or "en"
                key = (lang, u["day_offset"] or 0)
                if key not in cards_cache:
                    card = get_daily_content(lang_code=lang, day_offset=key[1])
                    ar = f"\n\n{card['arabic_text']}\n" if card.get("arabic_text") else "\n"
                    cards_cache[key] = f"🗓 *{card['hijri_date']}*\n\n✨ *{card['title']}*{ar}\n{card['description']}"

                labels = BUTTON_LABELS.get(lang, BUTTON_LABELS["en"])
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text=labels["like"], callback_data=f"chat_like:{today_str}")],
                    [InlineKeyboardButton(text=labels["open"], web_app=WebAppInfo(url=WEBAPP_URL))]
                ])
                try:
                    await bot.send_message(chat_id=u["user_id"], text=cards_cache[key], reply_markup=kb, parse_mode="Markdown")
                    await asyncio.sleep(0.05)
                except TelegramForbiddenError:
                    async with aiosqlite.connect(DB_PATH) as db:
                        await db.execute("UPDATE users SET is_subscribed = 0 WHERE user_id = ?", (u["user_id"],))
                        await db.commit()
                except TelegramRetryAfter as e:
                    await asyncio.sleep(e.retry_after)
                except Exception:
                    pass
        await asyncio.sleep(50)

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    t1 = asyncio.create_task(dp.start_polling(bot))
    t2 = asyncio.create_task(daily_morning_broadcaster())
    yield
    t1.cancel()
    t2.cancel()

app = FastAPI(lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

class ProfileUpdate(BaseModel):
    user_id: int
    name: str
    age: int
    lang: str
    day_offset: int = 0

class AskRequest(BaseModel):
    user_id: int
    question: str

class WalletUpdate(BaseModel):
    user_id: int
    ton_wallet: str

class LikeRequest(BaseModel):
    user_id: int
    post_key: str

class DuaOrderRequest(BaseModel):
    user_id: int
    author_name: str
    target_name: str
    situation: str
    tier: str

@app.get("/")
async def healthcheck():
    return {"status": "running", "app": "Quran & Hijri Daily"}

@app.get("/api/init/{user_id}")
async def get_user_state(user_id: int, lang: str = "ru"):
    today_str = datetime.date.today().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        user = await (await db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))).fetchone()
        if not user:
            await db.execute("INSERT INTO users (user_id, lang, internal_stars, daily_free_left, last_active_date) VALUES (?, ?, 10, ?, ?)", (user_id, lang, DAILY_FREE_LIMIT, today_str))
            await db.commit()
            user = await (await db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))).fetchone()
        elif user["last_active_date"] != today_str:
            await db.execute("UPDATE users SET internal_stars = internal_stars + 10, daily_free_left = ?, last_active_date = ? WHERE user_id = ?", (DAILY_FREE_LIMIT, today_str, user_id))
            await db.commit()
            user = await (await db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))).fetchone()

    daily_card = get_daily_content(lang_code=user["lang"], day_offset=user["day_offset"])
    return {"profile": dict(user), "daily_card": daily_card}

@app.post("/api/profile")
async def update_profile(data: ProfileUpdate):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET name = ?, age = ?, lang = ?, day_offset = ? WHERE user_id = ?", (data.name, data.age, data.lang, data.day_offset, data.user_id))
        await db.commit()
    return {"status": "ok"}

@app.post("/api/wallet")
async def save_wallet(data: WalletUpdate):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET ton_wallet = ?, internal_stars = internal_stars + 50 WHERE user_id = ?", (data.ton_wallet, data.user_id))
        await db.commit()
    return {"status": "ok"}

@app.post("/api/like")
async def toggle_like(data: LikeRequest):
    async with aiosqlite.connect(DB_PATH) as db:
        exists = await (await db.execute("SELECT 1 FROM post_likes WHERE post_key = ? AND user_id = ?", (data.post_key, data.user_id))).fetchone()
        if exists:
            await db.execute("DELETE FROM post_likes WHERE post_key = ? AND user_id = ?", (data.post_key, data.user_id))
            liked, bonus = False, 0
        else:
            await db.execute("INSERT INTO post_likes (post_key, user_id) VALUES (?, ?)", (data.post_key, data.user_id))
            await db.execute("UPDATE users SET internal_stars = internal_stars + 5 WHERE user_id = ?", (data.user_id,))
            liked, bonus = True, 5
        await db.commit()
        total = (await (await db.execute("SELECT COUNT(*) FROM post_likes WHERE post_key = ?", (data.post_key,))).fetchone())[0]
    return {"liked": liked, "total_likes": total, "bonus_added": bonus}

@app.post("/api/ask")
async def ask_mentor_endpoint(data: AskRequest):
    today_str = datetime.date.today().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        user = await (await db.execute("SELECT * FROM users WHERE user_id = ?", (data.user_id,))).fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        has_unlimited = user["unlimited_until"] >= today_str if user["unlimited_until"] else False
        if not has_unlimited:
            if user["daily_free_left"] > 0:
                await db.execute("UPDATE users SET daily_free_left = daily_free_left - 1 WHERE user_id = ?", (data.user_id,))
            elif user["paid_questions_left"] > 0:
                await db.execute("UPDATE users SET paid_questions_left = paid_questions_left - 1 WHERE user_id = ?", (data.user_id,))
            elif user["internal_stars"] >= 50:
                await db.execute("UPDATE users SET internal_stars = internal_stars - 50 WHERE user_id = ?", (data.user_id,))
            else:
                return {"status": "limit_reached"}
        await db.commit()

    answer = ask_quran_mentor(user["name"] or "Друг", user["age"], user["lang"], data.question)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO chat_history (user_id, question, answer) VALUES (?, ?, ?)", (data.user_id, data.question, answer))
        await db.commit()
    return {"status": "ok", "answer": answer}

@app.post("/api/buy/{user_id}/{service_id}")
async def create_service_invoice(user_id: int, service_id: str):
    service = SERVICES_CATALOG.get(service_id)
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")
    link = await bot.create_invoice_link(title=service["title"], description=service["description"], payload=service_id, provider_token="", currency="XTR", prices=[LabeledPrice(label=service["title"], amount=service["stars"])])
    return {"invoice_link": link}

@app.post("/api/dua/create")
async def create_dua_order(data: DuaOrderRequest):
    service = SERVICES_CATALOG.get(data.tier)
    if not service:
        raise HTTPException(status_code=404, detail="Tariff not found")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("INSERT INTO dua_wall (user_id, author_name, target_name, request_text, is_pinned) VALUES (?, ?, ?, ?, 0)", (data.user_id, data.author_name, data.target_name, data.situation))
        order_id = cur.lastrowid
        await db.commit()
    link = await bot.create_invoice_link(title=service["title"], description=f"Молитва: {data.target_name}", payload=f"dua_order:{order_id}:{data.tier}", provider_token="", currency="XTR", prices=[LabeledPrice(label=service["title"], amount=service["stars"])])
    return {"invoice_link": link}

@app.get("/api/dua/wall")
async def get_dua_wall():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await (await db.execute("SELECT id, author_name, target_name, request_text, ameen_count FROM dua_wall WHERE is_pinned = 1 ORDER BY id DESC LIMIT 20")).fetchall()
    return {"items": [dict(r) for r in rows]}

@app.post("/api/dua/ameen/{dua_id}/{user_id}")
async def say_ameen(dua_id: int, user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE dua_wall SET ameen_count = ameen_count + 1 WHERE id = ?", (dua_id,))
        await db.execute("UPDATE users SET internal_stars = internal_stars + 5 WHERE user_id = ?", (user_id,))
        await db.commit()
    return {"status": "ok", "bonus": 5}
