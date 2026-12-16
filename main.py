import os
import json
import asyncio
import datetime
import time
import hashlib
import aiosqlite
from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (
    Message, LabeledPrice, PreCheckoutQuery,
    InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
)

from daily_card import get_daily_content
from quran_mentor import ask_quran_mentor, generate_personal_dua
from admin_panel import admin_router
from languages_config import LANGUAGES

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
WEBAPP_URL = os.environ.get("WEBAPP_URL", "https://vercel.app")
DB_PATH = "quran_app.db"

GEMINI_MAX_RPM = int(os.environ.get("GEMINI_MAX_RPM", "10"))
GEMINI_MAX_CONCURRENT = int(os.environ.get("GEMINI_MAX_CONCURRENT", "3"))
QA_CACHE_DAYS = int(os.environ.get("QA_CACHE_DAYS", "30"))

SERVICES_CATALOG = {
    "unlimited_30d": {
        "title": "Безлимитный доступ на 30 дней",
        "description": "Неограниченное общение со Знатоком Корана на 30 дней + 100 бонусных звёзд.",
        "stars": 99, "bonus_stars": 100, "add_questions": 0, "unlimited_days": 30
    },
    "dua_standard": {
        "title": "Личное Дуа по Корану и Сунне",
        "description": "Персональная молитва (арабский текст, транскрипция и перевод) в личные сообщения.",
        "stars": 19, "bonus_stars": 15, "add_questions": 0, "unlimited_days": 0
    },
    "dua_community": {
        "title": "Личное Дуа + Стена сообщества (7 дней)",
        "description": "Личное Дуа в личку + публикация просьбы на Стене Дуа для общей молитвы.",
        "stars": 33, "bonus_stars": 40, "add_questions": 0, "unlimited_days": 0
    }
}

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
dp.include_router(admin_router)
app = FastAPI(title="Quran & Hijri Daily API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AsyncRateLimiter:
    def __init__(self, max_calls: int, period: float = 60.0):
        self.max_calls = max_calls
        self.period = period
        self.calls = []
        self.lock = asyncio.Lock()

    async def acquire(self):
        while True:
            async with self.lock:
                now = time.monotonic()
                self.calls = [t for t in self.calls if now - t < self.period]
                if len(self.calls) < self.max_calls:
                    self.calls.append(now)
                    return
                wait = self.period - (now - self.calls[0]) + 0.05
            print(f"[queue] rate limit {self.max_calls}/{self.period:.0f}s reached, sleeping {wait:.1f}s")
            await asyncio.sleep(wait)


gemini_semaphore = None
gemini_limiter = None


async def call_gemini_queued(func, *args):
    await gemini_limiter.acquire()
    async with gemini_semaphore:
        return await run_in_threadpool(func, *args)


def normalize_question(q: str) -> str:
    return " ".join((q or "").lower().strip().split())


def get_age_bucket(age: int) -> str:
    if age <= 13:
        return "child"
    elif age <= 22:
        return "young"
    elif age <= 55:
        return "adult"
    return "senior"


def make_cache_key(question_norm: str, lang: str, age_bucket: str) -> str:
    raw = f"{lang}|{age_bucket}|{question_norm}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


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
                last_free_reset TEXT DEFAULT '',
                last_daily_bonus TEXT DEFAULT '',
                paid_questions_left INTEGER DEFAULT 0,
                unlimited_until TEXT DEFAULT '',
                ton_wallet TEXT DEFAULT '',
                referred_by INTEGER DEFAULT 0,
                wallet_bonus_claimed INTEGER DEFAULT 0
            )
        """)
        await db.execute("CREATE TABLE IF NOT EXISTS chat_history (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, question TEXT, answer TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        await db.execute("CREATE TABLE IF NOT EXISTS post_likes (post_key TEXT, user_id INTEGER, PRIMARY KEY (post_key, user_id))")
        await db.execute("CREATE TABLE IF NOT EXISTS custom_daily_posts (post_date TEXT PRIMARY KEY, translations_json TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        await db.execute("""
            CREATE TABLE IF NOT EXISTS dua_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                author_name TEXT,
                target_name TEXT,
                request_text TEXT,
                tier TEXT,
                status TEXT DEFAULT 'pending_payment',
                ameen_count INTEGER DEFAULT 1,
                expires_at TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("CREATE TABLE IF NOT EXISTS dua_ameens (dua_id INTEGER, user_id INTEGER, PRIMARY KEY (dua_id, user_id))")
        await db.execute("""
            CREATE TABLE IF NOT EXISTS qa_cache (
                cache_key TEXT PRIMARY KEY,
                question_norm TEXT,
                lang TEXT,
                age_bucket TEXT,
                cached_name TEXT,
                answer TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        for sql in (
            "ALTER TABLE users ADD COLUMN referred_by INTEGER DEFAULT 0",
            "ALTER TABLE users ADD COLUMN wallet_bonus_claimed INTEGER DEFAULT 0",
        ):
            try:
                await db.execute(sql)
            except Exception:
                pass

        await db.execute(
            "UPDATE users SET wallet_bonus_claimed = 1 "
            "WHERE ton_wallet IS NOT NULL AND ton_wallet != '' AND wallet_bonus_claimed = 0"
        )
        try:
            await db.execute(
                "DELETE FROM qa_cache WHERE created_at < datetime('now', ?)",
                (f"-{QA_CACHE_DAYS} days",),
            )
        except Exception:
            pass
        await db.commit()


async def notify_referrer(referrer_id: int):
    try:
        await bot.send_message(
            referrer_id,
            "🎉 По вашей ссылке присоединился новый пользователь! Вам начислено +12 ✨"
        )
    except Exception:
        pass


async def register_user_with_referral(db, user_id: int, lang: str, start_param: str = ""):
    db.row_factory = aiosqlite.Row
    today_str = datetime.date.today().isoformat()

    user = await (await db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))).fetchone()
    if user:
        return user, 0

    ref_id = 0
    start_param = (start_param or "").strip()
    if start_param.startswith("ref_"):
        try:
            cand = int(start_param.replace("ref_", "", 1))
            if cand > 0 and cand != user_id:
                ref_exists = await (await db.execute("SELECT 1 FROM users WHERE user_id = ?", (cand,))).fetchone()
                if ref_exists:
                    ref_id = cand
        except ValueError:
            pass

    await db.execute(
        "INSERT INTO users (user_id, lang, internal_stars, daily_free_left, last_free_reset, last_daily_bonus, referred_by) "
        "VALUES (?, ?, 10, 3, ?, ?, ?)",
        (user_id, lang, today_str, today_str, ref_id),
    )

    if ref_id:
        await db.execute(
            "UPDATE users SET internal_stars = internal_stars + 12 WHERE user_id = ?",
            (ref_id,),
        )

    await db.commit()
    user = await (await db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))).fetchone()
    return user, ref_id


async def apply_unlimited_days(db, user_id: int, days: int):
    row = await (await db.execute("SELECT unlimited_until FROM users WHERE user_id = ?", (user_id,))).fetchone()
    base_date = datetime.date.today()
    if row and row["unlimited_until"]:
        try:
            existing = datetime.date.fromisoformat(row["unlimited_until"])
            if existing > base_date:
                base_date = existing
        except ValueError:
            pass
    new_until = (base_date + datetime.timedelta(days=days)).isoformat()
    await db.execute("UPDATE users SET unlimited_until = ? WHERE user_id = ?", (new_until, user_id))


async def daily_broadcast_loop():
    while True:
        try:
            now_utc = datetime.datetime.now(datetime.timezone.utc)
            if now_utc.hour == 6 and now_utc.minute == 0:
                async with aiosqlite.connect(DB_PATH) as db:
                    db.row_factory = aiosqlite.Row
                    users = await (await db.execute("SELECT user_id, lang, day_offset FROM users")).fetchall()
                    for u in users:
                        card = await run_in_threadpool(get_daily_content, u["lang"] or "ru", u["day_offset"] or 0)
                        text = f"🌙 <b>{card['hijri_date']}</b>\n\n✨ <b>{card['title']}</b>\n\n"
                        if card.get("arabic_text"):
                            text += f"<code>{card['arabic_text']}</code>\n\n"
                        text += f"{card['description']}"
                        kb = InlineKeyboardMarkup(inline_keyboard=[[
                            InlineKeyboardButton(text="🌙 Открыть приложение", web_app=WebAppInfo(url=WEBAPP_URL))
                        ]])
                        try:
                            await bot.send_message(u["user_id"], text, parse_mode="HTML", reply_markup=kb)
                        except Exception:
                            pass
                        await asyncio.sleep(0.05)
                await asyncio.sleep(65)
        except Exception:
            pass
        await asyncio.sleep(25)


@dp.message(Command("start"))
async def cmd_start(message: Message):
    parts = (message.text or "").split()
    start_param = parts[1] if len(parts) > 1 else ""

    async with aiosqlite.connect(DB_PATH) as db:
        _, ref_id = await register_user_with_referral(db, message.from_user.id, "ru", start_param)

    if ref_id:
        asyncio.create_task(notify_referrer(ref_id))

    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🌙 Открыть Nur & Quran", web_app=WebAppInfo(url=WEBAPP_URL))
    ]])
    await message.answer(
        "Ассаляму алейкум! Добро пожаловать в <b>Nur & Quran Daily</b>.\n\n"
        "Нажмите кнопку ниже, чтобы открыть аят дня, Стену Дуа и задать вопрос Знатоку Корана.",
        parse_mode="HTML",
        reply_markup=kb
    )


@dp.pre_checkout_query()
async def process_pre_checkout(pre_checkout_query: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)


@dp.message(F.successful_payment)
async def process_successful_payment(message: Message):
    payload = message.successful_payment.invoice_payload
    user_id = message.from_user.id

    if payload.startswith("dua:"):
        _, dua_id_str, tier = payload.split(":")
        dua_id = int(dua_id_str)
        service = SERVICES_CATALOG[tier]
        expires_at = (datetime.date.today() + datetime.timedelta(days=7)).isoformat() if tier == "dua_community" else ""
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("UPDATE users SET internal_stars = internal_stars + ? WHERE user_id = ?", (service["bonus_stars"], user_id))
            await db.execute("UPDATE dua_requests SET status = 'active', expires_at = ? WHERE id = ?", (expires_at, dua_id))
            dua_row = await (await db.execute("SELECT * FROM dua_requests WHERE id = ?", (dua_id,))).fetchone()
            user_row = await (await db.execute("SELECT lang FROM users WHERE user_id = ?", (user_id,))).fetchone()
            await db.commit()
        if dua_row:
            lang = user_row["lang"] if user_row else "ru"
            try:
                dua_text = await call_gemini_queued(
                    generate_personal_dua,
                    dua_row["author_name"], dua_row["target_name"], dua_row["request_text"], lang
                )
            except Exception as e:
                print(f"[main] dua generation error: {e}")
                dua_text = "🤲 Да одарит вас Аллах благом, терпением и миром. Аминь."
            await message.answer(f"🤲 <b>Ваше личное Дуа готово:</b>\n\n{dua_text}", parse_mode="HTML")
        return

    service = SERVICES_CATALOG.get(payload)
    if not service:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("UPDATE users SET internal_stars = internal_stars + ?, paid_questions_left = paid_questions_left + ? WHERE user_id = ?", (service["bonus_stars"], service["add_questions"], user_id))
        if service["unlimited_days"] > 0:
            await apply_unlimited_days(db, user_id, service["unlimited_days"])
        await db.commit()
    await message.answer(f"✅ Оплата прошла успешно! Активировано: <b>{service['title']}</b>.", parse_mode="HTML")


async def safe_start_bot():
    if not BOT_TOKEN:
        return
    try:
        await dp.start_polling(bot)
    except Exception as e:
        print(f"Bot polling error: {e}")


@app.on_event("startup")
async def on_startup():
    global gemini_semaphore, gemini_limiter
    gemini_semaphore = asyncio.Semaphore(GEMINI_MAX_CONCURRENT)
    gemini_limiter = AsyncRateLimiter(max_calls=GEMINI_MAX_RPM, period=60.0)
    await init_db()
    asyncio.create_task(safe_start_bot())
    asyncio.create_task(daily_broadcast_loop())


@app.get("/")
async def root():
    return {"status": "running", "app": "Quran & Hijri Daily"}


class ProfileUpdate(BaseModel):
    user_id: int
    name: str
    age: int
    lang: str
    day_offset: int = 0


class AskRequest(BaseModel):
    user_id: int
    question: str


class LikeRequest(BaseModel):
    user_id: int
    post_key: str


class WalletUpdate(BaseModel):
    user_id: int
    ton_wallet: str


class DuaCreateRequest(BaseModel):
    user_id: int
    author_name: str
    target_name: str
    situation: str
    tier: str


@app.get("/api/init/{user_id}")
async def api_init(user_id: int, lang: str = "ru", start_param: str = ""):
    today_str = datetime.date.today().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        user = await (await db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))).fetchone()

        if not user:
            user, ref_id = await register_user_with_referral(db, user_id, lang, start_param)
            if ref_id:
                asyncio.create_task(notify_referrer(ref_id))
        else:
            updates, params = [], []
            if user["last_free_reset"] != today_str:
                updates.append("daily_free_left = 3, last_free_reset = ?")
                params.extend([today_str])
            if user["last_daily_bonus"] != today_str:
                updates.append("internal_stars = internal_stars + 10, last_daily_bonus = ?")
                params.extend([today_str])
            if updates:
                params.append(user_id)
                await db.execute(f"UPDATE users SET {', '.join(updates)} WHERE user_id = ?", tuple(params))
                await db.commit()
                user = await (await db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))).fetchone()

        daily_card = await run_in_threadpool(get_daily_content, user["lang"] or lang, user["day_offset"] or 0)
        liked_row = await (await db.execute("SELECT 1 FROM post_likes WHERE post_key = ? AND user_id = ?", (today_str, user_id))).fetchone()
        likes_count = (await (await db.execute("SELECT COUNT(*) FROM post_likes WHERE post_key = ?", (today_str,))).fetchone())[0]
        daily_card["is_liked"] = bool(liked_row)
        daily_card["likes_total"] = 128 + likes_count
        return {"profile": dict(user), "daily_card": daily_card}


@app.post("/api/profile")
async def update_profile(data: ProfileUpdate):
    today_str = datetime.date.today().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO users (user_id, lang, internal_stars, daily_free_left, last_free_reset, last_daily_bonus) VALUES (?, ?, 10, 3, ?, ?)", (data.user_id, data.lang, today_str, today_str))
        await db.execute("UPDATE users SET name = ?, age = ?, lang = ?, day_offset = ? WHERE user_id = ?", (data.name, data.age, data.lang, data.day_offset, data.user_id))
        await db.commit()
    return {"status": "ok"}


@app.post("/api/wallet")
async def save_wallet(data: WalletUpdate):
    today_str = datetime.date.today().isoformat()
    bonus = 0

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        user = await (await db.execute("SELECT * FROM users WHERE user_id = ?", (data.user_id,))).fetchone()

        if not user:
            await db.execute(
                "INSERT INTO users (user_id, lang, internal_stars, daily_free_left, last_free_reset, last_daily_bonus, ton_wallet, wallet_bonus_claimed) "
                "VALUES (?, 'ru', 10, 3, ?, ?, ?, 1)",
                (data.user_id, today_str, today_str, data.ton_wallet),
            )
            await db.execute(
                "UPDATE users SET internal_stars = internal_stars + 200 WHERE user_id = ?",
                (data.user_id,),
            )
            bonus = 200
        elif user["wallet_bonus_claimed"] == 0:
            await db.execute(
                "UPDATE users SET ton_wallet = ?, internal_stars = internal_stars + 200, wallet_bonus_claimed = 1 WHERE user_id = ?",
                (data.ton_wallet, data.user_id),
            )
            bonus = 200
        else:
            await db.execute(
                "UPDATE users SET ton_wallet = ? WHERE user_id = ?",
                (data.ton_wallet, data.user_id),
            )

        await db.commit()

    return {"status": "ok", "bonus_added": bonus}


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
    return {"liked": liked, "total_likes": 128 + total, "bonus_added": bonus}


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
            elif user["internal_stars"] >= 25:
                await db.execute("UPDATE users SET internal_stars = internal_stars - 25 WHERE user_id = ?", (data.user_id,))
            else:
                return {"status": "limit_reached"}
        await db.commit()

    user_name = user["name"] or "Друг"
    user_age = user["age"] or 25
    user_lang = user["lang"] or "ru"
    age_bucket = get_age_bucket(user_age)
    q_norm = normalize_question(data.question)
    cache_key = make_cache_key(q_norm, user_lang, age_bucket)

    answer = None
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cached = await (await db.execute(
            "SELECT answer, cached_name FROM qa_cache WHERE cache_key = ?",
            (cache_key,),
        )).fetchone()
        if cached and cached["answer"]:
            answer = cached["answer"]
            cached_name = cached["cached_name"] or ""
            if cached_name and cached_name != user_name:
                lang_info = LANGUAGES.get(user_lang, LANGUAGES["en"])
                old_greet = f"{lang_info['greeting']}, {cached_name}!"
                new_greet = f"{lang_info['greeting']}, {user_name}!"
                if old_greet in answer:
                    answer = answer.replace(old_greet, new_greet, 1)
                else:
                    answer = answer.replace(cached_name, user_name, 1)
            print(f"[main] cache HIT key={cache_key[:10]}... lang={user_lang} age_bucket={age_bucket}")

    if not answer:
        try:
            answer, ok = await call_gemini_queued(
                ask_quran_mentor,
                user_name, user_age, user_lang, data.question, True
            )
        except Exception as e:
            print(f"[main] ask error: {e}")
            ok = False
            lang_info = LANGUAGES.get(user_lang, LANGUAGES["en"])
            answer = (
                f"{lang_info['greeting']}, {user_name}! "
                "Вспомни слова Всевышнего (Коран, 3:134): «...которые сдерживают гнев и прощают людей. "
                "Поистине, Аллах любит творящих добро»."
            )

        if ok and answer:
            try:
                async with aiosqlite.connect(DB_PATH) as db:
                    await db.execute(
                        "INSERT OR REPLACE INTO qa_cache (cache_key, question_norm, lang, age_bucket, cached_name, answer) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (cache_key, q_norm, user_lang, age_bucket, user_name, answer),
                    )
                    await db.commit()
                print(f"[main] cache SAVE key={cache_key[:10]}... chars={len(answer)}")
            except Exception as e:
                print(f"[main] cache save error: {e}")

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO chat_history (user_id, question, answer) VALUES (?, ?, ?)", (data.user_id, data.question, answer))
        await db.commit()
    return {"status": "ok", "answer": answer}


@app.post("/api/buy/{user_id}/{service_id}")
async def create_service_purchase(user_id: int, service_id: str):
    service = SERVICES_CATALOG.get(service_id)
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        user = await (await db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))).fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        if (user["internal_stars"] or 0) >= service["stars"]:
            new_balance = user["internal_stars"] - service["stars"]
            await db.execute("UPDATE users SET internal_stars = ? WHERE user_id = ?", (new_balance, user_id))
            if service["unlimited_days"] > 0:
                await apply_unlimited_days(db, user_id, service["unlimited_days"])
            await db.commit()
            return {
                "status": "paid_internal",
                "title": service["title"],
                "spent": service["stars"],
                "stars_left": new_balance
            }

    link = await bot.create_invoice_link(
        title=service["title"],
        description=service["description"],
        payload=service_id,
        currency="XTR",
        prices=[LabeledPrice(label=service["title"], amount=service["stars"])]
    )
    return {"status": "need_invoice", "invoice_link": link}


@app.post("/api/dua/create")
async def create_dua_request(data: DuaCreateRequest):
    service = SERVICES_CATALOG.get(data.tier)
    if not service:
        raise HTTPException(status_code=400, detail="Invalid tier")

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        user = await (await db.execute("SELECT * FROM users WHERE user_id = ?", (data.user_id,))).fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        if (user["internal_stars"] or 0) >= service["stars"]:
            new_balance = user["internal_stars"] - service["stars"]
            expires_at = (datetime.date.today() + datetime.timedelta(days=7)).isoformat() if data.tier == "dua_community" else ""
            cur = await db.execute(
                "INSERT INTO dua_requests (user_id, author_name, target_name, request_text, tier, status, expires_at) "
                "VALUES (?, ?, ?, ?, ?, 'active', ?)",
                (data.user_id, data.author_name, data.target_name, data.situation, data.tier, expires_at),
            )
            dua_id = cur.lastrowid
            await db.execute("UPDATE users SET internal_stars = ? WHERE user_id = ?", (new_balance, data.user_id))
            await db.commit()

            try:
                dua_text = await call_gemini_queued(
                    generate_personal_dua,
                    data.author_name, data.target_name, data.situation, user["lang"] or "ru"
                )
            except Exception as e:
                print(f"[main] generate_personal_dua error: {e}")
                dua_text = "🤲 Да одарит вас Аллах благом, терпением и миром. Аминь."

            try:
                await bot.send_message(
                    data.user_id,
                    f"🤲 <b>Ваше личное Дуа готово:</b>\n\n{dua_text}",
                    parse_mode="HTML",
                )
            except Exception:
                pass

            return {
                "status": "paid_internal",
                "dua_id": dua_id,
                "dua_text": dua_text,
                "spent": service["stars"],
                "stars_left": new_balance
            }

        cur = await db.execute(
            "INSERT INTO dua_requests (user_id, author_name, target_name, request_text, tier, status) "
            "VALUES (?, ?, ?, ?, ?, 'pending_payment')",
            (data.user_id, data.author_name, data.target_name, data.situation, data.tier),
        )
        dua_id = cur.lastrowid
        await db.commit()

    link = await bot.create_invoice_link(
        title=service["title"],
        description=service["description"],
        payload=f"dua:{dua_id}:{data.tier}",
        currency="XTR",
        prices=[LabeledPrice(label=service["title"], amount=service["stars"])]
    )
    return {"status": "need_invoice", "invoice_link": link, "dua_id": dua_id}


@app.get("/api/dua/wall")
async def get_dua_wall():
    today_str = datetime.date.today().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await (await db.execute(
            "SELECT id, author_name, target_name, request_text, ameen_count, created_at "
            "FROM dua_requests WHERE status = 'active' AND tier = 'dua_community' AND expires_at >= ? "
            "ORDER BY id DESC LIMIT 30",
            (today_str,)
        )).fetchall()
    return {"items": [dict(r) for r in rows]}


@app.post("/api/dua/ameen/{dua_id}/{user_id}")
async def say_ameen(dua_id: int, user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        exists = await (await db.execute("SELECT 1 FROM dua_ameens WHERE dua_id = ? AND user_id = ?", (dua_id, user_id))).fetchone()
        if not exists:
            await db.execute("INSERT INTO dua_ameens (dua_id, user_id) VALUES (?, ?)", (dua_id, user_id))
            await db.execute("UPDATE dua_requests SET ameen_count = ameen_count + 1 WHERE id = ?", (dua_id,))
            await db.execute("UPDATE users SET internal_stars = internal_stars + 5 WHERE user_id = ?", (user_id,))
            await db.commit()
    return {"status": "ok"}
