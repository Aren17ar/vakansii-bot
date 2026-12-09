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
from aiogram.types import FSInputFile

# =====================================================================
# ⚠️ НАСТРОЙКИ (ОБЯЗАТЕЛЬНО ЗАМЕНИТЕ НА СВОИ!)
# =====================================================================
BOT_TOKEN = "9235980172:AAHqWF4v9cAKyCXTrWTsExTyIFgSA-Y2GjQ"
CHANNEL_ID = "-1003893782273"  # Обязательно с минусом в начале!
# =====================================================================

SEEN_FILE = "seen_vacancies.json"

SEARCH_URLS = [
    "https://hh.ru/search/vacancy?schedule=remote&area=113&experience=noExperience&order_by=publication_time",
    "https://hh.ru/search/vacancy?schedule=remote&area=113&experience=between1And3&order_by=publication_time",
    "https://hh.ru/search/vacancy?schedule=remote&area=113&experience=between3And6&order_by=publication_time",
    "https://hh.ru/search/vacancy?schedule=remote&area=113&experience=moreThan6&order_by=publication_time",
]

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
                title_element = await card.query_selector('[data-qa="serp-item__title"]')
                if not title_element: continue
                
                link = await title_element.get_attribute("href")
                clean_link = link.split("?")[0]
                vacancy_id = clean_link.split("/")[-1]

                if vacancy_id not in seen_ids:
                    new_vacancies.append({"id": vacancy_id, "link": clean_link})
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
        experience = await exp_el.inner_text() if exp_el else "Не указан"
        
        desc_el = await page.query_selector('[data-qa="vacancy-description"]')
        description = ""
        if desc_el:
            raw_desc = await desc_el.inner_text()
            description = raw_desc[:400].strip().replace("\n", " ") + "..."

        return {
            "title": title,
            "salary": salary,
            "company": company,
            "location": location,
            "experience": experience,
            "description": description,
            "link": vacancy["link"]
        }
    except Exception as e:
        print(f"Ошибка при парсинге деталей: {e}")
        return None

# --- ФУНКЦИЯ ГЕНЕРАЦИИ КАРТИНКИ-КАРТОЧКИ ---
async def generate_vacancy_image(page, details, index):
    # Формируем HTML-код карточки (дизайн как на твоем скриншоте)
    html_content = f"""
    <html>
    <head>
    <meta charset="utf-8">
    <style>
        body {{
            font-family: 'Arial', sans-serif;
            background-color: #ffffff;
            margin: 0;
            padding: 40px;
            display: flex;
            justify-content: center;
        }}
        .card {{
            background: #ffffff;
            width: 800px;
            border-radius: 20px;
            box-shadow: 0 10px 30px rgba(0,0,0,0.1);
            display: flex;
            overflow: hidden;
            border: 1px solid #e0e0e0;
        }}
        .left-bar {{
            background-color: #FFD700; /* Желтая полоса */
            width: 15px;
        }}
        .content {{
            padding: 40px;
            flex-grow: 1;
        }}
        .badge {{
            color: #888;
            font-size: 14px;
            font-weight: bold;
            letter-spacing: 1px;
            text-transform: uppercase;
            margin-bottom: 20px;
        }}
        h1 {{
            font-size: 32px;
            color: #111;
            margin: 0 0 20px 0;
        }}
        .salary {{
            color: #1DB954; /* Зеленая зарплата */
            font-size: 28px;
            font-weight: bold;
            margin-bottom: 15px;
        }}
        .details {{
            color: #666;
            font-size: 18px;
            margin-bottom: 30px;
            line-height: 1.5;
        }}
        .btn {{
            background-color: #2A81D9; /* Синяя кнопка */
            color: white;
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
    
    # Сохраняем HTML во временный файл
    file_name = f"card_{index}.html"
    with open(file_name, "w", encoding="utf-8") as f:
        f.write(html_content)
        
    # Открываем его в браузере и делаем скриншот
    await page.goto(f"file://{os.path.abspath(file_name)}")
    await page.wait_for_timeout(500) # Даем шрифтам загрузиться
    
    image_path = f"vacancy_{index}.png"
    # Делаем скриншот именно карточки (класс .card)
    element = await page.query_selector('.card')
    await element.screenshot(path=image_path)
    
    return image_path


async def main():
    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    seen_ids = await load_seen_vacancies()
    print(f"В памяти {len(seen_ids)} уже отправленных вакансий.")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        while True:
            moscow_tz = ZoneInfo("Europe/Moscow")
            now = datetime.now(moscow_tz)
            
            if 6 <= now.hour < 17:
                print(f"\n--- Время по Москве: {now.strftime('%H:%M')}. Начинаю поиск вакансий ---")
                all_new_vacancies = []

                for url in SEARCH_URLS:
                    new_vacs = await fetch_vacancies(page, url, seen_ids)
                    all_new_vacancies.extend(new_vacs)
                    await asyncio.sleep(random.uniform(1, 3))

                unique_new_vacancies = {v["id"]: v for v in all_new_vacancies}.values()

                if unique_new_vacancies:
                    print(f"Найдено {len(unique_new_vacancies)} новых. Ищу 2 разные компании в разных городах с зарплатой...")

                    vacancies_to_send = []
                    used_cities = set()
                    used_companies = set()

                    for v in unique_new_vacancies:
                        if len(vacancies_to_send) >= 2:
                            break 

                        print(f"Загружаю детали для: {v['link']}")
                        details = await get_vacancy_details(page, v)
                        
                        if not details:
                            seen_ids.add(v["id"])
                            continue

                        if not details['salary'] or "не указана" in details['salary'].lower():
                            print(f"⏩ Пропускаю (нет зарплаты): {details['title']}")
                            seen_ids.add(v["id"])
                            continue

                        city = details['location'].split(',')[0].strip()
                        company = details['company'].strip()

                        if city in used_cities or company in used_companies:
                            print(f"⏩ Пропускаю (город или компания уже есть): {details['title']}")
                            seen_ids.add(v["id"])
                            continue

                        used_cities.add(city)
                        used_companies.add(company)
                        vacancies_to_send.append(details)
                        seen_ids.add(v["id"])

                    # Отправка отобранных вакансий
                    for idx, details in enumerate(vacancies_to_send):
                        message_text = (
                            f"🔥 <b>{details['title']}</b>\n\n"
                            f"🏢 <b>{details['company']}</b>\n"
                            f"💰 {details['salary']}\n"
                            f"📍 {details['location']}\n"
                            f"✅ Опыт: {details['experience']}\n\n"
                            f"📝 <b>Краткое описание:</b>\n"
                            f"{details['description']}\n\n"
                            f"🔗 <a href='{details['link']}'>Откликнуться на hh.ru</a>"
                        )
                        
                        try:
                            # Генерируем картинку-карточку
                            print(f"🖼️ Рисую карточку для: {details['title']}")
                            image_path = await generate_vacancy_image(page, details, idx)
                            
                            # Отправляем сгенерированную карточку
                            photo = FSInputFile(image_path)
                            await bot.send_photo(
                                chat_id=CHANNEL_ID,
                                photo=photo,
                                caption=message_text
                            )
                            print(f"✅ Отправлено: {details['title']}")
                            
                            # Удаляем временные файлы, чтобы не засорять память
                            if os.path.exists(image_path): os.remove(image_path)
                            html_file = f"card_{idx}.html"
                            if os.path.exists(html_file): os.remove(html_file)
                            
                        except Exception as e:
                            print(f"❌ Ошибка при создании или отправке карточки: {e}")
                            # Если картинка не удалась, отправляем хотя бы текст
                            try:
                                await bot.send_message(CHANNEL_ID, message_text, disable_web_page_preview=True)
                            except:
                                pass
                    
                    await save_seen_vacancies(seen_ids)
                else:
                    print("Новых вакансий не найдено.")
            else:
                print(f"\n--- Время по Москве: {now.strftime('%H:%M')}. Нерабочее время (работаем с 6 до 17). Отдыхаю ---")

            print("Сплю 3 часа...")
            await asyncio.sleep(10800)

        await browser.close()

if __name__ == "__main__":
    asyncio.run(main())