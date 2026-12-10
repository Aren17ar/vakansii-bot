import asyncio
import json
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, WebAppInfo, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from playwright.async_api import async_playwright
from urllib.parse import quote

# =====================================================================
# ⚠️ ВСТАВЬ СВОИ ДАННЫЕ!
# =====================================================================
BOT_TOKEN = "9235980172:AAHqWF4v9cAKyCXTrWTsExTyIFgSA-Y2GjQ"
WEB_APP_URL = "https://vakansii-bot.pages.dev/" 

# ID твоего канала с вакансиями (обязательно с минусом!)
CHANNEL_ID = "-1003893782273" 
# Ссылка на твой канал (для кнопки "Подписаться" - вставь свою!)
CHANNEL_LINK = "https://t.me/vakansiidoma" 
# =====================================================================

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

# --- ФУНКЦИЯ ПРОВЕРКИ ПОДПИСКИ ---
async def is_subscribed(user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        return member.status in ["member", "administrator", "creator"]
    except Exception as e:
        print(f"Ошибка проверки подписки: {e}")
        return False 

# --- КЛАВИАТУРЫ ---
def get_main_keyboard():
    web_app = WebAppInfo(url=WEB_APP_URL)
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="⚙️ Настроить и искать", web_app=web_app)],
            [KeyboardButton(text="🛠 Техподдержка", url="https://t.me/harley_174")] # Твоя кнопка ТП
        ],
        resize_keyboard=True 
    )

def get_subscribe_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Подписаться на канал", url=CHANNEL_LINK)],
        [InlineKeyboardButton(text="✅ Я подписался", callback_data="check_sub")]
    ])

# --- КОМАНДА /start ---
@dp.message(Command("start"))
async def start_cmd(message: types.Message):
    if not await is_subscribed(message.from_user.id):
        await message.answer(
            "👋 Привет! Чтобы пользоваться ботом, <b>обязательно подпишись</b> на наш канал с вакансиями.\n\n"
            "После подписки нажми на кнопку «Я подписался» 👇",
            reply_markup=get_subscribe_keyboard()
        )
        return

    await message.answer(
        "👋 Привет! Настрой фильтры в приложении, и я найду лучшие вакансии с указанной зарплатой.\n\n"
        "👇 Жми на кнопку внизу экрана:",
        reply_markup=get_main_keyboard()
    )

# --- КНОПКА "Я ПОДПИСАЛСЯ" ---
@dp.callback_query(F.data == "check_sub")
async def check_sub_callback(callback: types.CallbackQuery):
    if await is_subscribed(callback.from_user.id):
        await callback.message.delete()
        await callback.message.answer(
            "✅ Отлично! Подписка подтверждена. Теперь ты можешь пользоваться ботом.",
            reply_markup=get_main_keyboard()
        )
    else:
        await callback.answer("❌ Ты еще не подписался на канал!", show_alert=True)

# --- ФУНКЦИЯ ПОИСКА ВАКАНСИЙ ---
async def search_hh(query, city, salary, limit=3):
    results = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        
        search_text = f"{query} {city}" if "удален" not in city.lower() else query
        
        # only_with_salary=true — ищем ТОЛЬКО вакансии с указанной ЗП
        url = f"https://hh.ru/search/vacancy?text={quote(search_text)}&area=113&order_by=publication_time&only_with_salary=true"
        
        if "удален" in city.lower():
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
                    
                    results.append({
                        "title": title, "company": company, "salary": salary_text, "link": link.split("?")[0]
                    })
                except Exception:
                    continue
        except Exception as e:
            print(f"Ошибка поиска: {e}")
            
        await browser.close()
    return results

# --- ПРИЕМ ДАННЫХ ИЗ ПРИЛОЖЕНИЯ ---
@dp.message(F.web_app_data)
async def web_app_handler(message: types.Message):
    if not await is_subscribed(message.from_user.id):
        await message.answer(
            "❌ Кажется, ты отписался от нашего канала. Пожалуйста, подпишись снова, чтобы пользоваться ботом.",
            reply_markup=get_subscribe_keyboard()
        )
        return

    data = json.loads(message.web_app_data.data)
    query = data.get('query', 'Разработчик')
    city = data.get('city', 'Удаленно')
    salary = data.get('salary', '100000')
    
    # Лимит для бесплатной версии - 3 вакансии
    limit = 3 
    
    wait_msg = await message.answer(f"⏳ Ищу вакансии «{query}» ({city}) с зарплатой...\nЭто займет около 10-15 секунд.")

    vacancies = await search_hh(query, city, salary, limit)

    if not vacancies:
        await wait_msg.edit_text("😔 К сожалению, вакансий с указанной ЗП по твоим фильтрам не нашлось. Попробуй изменить запрос или город.")
        return

    await wait_msg.edit_text(f"✅ Вот {len(vacancies)} лучших вакансий для тебя:")

    for v in vacancies:
        text = (
            f"🔥 <b>{v['title']}</b>\n"
            f"🏢 {v['company']}\n"
            f"💰 {v['salary']}\n"
            f"🔗 <a href='{v['link']}'>Откликнуться на hh.ru</a>"
        )
        await message.answer(text, disable_web_page_preview=True)
        await asyncio.sleep(0.5)

    # --- УВЕДОМЛЕНИЕ О ПРЕМИУМЕ (Появляется после 3 вакансий) ---
    premium_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💎 Купить Premium (10 вакансий в день)", callback_data="buy_premium")]
    ])
    await message.answer(
        "✨ <b>Хочешь больше?</b>\n"
        "Оформи Premium и получай <b>10 лучших вакансий каждый день</b> с минимальным откликом!",
        reply_markup=premium_kb
    )

@dp.callback_query(F.data == "buy_premium")
async def buy_premium(callback: types.CallbackQuery):
    await callback.message.answer("💳 <b>Оплата скоро появится!</b>\nМы уже работаем над подключением платежной системы. Следите за обновлениями!")
    await callback.answer()

async def main():
    print("Бот с поиском вакансий запущен!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())