import os
import requests
import google.generativeai as genai
from languages_config import LANGUAGES

genai.configure(api_key=os.environ.get("GEMINI_API_KEY"))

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
    url = "https://" + "api.quran" + ".com/api/v4/search"
    params = {"q": query, "size": 3, "language": lang_code}
    try:
        response = requests.get(url, params=params, timeout=5)
        if response.status_code == 200:
            results = response.json().get("search", {}).get("results", [])
            if results:
                return "\n".join([f"- Аят {r.get('verse_key')}: «{r.get('text', '').replace('<em>', '').replace('</em>', '')}»" for r in results])
    except Exception:
        pass
    return "Используй только общеизвестные точные аяты с проверенной нумерацией."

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
4. Призывай к миру, терпению, сдержанности и благому нраву.
5. Структура: Приветствие и эмпатия -> Духовный совет -> 1-2 аята с пояснением -> Короткое дуа.
""".strip()

    last_error = ""
    for model_name in ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]:
        try:
            model = genai.GenerativeModel(model_name=model_name, system_instruction=system_prompt)
            response = model.generate_content(
                user_question,
                generation_config=genai.types.GenerationConfig(temperature=0.4, max_output_tokens=1000)
            )
            if response and response.text:
                return response.text
        except Exception as e:
            last_error = str(e)
            continue

    return f"{lang_info['greeting']}, {user_name}! Сейчас сервис размышлений временно перегружен. Вспомни слова Всевышнего (Коран, 3:134): «...которые сдерживают гнев и прощают людей. Поистине, Аллах любит творящих добро». (Тех. деталь: {last_error[:80]})"

def generate_personal_dua(user_name: str, target_name: str, situation: str, lang_code: str) -> str:
    lang_info = LANGUAGES.get(lang_code, LANGUAGES["en"])
    dua_prompt = f"""
Составь искреннее Дуа (мольбу) по Корану и Сунне на языке {lang_info['name']}.
Заказчик: {user_name}. За кого: {target_name}. Просьба: {situation}.
Структура: 1. Кораническое дуа (сура и аят). 2. Текст Дуа на арабском. 3. Транскрипция буквами языка {lang_info['name']}. 4. Перевод смысла. 5. Короткое наставление.
""".strip()
    model = genai.GenerativeModel("gemini-2.5-flash")
    return model.generate_content(dua_prompt).text
