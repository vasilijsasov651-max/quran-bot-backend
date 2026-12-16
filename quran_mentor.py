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


def call_gemini_direct(prompt: str, system_prompt: str = "", max_tokens: int = 1600) -> str:
    host = "generativelanguage.googleapis.com"
    last_err = "Нет ответа от API"

    for model_name in ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-3-flash-preview"]:
        url = f"https://{host}/v1beta/models/{model_name}:generateContent?key={GEMINI_KEY}"
        gen_config = {
            "temperature": 0.4,
            "maxOutputTokens": max_tokens,
        }
        if "2.5" in model_name:
            gen_config["thinkingConfig"] = {"thinkingBudget": 0}

        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": gen_config,
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

        try:
            res = requests.post(url, json=payload, timeout=25)
            data = res.json()

            if res.status_code != 200 or "candidates" not in data:
                last_err = f"[{model_name}] " + data.get("error", {}).get("message", str(res.status_code))
                continue

            cand = data["candidates"][0]
            finish_reason = cand.get("finishReason", "UNKNOWN")
            usage = data.get("usageMetadata", {})

            parts = cand.get("content", {}).get("parts", [])
            text = parts[0].get("text", "").strip() if parts else ""

            print(
                f"[quran_mentor] {model_name} | finishReason={finish_reason} | "
                f"thoughts={usage.get('thoughtsTokenCount', 0)} | "
                f"output={usage.get('candidatesTokenCount', 0)} | chars={len(text)}"
            )

            if finish_reason in ("SAFETY", "PROHIBITED_CONTENT", "RECITATION", "BLOCKLIST"):
                raise RuntimeError(f"Filtered by safety: {finish_reason}")

            if not text:
                raise RuntimeError(f"Empty text, finishReason={finish_reason}")

            if finish_reason == "MAX_TOKENS":
                raise RuntimeError("MAX_TOKENS reached")

            return text

        except Exception as e:
            last_err = f"[{model_name}] {str(e)}"

    raise RuntimeError(last_err)


def ask_quran_mentor(user_name: str, user_age: int, lang_code: str, user_question: str) -> str:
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
7. ОБЪЁМ: Строго 120–160 слов, 3 коротких абзаца. Заверши мысль полностью, последним предложением поставь точку.
""".strip()

    fallback = (
        f"{lang_info['greeting']}, {user_name}! "
        "Вспомни слова Всевышнего (Коран, 3:134): «...которые сдерживают гнев и прощают людей. "
        "Поистине, Аллах любит творящих добро». "
        "Береги себя от запретного, направь силы на благое и уповай на Аллаха."
    )

    try:
        raw_answer = call_gemini_direct(user_question, system_prompt, max_tokens=1600)
        text = raw_answer.strip()

        # Если ответ оборвался на полуслове (не заканчивается знаком препинания) — отдаём цельный fallback
        if text and text[-1] not in ".!?»…":
            print("[quran_mentor] Answer looks truncated, using fallback")
            return fallback

        return text
    except Exception as e:
        print(f"[quran_mentor] Fallback error: {e}")
        return fallback


def generate_personal_dua(user_name: str, target_name: str, situation: str, lang_code: str) -> str:
    lang_info = LANGUAGES.get(lang_code, LANGUAGES["en"])
    dua_prompt = f"""
Составь искреннее Дуа (мольбу) по Корану и Сунне на языке {lang_info['name']}.
Заказчик: {user_name}. За кого: {target_name}. Просьба: {situation}.
ОБЪЁМ: Компактно (до 150 слов), чтобы удобно читалось с телефона.
Структура: 1. Кораническое дуа (сура и аят). 2. Текст Дуа на арабском. 3. Транскрипция буквами языка {lang_info['name']}. 4. Перевод смысла. 5. Короткое наставление (1–2 предложения).
""".strip()
    return call_gemini_direct(dua_prompt, max_tokens=1600)
