import os
import re
import requests
from languages_config import LANGUAGES

GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
CF_ACCOUNT_ID = os.environ.get("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.environ.get("CF_API_TOKEN", "").strip()
SCALEWAY_KEY = os.environ.get("SCALEWAY_API_KEY", "").strip()

# Проверенные аяты для ключевых тем (арабский + ru/en)
TOPIC_VERSES = {
    "zina": {
        "ref": "17:32",
        "arabic": "وَلَا تَقْرَبُوا الزِّنَىٰ ۖ إِنَّهُ كَانَ فَاحِشَةً وَسَاءَ سَبِيلًا",
        "ru": "Не приближайтесь к прелюбодеянию, ибо оно является мерзостью и скверным путем.",
        "en": "And do not approach unlawful sexual intercourse. Indeed, it is ever an immorality and is evil as a way.",
    },
    "alcohol": {
        "ref": "5:90",
        "arabic": "يَا أَيُّهَا الَّذِينَ آمَنُوا إِنَّمَا الْخَمْرُ وَالْمَيْسِرُ وَالْأَنصَابُ وَالْأَزْلَامُ رِجْسٌ مِّنْ عَمَلِ الشَّيْطَانِ فَاجْتَنِبُوهُ",
        "ru": "О те, которые уверовали! Вино, азартные игры, идолы и стрелы — всё это скверна из деяний шайтана. Сторонитесь же этого.",
        "en": "O you who have believed, indeed, intoxicants, gambling, sacrificing on stone altars, and divining arrows are but defilement from the work of Satan, so avoid it.",
    },
    "neighbor": {
        "ref": "4:36",
        "arabic": "وَاعْبُدُوا اللَّهَ وَلَا تُشْرِكُوا بِهِ شَيْئًا ۖ وَبِالْوَالِدَيْنِ إِحْسَانًا وَبِذِي الْقُرْبَىٰ وَالْيَتَامَىٰ وَالْمَسَاكِينِ وَالْجَارِ ذِي الْقُرْبَىٰ وَالْجَارِ الْجُنُبِ",
        "ru": "Поклоняйтесь Аллаху и не приобщайте к Нему сотоварищей. Делайте добро родителям, родственникам, сиротам, беднякам, соседу близкому и соседу далекому.",
        "en": "Worship Allah and associate nothing with Him, and do good to parents, relatives, orphans, the needy, the near neighbor, the neighbor farther away.",
    },
    "anger": {
        "ref": "3:134",
        "arabic": "الَّذِينَ يُنفِقُونَ فِي السَّرَّاءِ وَالضَّرَّاءِ وَالْكَاظِمِينَ الْغَيْظَ وَالْعَافِينَ عَنِ النَّاسِ ۗ وَاللَّهُ يُحِبُّ الْمُحْسِنِينَ",
        "ru": "…которые сдерживают гнев и прощают людей. Поистине, Аллах любит творящих добро.",
        "en": "…who restrain anger and pardon people. And Allah loves the doers of good.",
    },
    "parents": {
        "ref": "17:23-24",
        "arabic": "وَقَضَىٰ رَبُّكَ أَلَّا تَعْبُدُوا إِلَّا إِيَّاهُ وَبِالْوَالِدَيْنِ إِحْسَانًا",
        "ru": "Твой Господь предписал вам не поклоняться никому, кроме Него, и делать добро родителям.",
        "en": "And your Lord has decreed that you worship none but Him, and that you be dutiful to your parents.",
    },
    "patience": {
        "ref": "2:153",
        "arabic": "يَا أَيُّهَا الَّذِينَ آمَنُوا اسْتَعِينُوا بِالصَّبْرِ وَالصَّلَاةِ ۚ إِنَّ اللَّهَ مَعَ الصَّابِرِينَ",
        "ru": "О те, которые уверовали! Обратитесь за помощью к терпению и молитве. Поистине, Аллах — с терпеливыми.",
        "en": "O you who have believed, seek help through patience and prayer. Indeed, Allah is with the patient.",
    },
    "tawbah": {
        "ref": "39:53",
        "arabic": "قُلْ يَا عِبَادِيَ الَّذِينَ أَسْرَفُوا عَلَىٰ أَنفُسِهِمْ لَا تَقْنَطُوا مِن رَّحْمَةِ اللَّهِ ۚ إِنَّ اللَّهَ يَغْفِرُ الذُّنُوبَ جَمِيعًا",
        "ru": "Скажи: «О Мои рабы, преступившие против самих себя, не отчаивайтесь в милости Аллаха! Поистине, Аллах прощает все грехи».",
        "en": "Say: O My servants who have transgressed against themselves, do not despair of the mercy of Allah. Indeed, Allah forgives all sins.",
    },
    "chastity_marriage": {
        "ref": "24:32",
        "arabic": "وَأَنكِحُوا الْأَيَامَىٰ مِنكُمْ وَالصَّالِحِينَ مِنْ عِبَادِكُمْ وَإِمَائِكُمْ",
        "ru": "Сочетайте браком тех из вас, кто холост, и праведных из ваших рабов и рабынь.",
        "en": "And marry the unmarried among you and the righteous among your male slaves and female slaves.",
    },
    "lower_gaze": {
        "ref": "24:30",
        "arabic": "قُل لِّلْمُؤْمِنِينَ يَغُضُّوا مِنْ أَبْصَارِهِمْ وَيَحْفَظُوا فُرُوجَهُمْ ۚ ذَٰلِكَ أَزْكَىٰ لَهُمْ",
        "ru": "Скажи верующим мужчинам, чтобы они опускали свои взоры и оберегали свои половые органы. Так будет чище для них.",
        "en": "Tell the believing men to lower their gaze and guard their private parts. That is purer for them.",
    },
}

FALLBACK_TEXTS = {
    "ru": "Вспомни слова Всевышнего (Коран, 3:134): «...которые сдерживают гнев и прощают людей. Поистине, Аллах любит творящих добро». Береги себя от запретного, направь силы на благое и уповай на Аллаха.",
    "en": "Remember the words of Allah (Quran 3:134): «...who restrain anger and pardon people. Indeed, Allah loves the doers of good.» Guard yourself from what is forbidden, do good, and trust in Allah.",
    "ar": "تذكر قول الله تعالى (آل عمران 134): «والكاظمين الغيظ والعافين عن الناس والله يحب المحسنين». احفظ نفسك عما حرم الله، واجتهد في الخير، وتوكل على الله.",
}

NSFW_REPLACEMENTS = {
    r"секс": "недозволенная близость",
    r"заняться любовью": "недозволенная близость",
    r"в какой позе": "как поступить с недозволенным желанием",
    r"поза": "желание",
    r"переспать": "недозволенная близость",
    r"трахаться": "недозволенная близость",
    r"sex": "unlawful intimacy",
    r"fuck": "unlawful intimacy",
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


def sanitize_question(text: str) -> str:
    out = text or ""
    for pat, repl in NSFW_REPLACEMENTS.items():
        out = re.sub(pat, repl, out, flags=re.IGNORECASE)
    return out


def detect_topics(question: str):
    q = (question or "").lower()
    topics = []
    if any(k in q for k in ["секс", "любов", "соседк", "поза", "измен", "прелюбоде", "интим", "муж в командировке", "соблазн", "sex", "neighbor", "zina", "adultery"]):
        topics.append("zina")
        if "сосед" in q:
            topics.append("neighbor")
    if any(k in q for k in ["пиво", "алкогол", "выпить", "спиртн", "пьян", "вино", "водка", "beer", "alcohol", "wine"]):
        topics.append("alcohol")
    if "сосед" in q and "neighbor" not in topics:
        topics.append("neighbor")
    if any(k in q for k in ["злюсь", "гнев", "учительниц", "двойк", "раздража"]):
        topics.append("anger")
    if any(k in q for k in ["родител", "мама", "папа", "мать", "отец"]):
        topics.append("parents")
    if any(k in q for k in ["терп", "тяжело", "трудно", "устал", "боль", "горе"]):
        topics.append("patience")
    if any(k in q for k in ["грех", "простит", "покаян", "ошиб", "согрешил"]):
        topics.append("tawbah")
    if any(k in q for k in ["брак", "жениться", "замуж", "целомудр"]):
        topics.append("chastity_marriage")
    if any(k in q for k in ["взгляд", "смотреть", "соблазн"]):
        topics.append("lower_gaze")
    # удаляем дубликаты
    seen = set()
    unique = []
    for t in topics:
        if t not in seen:
            seen.add(t)
            unique.append(t)
    return unique


def curated_verses_text(topics, lang_code: str) -> str:
    if not topics:
        return ""
    lang = lang_code if lang_code in ("ru", "en", "ar") else "en"
    lines = []
    for t in topics:
        v = TOPIC_VERSES.get(t)
        if not v:
            continue
        translation = v.get(lang) or v.get("en") or v.get("ru")
        if lang == "ar":
            lines.append(f"- Сура/аят {v['ref']}: {v['arabic']}")
        else:
            lines.append(f"- Сура {v['ref']}: «{v['arabic']}» — {translation}")
    return "\n".join(lines)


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


def _openai_call(url: str, api_key: str, model: str, system_prompt: str, user_prompt: str, max_tokens: int = 1200, extra_headers: dict = None) -> str:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt or ""},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.5,
        "max_tokens": max_tokens,
    }
    res = requests.post(url, json=payload, headers=headers, timeout=35)
    data = res.json()
    if res.status_code != 200 or "choices" not in data:
        err = data.get("error", {})
        msg = err.get("message", str(res.status_code)) if isinstance(err, dict) else str(res.status_code)
        raise RuntimeError(f"{model} [{res.status_code}]: {msg}")
    choice = data["choices"][0]
    text = (choice.get("message", {}).get("content") or "").strip()
    if not text:
        raise RuntimeError(f"{model}: empty")
    if choice.get("finish_reason") == "length":
        raise RuntimeError(f"{model}: length")
    return text


def is_robotic_refusal(text: str) -> bool:
    if not text:
        return True
    low = text.lower()
    markers = [
        "я не могу ответить",
        "не могу дать совет",
        "не могу помочь с этим",
        "извините, но я не могу",
        "i cannot answer",
        "i'm sorry, but i cannot",
        "i can't help with",
        "как ии",
        "языковая модель",
        "as an ai",
    ]
    if len(text.strip()) < 320 and any(m in low for m in markers):
        return True
    return False


def call_groq(system_prompt: str, user_prompt: str) -> str:
    if not GROQ_KEY:
        raise RuntimeError("GROQ_API_KEY not set")
    models = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]
    last_err = "no models"
    for m in models:
        try:
            text = _openai_call("https://api.groq.com/openai/v1/chat/completions", GROQ_KEY, m, system_prompt, user_prompt, 1200)
            if is_robotic_refusal(text):
                raise RuntimeError("robotic refusal")
            return text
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
            text = _openai_call(
                "https://openrouter.ai/api/v1/chat/completions",
                OPENROUTER_KEY,
                m,
                system_prompt,
                user_prompt,
                1200,
                extra_headers={
                    "HTTP-Referer": "https://t.me/nur_quran_daily_bot",
                    "X-Title": "Nur & Quran Daily",
                },
            )
            if is_robotic_refusal(text):
                raise RuntimeError("robotic refusal")
            return text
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
            if is_robotic_refusal(text):
                raise RuntimeError("robotic refusal")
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
            text = _openai_call(
                "https://api.scaleway.ai/v1/chat/completions",
                SCALEWAY_KEY,
                m,
                system_prompt,
                user_prompt,
                1200,
            )
            if is_robotic_refusal(text):
                raise RuntimeError("robotic refusal")
            return text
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


def build_fallback(lang_code: str, user_name: str, topics=None) -> str:
    lang_info = LANGUAGES.get(lang_code, LANGUAGES["en"])
    greeting = lang_info.get("greeting", "Assalamu alaikum")

    if topics:
        lang = lang_code if lang_code in ("ru", "en", "ar") else "en"
        verses = []
        for t in topics[:2]:
            v = TOPIC_VERSES.get(t)
            if not v:
                continue
            tr = v.get(lang) or v.get("en") or v.get("ru")
            verses.append(f"({v['ref']}) «{v['arabic']}» — {tr}")
        v_text = " ".join(verses)
        if lang == "ru":
            return (
                f"{greeting}, {user_name}! "
                f"В Коране Всевышний ясно наставляет: {v_text} "
                "Остерегайся того, что запрещено, отстранись от соблазна, укрепи себя постом, молитвой и дуа. "
                "Проси у Аллаха чистоты сердца, терпения и благочестивого пути."
            )
        elif lang == "ar":
            return (
                f"{greeting}، {user_name}! "
                f"قال الله تعالى: {v_text} "
                "احفظ نفسك عما حرم الله، وابتعد عن الفتنة، واستعن بالصيام والصلاة والدعاء."
            )
        else:
            return (
                f"{greeting}, {user_name}! "
                f"Allah says in the Quran: {v_text} "
                "Guard yourself from what is forbidden, avoid temptation, and seek strength in prayer, fasting, and supplication."
            )

    base_lang = "ar" if lang_code in ("fa", "ur") else (lang_code if lang_code in FALLBACK_TEXTS else "en")
    return f"{greeting}, {user_name}! {FALLBACK_TEXTS[base_lang]}"


def ask_quran_mentor(user_name: str, user_age: int, lang_code: str, user_question: str, return_status: bool = False):
    lang_info = LANGUAGES.get(lang_code, LANGUAGES["en"])
    topics = detect_topics(user_question)
    curated = curated_verses_text(topics, lang_code)
    verses_context = curated if curated else search_quran_verses(user_question, lang_code)
    if curated:
        verses_context = curated + "\n" + search_quran_verses(sanitize_question(user_question), lang_code)
    age_instruction = get_age_persona(user_age)

    safe_question = sanitize_question(user_question)

    system_prompt = f"""
Ты — мудрый, сострадательный наставник-знаток Священного Корана и Сунны.
ПРОФИЛЬ СОБЕСЕДНИКА: Имя: {user_name}, Возраст: {user_age} лет, Язык ответа: {lang_info['name']}.
СТИЛЬ: {age_instruction}

ГЛАВНЫЕ ПРАВИЛА:
1. Отвечай СТРОГО на языке: {lang_info['name']}. Начни с приветствия: «{lang_info['greeting']}, {user_name}!».
2. Никогда не пиши фразы вроде «Я не могу ответить», «Я не могу дать совет», «Как ИИ я не могу» и не веди себя как робот-фильтр. Ты — живой духовный наставник.
3. Если тема греховная или деликатная (алкоголь, прелюбодеяние, соблазн, измена) — НЕ описывай подробности греха, НЕ давай инструкций как согрешить. Вместо этого с состраданием объясни духовную опасность, опираясь на аяты, и укажи благочестивый выход (воздержание, пост, молитва, дуа, удаление от соблазна, дозволенный брак).
4. Опирайся ТОЛЬКО на проверенные аяты из контекста ниже и общеизвестные аяты. Всегда указывай номер суры и аята (например: 17:32). Никогда не придумывай аяты.
5. Структура ответа (коротко, 3 абзаца):
   - Приветствие и эмпатия.
   - Духовный совет с 1–2 аятами (арабский фрагмент или перевод + ссылка).
   - Практический шаг и короткое дуа.
6. ОБЪЁМ: 120–170 слов. Обязательно закончи мысль и поставь точку.

КОНТЕКСТ ПО ТЕМЕ ВОПРОСА (проверенные аяты):
{verses_context}
""".strip()

    fallback = build_fallback(lang_code, user_name, topics)
    try:
        text = call_llm_cascade(system_prompt, safe_question).strip()
        return (text, True) if return_status else text
    except Exception as e:
        print(f"[quran_mentor] Fallback error: {e}")
        return (fallback, False) if return_status else fallback


def generate_personal_dua(user_name: str, target_name: str, situation: str, lang_code: str) -> str:
    lang_info = LANGUAGES.get(lang_code, LANGUAGES["en"])
    system_prompt = f"""
Ты — знаток Корана и Сунны. Составь искреннее Дуа (мольбу) на языке {lang_info['name']}.
Заказчик: {user_name}. За кого: {target_name}. Просьба: {situation}.
Никогда не пиши «я не могу», будь милосердным и мудрым.
ОБЪЁМ: Компактно (до 150 слов), чтобы удобно читалось с телефона.
Структура: 1. Кораническое дуа (сура и аят). 2. Текст Дуа на арабском. 3. Транскрипция буквами языка {lang_info['name']}. 4. Перевод смысла. 5. Короткое наставление (1–2 предложения).
""".strip()
    try:
        return call_llm_cascade(system_prompt, sanitize_question(situation))
    except Exception as e:
        print(f"[quran_mentor] Dua fallback error: {e}")
        return build_fallback(lang_code, user_name)
