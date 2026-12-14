import asyncio
import json
import os
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart, CommandObject
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, WebAppInfo, InlineKeyboardMarkup, InlineKeyboardButton, LabeledPrice, PreCheckoutQuery
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramRetryAfter
from playwright.async_api import async_playwright
from urllib.parse import quote
from aiohttp import web
from yookassa import Configuration, Payment

# =====================================================================
# ⚠️ НАСТРОЙКИ БОТА
# =====================================================================
BOT_TOKEN = "9235980172:AAHqWF4v9cAKyCXTrWTsExTyIFgSA-Y2GjQ" # Вставь свой токен бота
WEB_APP_URL = "https://vakansii-bot.pages.dev/" 
CHANNEL_ID = "-1003893782273" 
CHANNEL_LINK = "https://t.me/vakansiidoma" 
OWNER_ID = 313971299 

# ТОКЕН ЮKASSA ДЛЯ TELEGRAM (Без дат и пробелов!)
PROVIDER_TOKEN = "390540012:LIVE:106778"

# --- НАСТРОЙКИ ДЛЯ СБП (ПРЯМОЙ API) ---
YOOKASSA_SHOP_ID = "1560508" # Твой ShopID
YOOKASSA_SECRET_KEY = "live_jq5HmjXduDeXy2G28-acuZWwgHbfkWb91AEIPdgHU34" 
# =====================================================================

# Инициализация ЮKassa для СБП
Configuration.account_id = YOOKASSA_SHOP_ID
Configuration.secret_key = YOOKASSA_SECRET_KEY

HISTORY_FILE = "user_history.json" 
LIMITS_FILE = "user_limits.json" 
REFERRALS_FILE = "referrals.json"

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

# --- РАБОТА С ФАЙЛАМИ ---
def load_json(file):
    if os.path.exists(file):
        with open(file, "r", encoding="utf-8") as f: return json.load(f)
    return {}

def save_json(file, data):
    with open(file, "w", encoding="utf-8") as f: json.dump(data, f)

async def is_subscribed(user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        return member.status in ["member", "administrator", "creator"]
    except Exception as e:
        return False 

# --- КЛАВИАТУРЫ ---
def get_main_keyboard():
    web_app = WebAppInfo(url=WEB_APP_URL)
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="⚙️ Настроить и искать", web_app=web_app)],
            [KeyboardButton(text="🚀 Найти работу быстро")],
            [KeyboardButton(text="🎁 Пригласить друга")],
            [KeyboardButton(text="🛠 Техподдержка и реклама")] 
        ],
        resize_keyboard=True 
    )

def get_subscribe_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Подписаться на канал", url=CHANNEL_LINK)],
        [InlineKeyboardButton(text="✅ Я подписался", callback_data="check_sub")]
    ])

def get_tariffs_keyboard():
    # Кнопки выбора тарифа
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⭐ Premium (200 ₽)", callback_data="select_premium")],
        [InlineKeyboardButton(text="👑 VIP (990 ₽)", callback_data="select_vip")]
    ])

def get_payment_method_keyboard(tier):
    # Кнопки выбора способа оплаты для конкретного тарифа
    price = "200" if tier == "premium" else "990"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"💳 Оплатить картой / ЮMoney ({price} ₽)", callback_data=f"pay_card_{tier}")],
        [InlineKeyboardButton(text=f"📱 Оплатить через СБП ({price} ₽)", callback_data=f"pay_sbp_{tier}")]
    ])

def get_tariffs_text():
    return (
        "🚀 <b>Найти работу быстро</b>\n\n"
        "Выберите тариф, который поможет вам найти работу в кратчайшие сроки:\n\n"
        "⭐ <b>Premium (200 ₽ / 5 дней)</b>\n"
        "• До <b>10 вакансий в день</b>.\n\n"
        "👑 <b>VIP (990 ₽ / 30 дней)</b>\n"
        "• До <b>20 вакансий в день</b>.\n"
        "• <b>Фильтр «Мало откликов»</b>: только вакансии с минимальной конкуренцией!\n\n"
        "👇 Выберите подходящий вариант:"
    )

# --- СТАРТ ---
@dp.message(CommandStart(deep_link=True))
async def start_cmd_deeplink(message: types.Message, command: CommandObject):
    referrer_id = command.args
    if not await is_subscribed(message.from_user.id):
        await message.answer("👋 Привет! Подпишись на наш канал 👇", reply_markup=get_subscribe_keyboard())
        return
    
    user_id = str(message.from_user.id)
    if referrer_id and referrer_id != user_id:
        referrals = load_json(REFERRALS_FILE)
        if user_id not in referrals.get("invited_users", []):
            referrals.setdefault("invited_users", []).append(user_id)
            referrals.setdefault(referrer_id, []).append(user_id)
            save_json(REFERRALS_FILE, referrals)
            
            if len(referrals[referrer_id]) >= 10:
                limits = load_json(LIMITS_FILE)
                user_data = limits.get(referrer_id, {"tier": "free", "expires_at": ""})
                user_data.setdefault("tier", "free")
                user_data.setdefault("expires_at", "")
                
                today = datetime.now().date()
                if user_data["tier"] != "free" and user_data["expires_at"]:
                    exp_date = datetime.strptime(user_data["expires_at"], "%Y-%m-%d").date()
                    new_exp = exp_date + timedelta(days=3)
                else:
                    new_exp = today + timedelta(days=3)
                
                user_data["tier"] = "premium"
                user_data["expires_at"] = new_exp.strftime("%Y-%m-%d")
                limits[referrer_id] = user_data
                save_json(LIMITS_FILE, limits)
                
                try: await bot.send_message(int(referrer_id), "🎉 Вы пригласили 10 друзей и получили Premium на 3 дня!")
                except: pass

    await message.answer("👋 Привет! Настрой фильтры в приложении 👇", reply_markup=get_main_keyboard())

@dp.message(CommandStart())
async def start_cmd(message: types.Message):
    if not await is_subscribed(message.from_user.id):
        await message.answer("👋 Привет! Подпишись на наш канал 👇", reply_markup=get_subscribe_keyboard())
        return
    await message.answer("👋 Привет! Настрой фильтры в приложении 👇", reply_markup=get_main_keyboard())

@dp.message(F.text == "🚀 Найти работу быстро")
async def fast_job_search(message: types.Message):
    await message.answer(get_tariffs_text(), reply_markup=get_tariffs_keyboard())

@dp.message(F.text == "🎁 Пригласить друга")
async def invite_friend(message: types.Message):
    user_id = str(message.from_user.id)
    referrals = load_json(REFERRALS_FILE)
    invited_count = len(referrals.get(user_id, []))
    bot_info = await bot.get_me()
    invite_link = f"https://t.me/{bot_info.username}?start={user_id}"
    text = f"🎁 Пригласи <b>10 друзей</b> и получи <b>Premium на 3 дня</b>!\n\nТвой прогресс: <b>{invited_count} / 10</b>\n\nТвоя ссылка:\n<code>{invite_link}</code>"
    await message.answer(text)

@dp.message(F.text == "🛠 Техподдержка и реклама")
async def support_and_ads(message: types.Message):
    await message.answer("💬 <b>Техподдержка и реклама</b>\n\nНапишите мне: 👉 @harley_174")

@dp.callback_query(F.data == "check_sub")
async def check_sub_callback(callback: types.CallbackQuery):
    if await is_subscribed(callback.from_user.id):
        await callback.message.delete()
        await callback.message.answer("✅ Подписка подтверждена!", reply_markup=get_main_keyboard())
    else:
        await callback.answer("❌ Ты еще не подписался!", show_alert=True)

# --- ПОИСК ВАКАНСИЙ ---
async def search_hh(query, city, salary, format_val, experience, user_history, limit=3, is_vip=False):
    results = []
    seen_companies = set()
    browser = None
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            search_text = query
            if city.strip(): search_text += f" {city}"
            url = f"https://hh.ru/search/vacancy?text={quote(search_text)}&area=113&order_by=publication_time&only_with_salary=true"
            if format_val == "remote": url += "&schedule=remote"
            elif format_val == "office": url += "&schedule=fullDay"
            if experience and experience != "any": url += f"&experience={experience}"
            
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(3000)
            await page.wait_for_selector('[data-qa="vacancy-serp__vacancy"]', timeout=10000)
            cards = await page.query_selector_all('[data-qa="vacancy-serp__vacancy"]')
            links_to_check = []
            for card in cards:
                try:
                    title_el = await card.query_selector('[data-qa="serp-item__title"]')
                    if not title_el: continue
                    link = await title_el.get_attribute("href")
                    clean_link = link.split("?")[0]
                    vac_id = clean_link.split("/")[-1]
                    if vac_id not in user_history:
                        links_to_check.append((clean_link, vac_id))
                except Exception: continue
            
            for clean_link, vac_id in links_to_check:
                if len(results) >= limit: break
                try:
                    await page.goto(clean_link, wait_until="domcontentloaded", timeout=20000)
                    await page.wait_for_timeout(1500)
                    if is_vip:
                        resp_el = await page.query_selector('[data-qa="vacancy-view-response-count"]')
                        if resp_el:
                            text = await resp_el.inner_text()
                            import re
                            nums = re.findall(r'\d+', text)
                            if nums and int(nums[0]) > 5: continue
                    title_el = await page.query_selector('[data-qa="vacancy-title"]')
                    title = await title_el.inner_text() if title_el else "Без названия"
                    company_el = await page.query_selector('[data-qa="vacancy-company-name"]')
                    company = await company_el.inner_text() if company_el else "Компания скрыта"
                    if company in seen_companies: continue
                    salary_el = await page.query_selector('[data-qa="vacancy-salary"]')
                    salary_text = await salary_el.inner_text() if salary_el else "ЗП скрыта"
                    desc_el = await page.query_selector('[data-qa="vacancy-description"]')
                    description = (await desc_el.inner_text())[:200].strip().replace("\n", " ") + "..." if desc_el else ""
                    seen_companies.add(company)
                    results.append({"title": title, "company": company, "salary": salary_text, "description": description, "link": clean_link, "id": vac_id})
                except Exception as e:
                    continue
    except Exception as e:
        print(f"Ошибка поиска (Playwright): {e}")
    finally:
        if browser: await browser.close()
    return results

@dp.message(F.web_app_data)
async def web_app_handler(message: types.Message):
    try:
        try:
            data = json.loads(message.web_app_data.data)
        except json.JSONDecodeError:
            await message.answer("⚠️ Ошибка данных из приложения. Попробуйте еще раз.")
            return

        if not await is_subscribed(message.from_user.id):
            await message.answer("❌ Подпишись на канал!", reply_markup=get_subscribe_keyboard())
            return
        
        user_id = str(message.from_user.id)
        today = datetime.now().strftime("%Y-%m-%d")
        limits = load_json(LIMITS_FILE)
        
        user_data = limits.get(user_id, {})
        user_data.setdefault("date", today)
        user_data.setdefault("count", 0)
        user_data.setdefault("tier", "free")
        user_data.setdefault("expires_at", "")
        
        if user_data["tier"] != "free" and user_data["expires_at"] and user_data["expires_at"] < today:
            user_data.update({"tier": "free", "count": 0, "date": today})
            limits[user_id] = user_data
            save_json(LIMITS_FILE, limits)

        if user_data["date"] != today:
            user_data.update({"date": today, "count": 0})
            limits[user_id] = user_data
            save_json(LIMITS_FILE, limits)
            
        if message.from_user.id == OWNER_ID:
            max_limit, is_vip, tier_name = 999999, True, "Owner"
        elif user_data["tier"] == "vip":
            max_limit, is_vip, tier_name = 20, True, "VIP"
        elif user_data["tier"] == "premium":
            max_limit, is_vip, tier_name = 10, False, "Premium"
        else:
            max_limit, is_vip, tier_name = 3, False, "Бесплатный"

        if user_data["count"] >= max_limit:
            await message.answer(f"🛑 Лимит исчерпан! Тариф: {tier_name}.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🚀 Тарифы и оплата", callback_data="show_tariffs")]]))
            return
        
        remaining_limit = max_limit - user_data["count"]
        if message.from_user.id == OWNER_ID: remaining_limit = 3
        
        history = load_json(HISTORY_FILE)
        user_history = history.get(user_id, [])
        
        wait_msg = await message.answer(f"⏳ Ищу вакансии... (Осталось: {remaining_limit})")
        vacancies = await search_hh(data.get('query', ''), data.get('city', ''), data.get('salary', ''), data.get('format', ''), data.get('experience', ''), user_history, remaining_limit, is_vip)

        if not vacancies:
            await wait_msg.edit_text("😔 Новых вакансий не нашлось.")
            return

        await wait_msg.edit_text(f"✅ Вот {len(vacancies)} новых вакансий:")
        
        for v in vacancies:
            text = f"🔥 <b>{v['title']}</b>\n🏢 {v['company']}\n💰 {v['salary']}\n\n📝 {v['description']}\n\n🔗 <a href='{v['link']}'>Откликнуться на hh.ru</a>"
            try:
                await message.answer(text, disable_web_page_preview=True)
            except TelegramRetryAfter as e:
                print(f"⚠️ Ждем {e.retry_after} сек...")
                await asyncio.sleep(e.retry_after)
                await message.answer(text, disable_web_page_preview=True)
            await asyncio.sleep(0.5)
            user_history.append(v['id'])

        if len(user_history) > 100: user_history = user_history[-100:]
        history[user_id] = user_history
        save_json(HISTORY_FILE, history)
        user_data["count"] += len(vacancies)
        limits[user_id] = user_data
        save_json(LIMITS_FILE, limits)

    except Exception as e:
        print(f"КРИТИЧЕСКАЯ ОШИБКА: {e}")
        try: await message.answer("⚠️ Произошла ошибка. Попробуйте позже.")
        except: pass

@dp.callback_query(F.data == "show_tariffs")
async def show_tariffs_callback(callback: types.CallbackQuery):
    await callback.message.edit_text(get_tariffs_text(), reply_markup=get_tariffs_keyboard())

# --- ВЫБОР ТАРИФА (ПОКАЗ СПОСОБОВ ОПЛАТЫ) ---
@dp.callback_query(F.data.startswith("select_"))
async def select_tariff(callback: types.CallbackQuery):
    tier = callback.data.split("_")[1]
    tier_name = "Premium" if tier == "premium" else "VIP"
    await callback.message.edit_text(
        f"Вы выбрали тариф <b>{tier_name}</b>.\nВыберите удобный способ оплаты:",
        reply_markup=get_payment_method_keyboard(tier)
    )
    await callback.answer()

# --- ОПЛАТА КАРТОЙ (ЧЕРЕЗ TELEGRAM) ---
@dp.callback_query(F.data.startswith("pay_card_"))
async def process_payment_card(callback: types.CallbackQuery):
    tier = callback.data.split("_")[2]
    
    if tier == "premium":
        title = "Premium на 5 дней"
        price = 200
        payload = "premium_5days"
        description = "Доступ к 10 вакансиям в день на 5 дней."
    else:
        title = "VIP на 30 дней"
        price = 990
        payload = "vip_30days"
        description = "Доступ к 20 вакансиям в день + фильтр «мало откликов» на 30 дней."

    try:
        await bot.send_invoice(
            chat_id=callback.from_user.id,
            title=title,
            description=description,
            payload=payload,
            provider_token=PROVIDER_TOKEN,
            currency="RUB",
            prices=[LabeledPrice(label=title, amount=price * 100)],
            start_parameter="create_invoice"
        )
    except Exception as e:
        await callback.message.answer(f"❌ Ошибка карты: {e}")
    await callback.answer()

# --- ОПЛАТА ЧЕРЕЗ СБП (ЧЕРЕЗ API ЮKASSA) ---
@dp.callback_query(F.data.startswith("pay_sbp_"))
async def process_payment_sbp(callback: types.CallbackQuery):
    tier = callback.data.split("_")[2]
    
    if tier == "premium":
        amount_value = "200.00"
        description = "Premium на 5 дней"
        payload = "premium_5days"
    else:
        amount_value = "990.00"
        description = "VIP на 30 дней"
        payload = "vip_30days"

    try:
        # Создаем платеж именно через СБП
        payment = Payment.create({
            "amount": {"value": amount_value, "currency": "RUB"},
            "confirmation": {
                "type": "redirect",
                "return_url": "https://t.me/v_rabotebot" # Ссылка на бота для возврата
            },
            "capture": True,
            "description": description,
            "metadata": {"user_id": callback.from_user.id, "payload": payload},
            "payment_method": "sbp"
        })

        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📱 Перейти к оплате СБП", url=payment.confirmation.confirmation_url)]
        ])
        
        await callback.message.answer(
            f"Для завершения оплаты через СБП перейдите по ссылке ниже:",
            reply_markup=keyboard
        )
    except Exception as e:
        await callback.message.answer(f"❌ Ошибка СБП: {e}")
        print(f"Ошибка ЮKassa (СБП): {e}")
    
    await callback.answer()

# --- УСПЕШНАЯ ОПЛАТА КАРТОЙ (ОТ TELEGRAM) ---
@dp.pre_checkout_query()
async def process_pre_checkout_query(pre_checkout_query: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)

@dp.message(F.successful_payment)
async def process_successful_payment(message: types.Message):
    payload = message.successful_payment.invoice_payload
    await grant_tariff(str(message.from_user.id), payload)

# --- ВЕБ-СЕРВЕР ДЛЯ ПРИЕМА УВЕДОМЛЕНИЙ ОТ ЮKASSA (СБП) ---
async def yookassa_webhook(request):
    try:
        event_json = await request.json()
        if event_json.get('event') == 'payment.succeeded':
            payment_object = event_json.get('object', {})
            metadata = payment_object.get('metadata', {})
            
            user_id = metadata.get('user_id')
            payload = metadata.get('payload')
            
            if user_id and payload:
                await grant_tariff(str(user_id), payload)
                print(f"Пользователю {user_id} выдан тариф {payload} через СБП (вебхук).")
                
        return web.Response(status=200)
    except Exception as e:
        print(f"Ошибка обработки вебхука: {e}")
        return web.Response(status=500)

async def grant_tariff(user_id: str, payload: str):
    """Выдает тариф пользователю после успешной оплаты."""
    today = datetime.now().date()
    limits = load_json(LIMITS_FILE)
    user_data = limits.get(user_id, {})
    user_data.setdefault("date", today.strftime("%Y-%m-%d"))
    user_data.setdefault("count", 0)

    if payload == "premium_5days":
        expires = today + timedelta(days=5)
        tier_name = "Premium"
        user_data["tier"] = "premium"
    elif payload == "vip_30days":
        expires = today + timedelta(days=30)
        tier_name = "VIP"
        user_data["tier"] = "vip"
    else:
        return

    user_data["expires_at"] = expires.strftime("%Y-%m-%d")
    limits[user_id] = user_data
    save_json(LIMITS_FILE, limits)

    try:
        await bot.send_message(
            int(user_id),
            f"✅ <b>Оплата прошла успешно!</b>\n\n"
            f"Вы оформили тариф <b>{tier_name}</b> до {user_data['expires_at']}.\n"
            "Спасибо за поддержку!"
        )
    except Exception as e:
        print(f"Не удалось уведомить пользователя {user_id}: {e}")

async def main():
    # Запускаем веб-сервер для вебхуков (нужен для СБП)
    app = web.Application()
    app.router.add_post('/yookassa/webhook', yookassa_webhook)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', 8080) 
    await site.start()
    print("Веб-сервер для вебхуков запущен на порту 8080")

    print("Бот с оплатой (Карта/ЮMoney + СБП) запущен!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())