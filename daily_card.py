import re
import json
import datetime
import sqlite3
import requests
from hijridate import Gregorian
from languages_config import LANGUAGES

_CARD_CACHE = {}

ISLAMIC_HOLIDAYS = {
    (1, 1): {"ru": {"title": "Исламский Новый год (1 Мухаррам)", "desc": "Начало нового года по лунному календарю Хиджры — время обновления намерений и благих дел."}},
    (1, 10): {"ru": {"title": "День Ашура (10 Мухаррам)", "desc": "День поста, благодарности Всевышнему и памяти о спасении пророка Мусы (мир ему)."}},
    (3, 12): {"ru": {"title": "Мавлид ан-Наби (12 Раби аль-авваль)", "desc": "День памяти о рождении и жизни Пророка Мухаммада (мир ему и благословение)."}},
    (7, 27): {"ru": {"title": "Ночь Исра и Мирадж (27 Раджаб)", "desc": "Ночь чудесного перенесения и вознесения Пророка (мир ему)."}},
    (9, 1): {"ru": {"title": "Начало священного месяца Рамадан", "desc": "Благословенный месяц поста, молитв, чтения Корана и очищения сердца."}},
    (9, 27): {"ru": {"title": "Лейлят аль-Кадр (Ночь Предопределения)", "desc": "Ночь, которая лучше тысячи месяцев. Ночь ниспослания Священного Корана."}},
    (10, 1): {"ru": {"title": "Ураза-байрам (Ид аль-Фитр)", "desc": "Великий праздник разговения в честь завершения священного месяца Рамадан!"}},
    (12, 9): {"ru": {"title": "День Арафа (9 Зуль-хиджа)", "desc": "Самый великий день в году для молитв, покаяния и дуа."}},
    (12, 10): {"ru": {"title": "Курбан-байрам (Ид аль-Адха)", "desc": "Праздник жертвоприношения, милосердия и укрепления родственных уз!"}}
}

DAILY_VERSES_KEYS = ["2:286", "94:5", "13:28", "2:152", "3:139", "65:3", "39:53", "16:97", "29:69", "49:13"]

def get_daily_content(lang_code: str = "ru", day_offset: int = 0) -> dict:
    if lang_code not in LANGUAGES:
        lang_code = "en"
    lang_info = LANGUAGES[lang_code]

    today = datetime.date.today() + datetime.timedelta(days=day_offset)
    today_str = today.isoformat()
    hijri_date = Gregorian(today.year, today.month, today.day).to_hijri()
    hijri_str = f"{hijri_date.day} {hijri_date.month_name()} {hijri_date.year} AH"

    try:
        conn = sqlite3.connect("quran_app.db")
        cur = conn.execute("SELECT translations_json FROM custom_daily_posts WHERE post_date = ?", (today_str,))
        row = cur.fetchone()
        conn.close()
        if row:
            data = json.loads(row[0])
            post = data.get(lang_code, data.get("ru"))
            return {"is_holiday": True, "hijri_date": hijri_str, "title": post["title"], "description": post["desc"]}
    except Exception:
        pass

    cache_key = (today_str, lang_code)
    if cache_key in _CARD_CACHE:
        return _CARD_CACHE[cache_key]

    hijri_tuple = (hijri_date.month, hijri_date.day)
    if hijri_tuple in ISLAMIC_HOLIDAYS:
        holiday = ISLAMIC_HOLIDAYS[hijri_tuple]
        loc = holiday.get(lang_code, holiday["ru"])
        res_card = {"is_holiday": True, "hijri_date": hijri_str, "title": loc["title"], "description": loc["desc"]}
        _CARD_CACHE[cache_key] = res_card
        return res_card

    day_of_year = today.timetuple().tm_yday
    verse_key = DAILY_VERSES_KEYS[day_of_year % len(DAILY_VERSES_KEYS)]
    try:
        base_api = "https://" + "api.quran" + ".com/api/v4/verses/by_key/"
        url = f"{base_api}{verse_key}"
        res = requests.get(url, params={"translations": lang_info["translation_id"], "fields": "text_uthmani"}, timeout=4).json()
        verse_data = res["verse"]
        clean_text = re.sub(r'<[^>]+>', '', verse_data["translations"][0]["text"])
        res_card = {
            "is_holiday": False,
            "hijri_date": hijri_str,
            "title": f"{lang_info['daily_label']} ({verse_key})",
            "arabic_text": verse_data.get("text_uthmani", ""),
            "description": clean_text
        }
        _CARD_CACHE[cache_key] = res_card
        return res_card
    except Exception:
        return {
            "is_holiday": False,
            "hijri_date": hijri_str,
            "title": f"{lang_info['daily_label']} (94:5)",
            "arabic_text": "فَإِنَّ مَعَ الْعُسْرِ يُسْرًا",
            "description": "Поистине, за каждой тягостью наступает облегчение."
        }
