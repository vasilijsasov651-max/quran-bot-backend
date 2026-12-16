import os
import requests
from languages_config import LANGUAGES

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()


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
        response = requests.get(url, params=params, timeout=5)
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


def _post_gemini(model_name: str, payload: dict):
    host = "generativelanguage.googleapis.com"
    url = f"https://{host}/v1beta/models/{model_name}:generateContent?key={GEMINI_KEY}"
    res = requests.post(url, json=payload, timeout=30)
    try:
        data = res.json()
    except Exception:
        data = {}
    return res.status_code, data


def call_gemini_direct(prompt: str, system_prompt: str = "", max_tokens: int = 4096) -> str:
    models = [
        "gemini-2.5-flash",
        "gemini-2.0-flash",
        "gemini-2.5-flash-lite",
        "gemini-1.5-flash",
        "gemini-3-flash-preview",
    ]
    last_err = "Нет ответа от API"
    best_truncated = ""

    for model_name in models:
        base_payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.4,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_prompt:
            base_payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

        variants = [base_payload]
        if "2.5" in model_name:
            thinking_off = {
                **base_payload,
                "generationConfig": {
                    **base_payload["generationConfig"],
                    "thinkingConfig": {"thinkingBudget": 0},
                },
            }
            variants.insert(0, thinking_off)

        for payload in variants:
            try:
                status_code, data = _post_gemini(model_name, payload)

                if status_code != 200 or "candidates" not in data:
                    err = data.get("error", {}).get("message", str(status_code))
                    last_err = f"[{model_name}] {status_code}: {err}"
                    print(f"[quran_mentor] API fail: {last_err}")
                    continue

                cand = data["candidates"][0]
                finish_reason = cand.get("finishReason", "UNKNOWN")
                usage = data.get("usageMetadata", {})
                parts = cand.get("content", {}).get("parts", [])
                text = "".join(p.get("text", "") for p in parts if p.get("text")).strip()

                print(
                    f"[quran_mentor] OK {model_name} | finishReason={finish_reason} | "
                    f"thoughts={usage.get('thoughtsTokenCount', 0)} | "
                    f"output={usage.get('candidatesTokenCount', 0)} | chars={len(text)}"
                )

                if finish_reason in ("SAFETY", "PROHIBITED_CONTENT", "RECITATION", "BLOCKLIST"):
                    last_err = f"[{model_name}] Filtered: {finish_reason}"
                    continue

                if not text:
                    last_err = f"[{model_name}] Empty text"
                    continue

                if finish_reason == "MAX_TOKENS":
                    print(f"[quran_mentor] MAX_TOKENS on {model_name}, trying next model...")
                    if len(text) > len(best_truncated):
                        best_truncated = text
                    continue

                return text

            except Exception as e:
                last_err = f"[{model_name}] {str(e)}"
                print(f"[quran_mentor] Exception: {last_err}")

    if best_truncated:
        return best_truncated
    raise RuntimeError(last_err)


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

    fallback = (
        f"{lang_info['greeting']}, {user_name}! "
        "Вспомни слова Всевышнего (Коран, 3:134): «...которые сдерживают гнев и прощают людей. "
        "Поистине, Аллах любит творящих добро». "
        "Береги себя от запретного, направь силы на благое и уповай на Аллаха."
    )

    try:
        raw_answer = call_gemini_direct(user_question, system_prompt, max_tokens=4096)
        text = raw_answer.strip()
        if return_status:
            return text, True
        return text
    except Exception as e:
        print(f"[quran_mentor] Fallback error: {e}")
        if return_status:
            return fallback, False
        return fallback


def generate_personal_dua(user_name: str, target_name: str, situation: str, lang_code: str) -> str:
    lang_info = LANGUAGES.get(lang_code, LANGUAGES["en"])
    dua_prompt = f"""
Составь искреннее Дуа (мольбу) по Корану и Сунне на языке {lang_info['name']}.
Заказчик: {user_name}. За кого: {target_name}. Просьба: {situation}.
ОБЪЁМ: Компактно (до 150 слов), чтобы удобно читалось с телефона.
Структура: 1. Кораническое дуа (сура и аят). 2. Текст Дуа на арабском. 3. Транскрипция буквами языка {lang_info['name']}. 4. Перевод смысла. 5. Короткое наставление (1–2 предложения).
""".strip()
    return call_gemini_direct(dua_prompt, max_tokens=4096)
