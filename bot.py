import asyncio
import json
import os
import random
from datetime import datetime
from zoneinfo import ZoneInfo
from playwright.async_api import async_playwright
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import FSInputFile, InlineKeyboardMarkup, InlineKeyboardButton

# =====================================================================
# ⚠️ НАСТРОЙКИ
# =====================================================================
BOT_TOKEN = os.environ["BOT_TOKEN"]
CHANNEL_ID = "-1003893782273"
# =====================================================================

SEEN_FILE = "seen_vacancies.json"

# 🏷️ Брендовый хэштег — всегда в каждом посте
BRAND_HASHTAG = "#vakansiidoma"

SEARCH_URLS = [
    "https://hh.ru/search/vacancy?schedule=remote&area=113&experience=noExperience&order_by=publication_time&only_with_salary=true",
    "https://hh.ru/search/vacancy?schedule=remote&area=113&experience=between1And3&order_by=publication_time&only_with_salary=true",
    "https://hh.ru/search/vacancy?schedule=remote&area=113&experience=between3And6&order_by=publication_time&only_with_salary=true",
    "https://hh.ru/search/vacancy?schedule=remote&area=113&experience=moreThan6&order_by=publication_time&only_with_salary=true",
]

# --- СЛОВАРИ ДЛЯ АВТО-ХЭШТЕГОВ ---
TOPIC_HASHTAGS = {
    "разработ": ["#it", "#программист", "#developer"],
    "python": ["#python", "#it"],
    "java": ["#java", "#it"],
    "1с": ["#1с", "#it"],
    "frontend": ["#frontend", "#it"],
    "backend": ["#backend", "#it"],
    "devops": ["#devops", "#it"],
    "тестировщик": ["#тестирование", "#qa"],
    "аналитик": ["#аналитика", "#данные"],
    "дизайн": ["#дизайн", "#uiux"],
    "маркет": ["#маркетинг", "#смм"],
    "smm": ["#смм", "#маркетинг"],
    "поддержк": ["#поддержка", "#клиенты"],
    "оператор": ["#оператор", "#поддержка"],
    "менеджер": ["#менеджер", "#продажи"],
    "продав": ["#продажи", "#менеджер"],
    "бухгалтер": ["#бухгалтерия", "#финансы"],
    "копирайт": ["#копирайтинг", "#тексты"],
    "перевод": ["#перевод", "#языки"],
    "репетитор": ["#репетитор", "#образование"],
    "преподав": ["#преподаватель", "#образование"],
    "hr": ["#hr", "#рекрутинг"],
    "рекур": ["#hr", "#рекрутинг"],
    "писател": ["#копирайтинг", "#контент"],
    "контент": ["#контент", "#смм"],
    "юрист": ["#юрист", "#право"],
    "логист": ["#логистика", "#склад"],
    "водител": ["#водитель", "#логистика"],
    "курьер": ["#курьер", "#доставка"],
}


def build_hashtags(details):
    """Собирает 7–10 хэштегов под конкретную вакансию. Брендовый — всегда первый."""
    tags = [BRAND_HASHTAG]

    # 1. Базовые — всегда
    tags += ["#вакансии", "#работа", "#удаленка", "#работаиздома"]

    # 2. По опыту
    exp = (details.get("experience") or "").lower()
    if "не треб" in exp or "нет опыта" in exp:
        tags += ["#безопыта", "#студентам"]
    elif "1" in exp and "3" in exp:
        tags += ["#опытот1года"]
    elif "3" in exp and "6" in exp:
        tags += ["#опыт3года"]
    elif "более" in exp or "6" in exp:
        tags += ["#senior", "#опытный"]

    # 3. По названию должности
    title = (details.get("title") or "").lower()
    for key, extra in TOPIC_HASHTAGS.items():
        if key in title:
            tags += extra
            break

    # 4. Города (если не удалёнка)
    loc = (details.get("location") or "").lower()
    if "москв" in loc:
        tags.append("#москва")
    elif "петербург" in loc or "спб" in loc:
        tags.append("#спб")
    elif "екатеринбург" in loc:
        tags.append("#екатеринбург")
    elif "новосибирск" in loc:
        tags.append("#новосибирск")
    elif "казань" in loc:
        tags.append("#казань")

    # 5. Базовые «добивки»
    tags += ["#подработка", "#фриланс", "#hh"]

    # Убираем дубли, сохраняя порядок
    seen = set()
    unique = []
    for t in tags:
        if t not in seen:
            seen.add(t)
            unique.append(t)

    # Ограничиваем 10 хэштегами (брендовый уже первый — точно попадёт)
    return " ".join(unique[:10])


async def load_seen_vacancies():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


async def save_seen_vacancies(seen_ids):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(list(seen_ids), f)


async def fetch_vacancies(page, url, seen_ids):
    print(f"Загружаю: {url}")
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(3000)
        await page.wait_for_selector('[data-qa="vacancy-serp__vacancy"]', timeout=15000)
        cards = await page.query_selector_all('[data-qa="vacancy-serp__vacancy"]')
        new_vacancies = []
        for card in cards:
            try:
                title_el = await card.query_selector('[data-qa="serp-item__title"]')
                if not title_el:
                    continue
                link = await title_el.get_attribute("href")
                clean_link = link.split("?")[0]
                vac_id = clean_link.split("/")[-1]
                if vac_id not in seen_ids:
                    new_vacancies.append({"id": vac_id, "link": clean_link})
            except Exception:
                continue
        return new_vacancies
    except Exception as e:
        print(f"Не удалось загрузить {url}: {e}")
        return []


async def get_vacancy_details(page, vacancy):
    try:
        await page.goto(vacancy["link"], wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(2000)

        title_el = await page.query_selector('[data-qa="vacancy-title"]')
        title = await title_el.inner_text() if title_el else "Без названия"

        salary_el = await page.query_selector('[data-qa="vacancy-salary"]')
        salary = await salary_el.inner_text() if salary_el else "Зарплата не указана"

        company_el = await page.query_selector('[data-qa="vacancy-company-name"]')
        company = await company_el.inner_text() if company_el else "Компания скрыта"

        location_el = await page.query_selector('[data-qa="vacancy-view-location"]')
        if not location_el:
            location_el = await page.query_selector('[data-qa="vacancy-view-raw-address"]')
        location = await location_el.inner_text() if location_el else "Удаленно"

        exp_el = await page.query_selector('[data-qa="vacancy-experience"]')
        experience = await exp_el.inner_text() if exp_el else "Опыт не указан"

        desc_el = await page.query_selector('[data-qa="vacancy-description"]')
        description = ""
        if desc_el:
            raw_desc = await desc_el.inner_text()
            description = raw_desc[:200].strip().replace("\n", " ") + "..."

        return {
            "title": title,
            "salary": salary,
            "company": company,
            "location": location,
            "experience": experience,
            "description": description,
            "link": vacancy["link"],
        }
    except Exception as e:
        print(f"Ошибка при парсинге деталей: {e}")
        return None


async def generate_vacancy_image(page, details, index):
    # 🎨 Тёмная карточка под цвет аватарки канала
    html_content = f"""
    <html>
    <head>
    <meta charset="utf-8">
    <style>
        body {{
            font-family: 'Arial', sans-serif;
            background-color: #121212;
            margin: 0;
            padding: 40px;
            display: flex;
            justify-content: center;
            align-items: flex-start;
        }}
        .card {{
            background: #1C1C1C;
            width: 800px;
            border-radius: 20px;
            box-shadow: 0 10px 30px rgba(0,0,0,0.5);
            display: flex;
            overflow: hidden;
            border: 1px solid #2E2E2E;
        }}
        .left-bar {{
            background-color: #FFD100;
            width: 15px;
            flex-shrink: 0;
        }}
        .content {{
            padding: 40px;
            flex-grow: 1;
        }}
        .badge {{
            color: #9CA3AF;
            font-size: 14px;
            font-weight: bold;
            letter-spacing: 1px;
            text-transform: uppercase;
            margin-bottom: 20px;
        }}
        h1 {{
            font-size: 32px;
            color: #FFFFFF;
            margin: 0 0 20px 0;
            line-height: 1.25;
        }}
        .salary {{
            color: #34D399;
            font-size: 28px;
            font-weight: bold;
            margin-bottom: 15px;
        }}
        .details {{
            color: #D1D5DB;
            font-size: 18px;
            margin-bottom: 30px;
            line-height: 1.5;
        }}
        .btn {{
            background-color: #FFD100;
            color: #121212;
            padding: 15px 30px;
            border-radius: 10px;
            font-size: 18px;
            font-weight: bold;
            display: inline-block;
        }}
    </style>
    </head>
    <body>
        <div class="card">
            <div class="left-bar"></div>
            <div class="content">
                <div class="badge">УДАЛЁННАЯ РАБОТА · {details['experience'].upper()}</div>
                <h1>{details['title']}</h1>
                <div class="salary">{details['salary']}</div>
                <div class="details">
                    {details['location']}<br>
                    {details['company']}
                </div>
                <div class="btn">Откликнуться</div>
            </div>
        </div>
    </body>
    </html>
    """
    file_name = f"card_{index}.html"
    with open(file_name, "w", encoding="utf-8") as f:
        f.write(html_content)
    await page.goto(f"file://{os.path.abspath(file_name)}")
    await page.wait_for_timeout(500)
    image_path = f"vacancy_{index}.png"
    element = await page.query_selector('.card')
    await element.screenshot(path=image_path)
    return image_path


async def main():
    moscow_tz = ZoneInfo("Europe/Moscow")
    now = datetime.now(moscow_tz)
    allow_outside_window = os.getenv("ALLOW_OUTSIDE_WINDOW", "").lower() == "true"
    if not (6 <= now.hour < 17) and not allow_outside_window:
        print(f"Время по Москве: {now.strftime('%H:%M')}. Нерабочее время. Выхожу.")
        return

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    seen_ids = await load_seen_vacancies()
    print(f"В памяти {len(seen_ids)} уже отправленных вакансий.")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        all_new_vacancies = []
        for url in SEARCH_URLS:
            new_vacs = await fetch_vacancies(page, url, seen_ids)
            all_new_vacancies.extend(new_vacs)
            await asyncio.sleep(random.uniform(1, 3))

        unique_new = {v["id"]: v for v in all_new_vacancies}.values()
        vacancies_to_send = []
        used_cities, used_companies = set(), set()

        for v in unique_new:
            if len(vacancies_to_send) >= 2:
                break
            details = await get_vacancy_details(page, v)
            if not details:
                seen_ids.add(v["id"])
                continue
            if not details["salary"] or "не указана" in details["salary"].lower():
                seen_ids.add(v["id"])
                continue
            city = details["location"].split(",")[0].strip()
            company = details["company"].strip()
            if city in used_cities or company in used_companies:
                seen_ids.add(v["id"])
                continue
            used_cities.add(city)
            used_companies.add(company)
            vacancies_to_send.append(details)
            seen_ids.add(v["id"])

        for idx, details in enumerate(vacancies_to_send):
            hashtags = build_hashtags(details)
            caption = (
                f"🔥 <b>{details['title']}</b>\n\n"
                f"🏢 <b>{details['company']}</b>\n"
                f"💰 {details['salary']}\n"
                f"📍 {details['location']}\n"
                f"✅ Опыт: {details['experience']}\n\n"
                f"📝 <b>Краткое описание:</b>\n{details['description']}\n\n"
                f"🔗 <a href='{details['link']}'>Откликнуться на hh.ru</a>\n\n"
                f"{hashtags}\\n\\n"
                f"⚠️ <b>Проверяйте работодателя и условия</b>: среди вакансий могут встречаться мошенники. Администрация канала не несёт ответственности за действия работодателей."
            )
            try:
                image_path = await generate_vacancy_image(page, details, idx)
                photo = FSInputFile(image_path)
                await bot.send_photo(
                    chat_id=CHANNEL_ID,
                    photo=photo,
                    caption=caption,
                    reply_markup=InlineKeyboardMarkup(
                        inline_keyboard=[[InlineKeyboardButton(text="🔎 Найти вакансии под себя", url="https://t.me/v_rabotebot")]]
                    ),
                )
                print(f"Отправлено: {details['title']}")
                if os.path.exists(image_path):
                    os.remove(image_path)
                if os.path.exists(f"card_{idx}.html"):
                    os.remove(f"card_{idx}.html")
            except Exception as e:
                print(f"Ошибка отправки: {e}")

        await save_seen_vacancies(seen_ids)
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())