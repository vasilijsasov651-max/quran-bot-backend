import os
import requests
from languages_config import LANGUAGES

GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
CF_ACCOUNT_ID = os.environ.get("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.environ.get("CF_API_TOKEN", "").strip()
SCALEWAY_KEY = os.environ.get("SCALEWAY_API_KEY", "").strip()

FALLBACK_TEXTS = {
    "ru": "Вспомни слова Всевышнего (Коран, 3:134): «...которые сдерживают гнев и прощают людей. Поистине, Аллах любит творящих добро». Береги себя от запретного, направь силы на благое и уповай на Аллаха.",
    "en": "Remember the words of Allah (Quran 3:134): «...who restrain anger and pardon people. Indeed, Allah loves the doers of good.» Guard yourself from what is forbidden, do good, and trust in Allah.",
    "ar": "تذكر قول الله تعالى (آل عمران 134): «والكاظمين الغيظ والعافين عن الناس والله يحب المحسنين». احفظ نفسك عما حرم الله، واجتهد في الخير، وتوكل على الله.",
}


def get_age_persona(age: int) -> str:
    if age <= 13:
        return "РЕБЁНОК (до 13 лет): Говори тепло, просто и образно, как добрый старший наставник."
    elif 14 <= age <= 22:
        return "МОЛОДЁЖЬ (14–22 года): Общайся уважительно, поддерживай без нотаций."
    elif 23 <= age <= 55:
        return "ВЗРОСЛЫЙ (23–55 лет): Говори глубоко, мудро и рассудительно, делай акцент на терпении и уповании."
    else:
        return "СТАРШЕЕ ПОКОЛЕНИЕ (55+ лет): Проявляй особое почтение и мягкость."


def search_quran_verses(query: str, lang_code: str) -> str:
    url = "https://api.quran.com/api/v4/search"
    search_lang = lang_code if lang_code in ("ru", "en", "ar", "tr", "id", "ur", "fa", "bn") else "en"
    params = {"q": query, "size": 3, "language": search_lang}
    try:
        response = requests.get(url, params=params, timeout=4)
        if response.status_code == 200:
            results = response.json().get("search", {}).get("results", [])
            if results:
                return "\n".join([
                    f"- Аят {r.get('verse_key')}: «{r.get('text', '').replace('<em>', '').replace('</em>', '')}»"
                    for r in results
                ])
    except Exception:
        pass
    return "Используй только общеизвестные точные аяты с проверенной нумерацией."


def _openai_call(url: str, api_key: str, model: str, system_prompt: str, user_prompt: str, max_tokens: int = 1024, extra_headers: dict = None) -> str:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt or ""},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.4,
        "max_tokens": max_tokens,
    }

    res = requests.post(url, json=payload, headers=headers, timeout=30)
    data = res.json()

    if res.status_code != 200 or "choices" not in data:
        err = data.get("error", {})
        msg = err.get("message", str(res.status_code)) if isinstance(err, dict) else str(res.status_code)
        raise RuntimeError(f"{model} [{res.status_code}]: {msg}")

    choice = data["choices"][0]
    text = (choice.get("message", {}).get("content") or "").strip()
    finish = choice.get("finish_reason", "stop")

    if not text:
        raise RuntimeError(f"{model}: empty response")
    if finish == "length":
        raise RuntimeError(f"{model}: truncated (length)")
    return text


def call_groq(system_prompt: str, user_prompt: str) -> str:
    if not GROQ_KEY:
        raise RuntimeError("GROQ_API_KEY not set")
    models = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]
    last_err = "no models"
    for m in models:
        try:
            return _openai_call(
                "https://api.groq.com/openai/v1/chat/completions",
                GROQ_KEY,
                m,
                system_prompt,
                user_prompt,
                max_tokens=1024,
            )
        except Exception as e:
            last_err = str(e)
            print(f"[quran_mentor] Groq {m} fail: {e}")
    raise RuntimeError(last_err)


def call_openrouter(system_prompt: str, user_prompt: str) -> str:
    if not OPENROUTER_KEY:
        raise RuntimeError("OPENROUTER_API_KEY not set")
    models = [
        "google/gemma-3-27b-it:free",
        "qwen/qwen-2.5-72b-instruct:free",
        "meta-llama/llama-3.3-70b-instruct:free",
    ]
    last_err = "no models"
    for m in models:
        try:
            return _openai_call(
                "https://openrouter.ai/api/v1/chat/completions",
                OPENROUTER_KEY,
                m,
                system_prompt,
                user_prompt,
                max_tokens=1024,
                extra_headers={
                    "HTTP-Referer": "https://t.me/nur_quran_daily_bot",
                    "X-Title": "Nur & Quran Daily",
                },
            )
        except Exception as e:
            last_err = str(e)
            print(f"[quran_mentor] OpenRouter {m} fail: {e}")
    raise RuntimeError(last_err)


def call_cloudflare(system_prompt: str, user_prompt: str) -> str:
    if not CF_ACCOUNT_ID or not CF_API_TOKEN:
        raise RuntimeError("Cloudflare env not set")
    models = [
        "@cf/meta/llama-3.3-70b-instruct",
        "@cf/meta/llama-3.1-8b-instruct",
    ]
    last_err = "no models"
    for m in models:
        try:
            url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{m}"
            headers = {"Authorization": f"Bearer {CF_API_TOKEN}", "Content-Type": "application/json"}
            payload = {
                "messages": [
                    {"role": "system", "content": system_prompt or ""},
                    {"role": "user", "content": user_prompt},
                ]
            }
            res = requests.post(url, json=payload, headers=headers, timeout=35)
            data = res.json()
            if res.status_code != 200 or "result" not in data:
                raise RuntimeError(f"[{res.status_code}] {str(data)[:200]}")
            text = (data.get("result", {}).get("response") or "").strip()
            if not text:
                raise RuntimeError("empty")
            return text
        except Exception as e:
            last_err = str(e)
            print(f"[quran_mentor] Cloudflare {m} fail: {e}")
    raise RuntimeError(last_err)


def call_scaleway(system_prompt: str, user_prompt: str) -> str:
    if not SCALEWAY_KEY:
        raise RuntimeError("SCALEWAY_API_KEY not set")
    models = ["llama-3.3-70b-instruct", "qwen2.5-72b-instruct"]
    last_err = "no models"
    for m in models:
        try:
            return _openai_call(
                "https://api.scaleway.ai/v1/chat/completions",
                SCALEWAY_KEY,
                m,
                system_prompt,
                user_prompt,
                max_tokens=1024,
            )
        except Exception as e:
            last_err = str(e)
            print(f"[quran_mentor] Scaleway {m} fail: {e}")
    raise RuntimeError(last_err)


def call_llm_cascade(system_prompt: str, user_prompt: str) -> str:
    providers = [
        ("Groq", call_groq),
        ("OpenRouter", call_openrouter),
        ("Cloudflare", call_cloudflare),
        ("Scaleway", call_scaleway),
    ]
    errors = []
    for name, fn in providers:
        try:
            text = fn(system_prompt, user_prompt)
            print(f"[quran_mentor] {name} OK | chars={len(text)}")
            return text
        except Exception as e:
            errors.append(f"{name}: {e}")
            print(f"[quran_mentor] {name} skipped: {e}")
    raise RuntimeError(" | ".join(errors))


def build_fallback(lang_code: str, user_name: str) -> str:
    lang_info = LANGUAGES.get(lang_code, LANGUAGES["en"])
    greeting = lang_info.get("greeting", "Assalamu alaikum")
    base_lang = "ar" if lang_code in ("fa", "ur") else (lang_code if lang_code in FALLBACK_TEXTS else "en")
    return f"{greeting}, {user_name}! {FALLBACK_TEXTS[base_lang]}"


def ask_quran_mentor(user_name: str, user_age: int, lang_code: str, user_question: str, return_status: bool = False):
    lang_info = LANGUAGES.get(lang_code, LANGUAGES["en"])
    verses_context = search_quran_verses(user_question, lang_code)
    age_instruction = get_age_persona(user_age)

    system_prompt = f"""
Ты — мудрый, сострадательный наставник-знаток Священного Корана.
ПРОФИЛЬ СОБЕСЕДНИКА: Имя: {user_name}, Возраст: {user_age} лет, Язык: {lang_info['name']}.
СТИЛЬ: {age_instruction}
ПРАВИЛА:
1. Отвечай СТРОГО на языке: {lang_info['name']}. Начни с приветствия: «{lang_info['greeting']}, {user_name}!».
2. Опирайся на аяты:
{verses_context}
3. Всегда указывай суру и номер аята. Никогда не придумывай несуществующие аяты.
4. Призывай к миру, терпению, сдержанности, отказу от насилия, целомудрию и благому нраву.
5. Если вопрос касается интимных/запретных тем — отвечай достойно, без осуждения, но ясно указывай на греховность/опасность поступка и предлагай благочестивую альтернативу (пост, дуа, отстранение от соблазна).
6. Структура: Приветствие и эмпатия -> Духовный совет -> 1-2 аята с пояснением -> Короткое дуа.
7. ОБЪЁМ: Строго 120–150 слов, 3 коротких абзаца. Обязательно закончи мысль полностью и поставь точку в конце.
""".strip()

    fallback = build_fallback(lang_code, user_name)
    try:
        text = call_llm_cascade(system_prompt, user_question).strip()
        return (text, True) if return_status else text
    except Exception as e:
        print(f"[quran_mentor] Fallback error: {e}")
        return (fallback, False) if return_status else fallback


def generate_personal_dua(user_name: str, target_name: str, situation: str, lang_code: str) -> str:
    lang_info = LANGUAGES.get(lang_code, LANGUAGES["en"])
    system_prompt = f"""
Ты — знаток Корана и Сунны. Составь искреннее Дуа (мольбу) на языке {lang_info['name']}.
Заказчик: {user_name}. За кого: {target_name}. Просьба: {situation}.
ОБЪЁМ: Компактно (до 150 слов), чтобы удобно читалось с телефона.
Структура: 1. Кораническое дуа (сура и аят). 2. Текст Дуа на арабском. 3. Транскрипция буквами языка {lang_info['name']}. 4. Перевод смысла. 5. Короткое наставление (1–2 предложения).
""".strip()
    try:
        return call_llm_cascade(system_prompt, situation)
    except Exception as e:
        print(f"[quran_mentor] Dua fallback error: {e}")
        return build_fallback(lang_code, user_name)
