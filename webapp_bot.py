import asyncio
import json
import os
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, WebAppInfo
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from playwright.async_api import async_playwright
from urllib.parse import quote

# ⚠️ ВСТАВЬ СВОЙ ТОКЕН И ССЫЛКУ ОТ CLOUDFLARE!
BOT_TOKEN = "9235980172:AAHqWF4v9cAKyCXTrWTsExTyIFgSA-Y2GjQ"
WEB_APP_URL = "https://vakansii-bot.pages.dev/" 

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

# --- ФУНКЦИЯ ПОИСКА ВАКАНСИЙ ---
async def search_hh(query, city, salary, limit=3):
    results = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        
        # Формируем ссылку для поиска. area=113 (Россия), schedule=remote (если удаленка)
        url = f"https://hh.ru/search/vacancy?text={quote(query)}&area=113&order_by=publication_time"
        
        if city == "Удаленно":
            url += "&schedule=remote"
        
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(3000)
            await page.wait_for_selector('[data-qa="vacancy-serp__vacancy"]', timeout=10000)

            cards = await page.query_selector_all('[data-qa="vacancy-serp__vacancy"]')
            
            for card in cards:
                if len(results) >= limit:
                    break
                    
                try:
                    title_el = await card.query_selector('[data-qa="serp-item__title"]')
                    if not title_el: continue
                    title = await title_el.inner_text()
                    link = await title_el.get_attribute("href")
                    
                    company_el = await card.query_selector('[data-qa="vacancy-serp__vacancy-employer"]')
                    company = await company_el.inner_text() if company_el else "Компания не указана"
                    
                    salary_el = await card.query_selector('[data-qa="vacancy-serp__vacancy-compensation"]')
                    salary_text = await salary_el.inner_text() if salary_el else "ЗП не указана"
                    
                    # Фильтр по зарплате (если зп не указана или меньше нужной - пропускаем)
                    # Простой фильтр: если цифра в вакансии меньше нужной, но мы оставим это на потом, 
                    # чтобы не усложнять код парсинга цифр из текста.
                    
                    results.append({
                        "title": title,
                        "company": company,
                        "salary": salary_text,
                        "link": link.split("?")[0]
                    })
                except Exception:
                    continue
        except Exception as e:
            print(f"Ошибка поиска: {e}")
            
        await browser.close()
    return results

# --- КОМАНДА /start ---
@dp.message(Command("start"))
async def start_cmd(message: types.Message):
    web_app = WebAppInfo(url=WEB_APP_URL)
    keyboard = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="⚙️ Настроить и искать", web_app=web_app)]],
        resize_keyboard=True 
    )
    await message.answer(
        "👋 Привет! Настрой свои фильтры в приложении, и я найду для тебя лучшие вакансии.\n\n"
        "👇 Жми на кнопку внизу экрана:",
        reply_markup=keyboard
    )

# --- ПРИЕМ ДАННЫХ ИЗ ПРИЛОЖЕНИЯ ---
@dp.message(F.web_app_data)
async def web_app_handler(message: types.Message):
    data = json.loads(message.web_app_data.data)
    
    query = data.get('query', 'Разработчик')
    city = data.get('city', 'Удаленно')
    salary = data.get('salary', '100000')
    
    # Проверка на "платность" (пока всем выдаем 3 вакансии)
    # В будущем здесь будет проверка: if user_id in premium_users: limit = 10
    limit = 3 
    
    wait_msg = await message.answer(f"⏳ Ищу вакансии по запросу «{query}» ({city})...\nЭто займет около 10-15 секунд.")

    vacancies = await search_hh(query, city, salary, limit)

    if not vacancies:
        await wait_msg.edit_text("😔 К сожалению, по твоим фильтрам ничего не нашлось. Попробуй изменить запрос.")
        return

    await wait_msg.edit_text(f"✅ Нашел {len(vacancies)} вакансий для тебя:")

    for v in vacancies:
        text = (
            f"🔥 <b>{v['title']}</b>\n"
            f"🏢 {v['company']}\n"
            f"💰 {v['salary']}\n"
            f"🔗 <a href='{v['link']}'>Откликнуться на hh.ru</a>"
        )
        await message.answer(text, disable_web_page_preview=True)
        await asyncio.sleep(0.5) # Пауза между сообщениями

async def main():
    print("Бот с поиском вакансий запущен!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())