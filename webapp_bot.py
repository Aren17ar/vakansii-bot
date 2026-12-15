import asyncio
import json
import os
import re
from datetime import datetime, timedelta
from urllib.parse import quote

from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart, CommandObject, Command
from aiogram.types import (
    ReplyKeyboardMarkup,
    KeyboardButton,
    WebAppInfo,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    LabeledPrice,
    PreCheckoutQuery,
    FSInputFile,
)
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramRetryAfter
from playwright.async_api import async_playwright
from aiohttp import web
from yookassa import Configuration, Payment

# =====================================================================
# ⚠️ НАСТРОЙКИ БОТА
# =====================================================================
BOT_TOKEN = os.environ["BOT_TOKEN"]
WEB_APP_URL = "https://vakansii-bot.pages.dev/"
CHANNEL_ID = "-1003893782273"
CHANNEL_LINK = "https://t.me/vakansiidoma"
OWNER_ID = 313971299

# ТОКЕН ЮKASSA ДЛЯ TELEGRAM (Карты/ЮMoney)
PROVIDER_TOKEN = os.environ["PROVIDER_TOKEN"]

# --- НАСТРОЙКИ ДЛЯ СБП (ПРЯМОЙ API) ---
YOOKASSA_SHOP_ID = os.environ["YOOKASSA_SHOP_ID"]
YOOKASSA_SECRET_KEY = os.environ["YOOKASSA_SECRET_KEY"]
# =====================================================================

BRAND_HASHTAG = "#vakansiidoma"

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
    tags = [BRAND_HASHTAG]
    tags += ["#вакансии", "#работа", "#удаленка", "#работаиздома"]

    exp = (details.get("experience") or "").lower()
    if "не треб" in exp or "нет опыта" in exp:
        tags += ["#безопыта", "#студентам"]
    elif "1" in exp and "3" in exp:
        tags += ["#опытот1года"]
    elif "3" in exp and "6" in exp:
        tags += ["#опыт3года"]
    elif "более" in exp or "6" in exp:
        tags += ["#senior", "#опытный"]

    title = (details.get("title") or "").lower()
    for key, extra in TOPIC_HASHTAGS.items():
        if key in title:
            tags += extra
            break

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

    tags += ["#подработка", "#фриланс", "#hh"]

    seen = set()
    unique = []
    for t in tags:
        if t not in seen:
            seen.add(t)
            unique.append(t)
    return " ".join(unique[:10])


Configuration.account_id = YOOKASSA_SHOP_ID
Configuration.secret_key = YOOKASSA_SECRET_KEY

HISTORY_FILE = "user_history.json"
LIMITS_FILE = "user_limits.json"
REFERRALS_FILE = "referrals.json"

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()


def load_json(file):
    if os.path.exists(file):
        with open(file, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_json(file, data):
    with open(file, "w", encoding="utf-8") as f:
        json.dump(data, f)


REFERRAL_REWARD_COUNT = 10
REFERRAL_REWARD_DAYS = 3
REFERRAL_LOCK = asyncio.Lock()


async def remember_referral_start(user_id: str, referrer_id: str | None = None):
    async with REFERRAL_LOCK:
        referrals = load_json(REFERRALS_FILE)
        pending = referrals.setdefault("pending_referrals", {})
        invited = referrals.setdefault("invited_users", [])
        known = referrals.setdefault("known_users", [])

        if user_id in pending or user_id in invited or user_id in known:
            return

        existing_user = user_id in load_json(LIMITS_FILE) or user_id in load_json(HISTORY_FILE)
        valid_referrer = (
            referrer_id
            and referrer_id.isdigit()
            and referrer_id != user_id
        )

        if existing_user or not valid_referrer:
            known.append(user_id)
        else:
            pending[user_id] = referrer_id

        save_json(REFERRALS_FILE, referrals)


async def grant_referral_reward(user_id: str):
    today = datetime.now().date()
    limits = load_json(LIMITS_FILE)
    user_data = limits.get(user_id, {})
    current_tier = user_data.get("tier", "free")

    try:
        current_expiry = datetime.strptime(user_data.get("expires_at", ""), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        current_expiry = today

    if current_tier != "free" and current_expiry >= today:
        expiry = current_expiry + timedelta(days=REFERRAL_REWARD_DAYS)
        granted_tier = current_tier
    else:
        expiry = today + timedelta(days=REFERRAL_REWARD_DAYS)
        granted_tier = "premium"

    user_data.update({
        "tier": granted_tier,
        "count": 0,
        "date": today.strftime("%Y-%m-%d"),
        "expires_at": expiry.strftime("%Y-%m-%d"),
    })
    limits[user_id] = user_data
    save_json(LIMITS_FILE, limits)

    try:
        await bot.send_message(
            int(user_id),
            f"🎉 Ты пригласил 10 новых пользователей! Бонус начислен: "
            f"<b>{'VIP' if granted_tier == 'vip' else 'Premium'} до {user_data['expires_at']}</b>."
        )
    except Exception:
        pass


async def complete_pending_referral(user_id: str):
    reward_referrer = None

    async with REFERRAL_LOCK:
        referrals = load_json(REFERRALS_FILE)
        pending = referrals.setdefault("pending_referrals", {})
        referrer_id = pending.pop(user_id, None)
        if not referrer_id:
            return False

        invited = referrals.setdefault("invited_users", [])
        known = referrals.setdefault("known_users", [])
        if (
            user_id == referrer_id
            or user_id in invited
            or user_id in load_json(LIMITS_FILE)
            or user_id in load_json(HISTORY_FILE)
        ):
            if user_id not in known:
                known.append(user_id)
            save_json(REFERRALS_FILE, referrals)
            return False

        invited.append(user_id)
        known.append(user_id)
        inviter_list = referrals.setdefault(referrer_id, [])
        if user_id not in inviter_list:
            inviter_list.append(user_id)

        rewarded = referrals.setdefault("rewarded_users", [])
        if len(inviter_list) >= REFERRAL_REWARD_COUNT and referrer_id not in rewarded:
            rewarded.append(referrer_id)
            reward_referrer = referrer_id

        save_json(REFERRALS_FILE, referrals)

    if reward_referrer:
        await grant_referral_reward(reward_referrer)
    return True


async def is_subscribed(user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        return member.status in ["member", "administrator", "creator"]
    except Exception:
        return False


@dp.message(Command("give_premium"))
async def give_premium_cmd(message: types.Message):
    if message.from_user.id != OWNER_ID:
        return
    await grant_tariff(str(message.from_user.id), "premium_5days")
    await message.answer("✅ Выдан тестовый Premium (можно получить 10 вакансий).")


@dp.message(Command("give_vip"))
async def give_vip_cmd(message: types.Message):
    if message.from_user.id != OWNER_ID:
        return
    await grant_tariff(str(message.from_user.id), "vip_30days")
    await message.answer("✅ Выдан тестовый VIP (20 вакансий + фильтр малых откликов).")


@dp.message(Command("reset_limit"))
async def reset_limit_cmd(message: types.Message):
    if message.from_user.id != OWNER_ID:
        return
    limits = load_json(LIMITS_FILE)
    uid = str(message.from_user.id)
    if uid in limits:
        limits[uid]["count"] = 0
        save_json(LIMITS_FILE, limits)
    await message.answer("✅ Счетчик на сегодня сброшен.")


def get_main_keyboard():
    web_app = WebAppInfo(url=WEB_APP_URL)
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="⚙️ Настроить и искать", web_app=web_app)],
            [KeyboardButton(text="🚀 Найти работу быстро")],
            [KeyboardButton(text="🎁 Пригласить друга")],
            [KeyboardButton(text="🛠 Техподдержка и реклама")],
        ],
        resize_keyboard=True,
    )


def get_subscribe_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📢 Подписаться на канал", url=CHANNEL_LINK)],
            [InlineKeyboardButton(text="✅ Я подписался", callback_data="check_sub")],
        ]
    )


def get_tariffs_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⭐ Купить Premium (200 ₽)", callback_data="select_premium")],
            [InlineKeyboardButton(text="👑 Купить VIP (990 ₽)", callback_data="select_vip")],
        ]
    )


def get_payment_method_keyboard(tier):
    price = "200" if tier == "premium" else "990"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"💳 Оплатить картой / ЮMoney ({price} ₽)", callback_data=f"pay_card_{tier}")],
            [InlineKeyboardButton(text=f"📱 Оплатить через СБП ({price} ₽)", callback_data=f"pay_sbp_{tier}")],
        ]
    )


def get_tariffs_text():
    return (
        "🚀 <b>Найти работу быстро</b>\n\n"
        "Выберите тариф:\n\n"
        "⭐ <b>Premium (200 ₽ / 5 дней)</b>\n• <b>10 вакансий в день</b>.\n\n"
        "👑 <b>VIP (990 ₽ / 30 дней)</b>\n• <b>20 вакансий в день</b>.\n"
        "• <b>Фильтр «Мало откликов»</b>.\n\n"
        "👇 Выберите вариант:"
    )


@dp.message(CommandStart(deep_link=True))
async def start_cmd_deeplink(message: types.Message, command: CommandObject):
    user_id = str(message.from_user.id)
    await remember_referral_start(user_id, command.args)

    if not await is_subscribed(message.from_user.id):
        await message.answer("👋 Привет! Подпишись на наш канал 👇", reply_markup=get_subscribe_keyboard())
        return

    await complete_pending_referral(user_id)
    await message.answer("👋 Привет! Настрой фильтры в приложении 👇", reply_markup=get_main_keyboard())


@dp.message(CommandStart())
async def start_cmd(message: types.Message):
    user_id = str(message.from_user.id)
    await remember_referral_start(user_id)

    if not await is_subscribed(message.from_user.id):
        await message.answer("👋 Привет! Подпишись на наш канал 👇", reply_markup=get_subscribe_keyboard())
        return

    await complete_pending_referral(user_id)
    await message.answer("👋 Привет! Настрой фильтры в приложении 👇", reply_markup=get_main_keyboard())


@dp.message(F.text == "🚀 Найти работу быстро")
async def fast_job_search(message: types.Message):
    await message.answer(get_tariffs_text(), reply_markup=get_tariffs_keyboard())


@dp.message(F.text == "🎁 Пригласить друга")
async def invite_friend(message: types.Message):
    user_id = str(message.from_user.id)
    referrals = load_json(REFERRALS_FILE)
    invited_count = len(referrals.get(user_id, []))
    bonus_received = user_id in referrals.get("rewarded_users", [])
    bot_info = await bot.get_me()
    invite_link = f"https://t.me/{bot_info.username}?start={user_id}"

    if bonus_received:
        progress_text = "✅ Бонус Premium на 3 дня уже начислен."
    else:
        progress_text = (
            f"Прогресс: <b>{min(invited_count, REFERRAL_REWARD_COUNT)} / "
            f"{REFERRAL_REWARD_COUNT}</b>"
        )

    text = (
        f"🎁 Пригласи <b>10 новых пользователей</b> и получи "
        f"<b>Premium на 3 дня</b>!\n"
        f"Друг засчитывается, когда запустит бота по ссылке и подпишется на канал.\n\n"
        f"{progress_text}\n\n"
        f"Твоя ссылка:\n<a href='{invite_link}'>Открыть приглашение</a>"
    )
    share_text = "Попробуй бота с удалёнными вакансиями. За 10 новых пользователей по моей ссылке я получу 3 дня Premium."
    share_url = (
        "https://t.me/share/url?"
        f"url={quote(invite_link, safe='')}&text={quote(share_text)}"
    )
    share_keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text="📤 Поделиться приглашением", url=share_url)
        ]]
    )
    await message.answer(text, reply_markup=share_keyboard)


@dp.message(F.text == "🛠 Техподдержка и реклама")
async def support_and_ads(message: types.Message):
    await message.answer("💬 <b>Техподдержка и реклама</b>\n\nНапишите мне: 👉 @harley_174")


@dp.callback_query(F.data == "check_sub")
async def check_sub_callback(callback: types.CallbackQuery):
    if await is_subscribed(callback.from_user.id):
        await complete_pending_referral(str(callback.from_user.id))
        await callback.message.delete()
        await callback.message.answer("✅ Подписка подтверждена!", reply_markup=get_main_keyboard())
    else:
        await callback.answer("❌ Ты еще не подписался!", show_alert=True)


async def search_hh(query, city, salary, format_val, experience, user_history, limit=3, is_vip=False):
    results = []
    seen_companies = set()
    browser = None
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            search_text = query
            if city.strip():
                search_text += f" {city}"
            url = f"https://hh.ru/search/vacancy?text={quote(search_text)}&area=113&order_by=publication_time&only_with_salary=true"
            if format_val == "remote":
                url += "&schedule=remote"
            elif format_val == "office":
                url += "&schedule=fullDay"
            if experience and experience != "any":
                url += f"&experience={experience}"

            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(3000)
            await page.wait_for_selector('[data-qa="vacancy-serp__vacancy"]', timeout=10000)
            cards = await page.query_selector_all('[data-qa="vacancy-serp__vacancy"]')
            links_to_check = []
            for card in cards:
                try:
                    title_el = await card.query_selector('[data-qa="serp-item__title"]')
                    if not title_el:
                        continue
                    link = await title_el.get_attribute("href")
                    clean_link = link.split("?")[0]
                    vac_id = clean_link.split("/")[-1]
                    if vac_id not in user_history:
                        links_to_check.append((clean_link, vac_id))
                except Exception:
                    continue

            for clean_link, vac_id in links_to_check:
                if len(results) >= limit:
                    break
                try:
                    await page.goto(clean_link, wait_until="domcontentloaded", timeout=20000)
                    await page.wait_for_timeout(1500)
                    if is_vip:
                        resp_el = await page.query_selector('[data-qa="vacancy-view-response-count"]')
                        if resp_el:
                            text = await resp_el.inner_text()
                            nums = re.findall(r"\d+", text)
                            if nums and int(nums[0]) > 5:
                                continue
                    title_el = await page.query_selector('[data-qa="vacancy-title"]')
                    title = await title_el.inner_text() if title_el else "Без названия"
                    company_el = await page.query_selector('[data-qa="vacancy-company-name"]')
                    company = await company_el.inner_text() if company_el else "Компания скрыта"
                    if company in seen_companies:
                        continue
                    salary_el = await page.query_selector('[data-qa="vacancy-salary"]')
                    salary_text = await salary_el.inner_text() if salary_el else "ЗП скрыта"
                    loc_el = await page.query_selector('[data-qa="vacancy-view-location"]')
                    if not loc_el:
                        loc_el = await page.query_selector('[data-qa="vacancy-view-raw-address"]')
                    location = await loc_el.inner_text() if loc_el else "Удаленно"
                    exp_el = await page.query_selector('[data-qa="vacancy-experience"]')
                    experience_text = await exp_el.inner_text() if exp_el else "Опыт не указан"
                    desc_el = await page.query_selector('[data-qa="vacancy-description"]')
                    description = (await desc_el.inner_text())[:200].strip().replace("\n", " ") + "..." if desc_el else ""

                    seen_companies.add(company)
                    results.append(
                        {
                            "title": title,
                            "company": company,
                            "salary": salary_text,
                            "location": location,
                            "experience": experience_text,
                            "description": description,
                            "link": clean_link,
                            "id": vac_id,
                        }
                    )
                except Exception:
                    continue
    except Exception as e:
        print(f"Ошибка поиска: {e}")
    finally:
        if browser:
            await browser.close()
    return results


async def generate_vacancy_image(page, details, index):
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
    element = await page.query_selector(".card")
    await element.screenshot(path=image_path)
    return image_path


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

        if user_data["tier"] == "vip":
            max_limit, is_vip, tier_name = 20, True, "VIP"
        elif user_data["tier"] == "premium":
            max_limit, is_vip, tier_name = 10, False, "Premium"
        else:
            max_limit, is_vip, tier_name = 3, False, "Бесплатный"

        if user_data["count"] >= max_limit:
            await message.answer(
                f"🛑 Лимит исчерпан! Тариф: {tier_name}. Вы уже получили {max_limit} вакансий на сегодня.",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[[InlineKeyboardButton(text="🚀 Тарифы и оплата", callback_data="show_tariffs")]]
                ),
            )
            return

        remaining_limit = max_limit - user_data["count"]
        history = load_json(HISTORY_FILE)
        user_history = history.get(user_id, [])

        wait_msg = await message.answer(f"⏳ Ищу вакансии... (Выдаю: {remaining_limit})")
        vacancies = await search_hh(
            data.get("query", ""),
            data.get("city", ""),
            data.get("salary", ""),
            data.get("format", ""),
            data.get("experience", ""),
            user_history,
            remaining_limit,
            is_vip,
        )

        if not vacancies:
            await wait_msg.edit_text("😔 Новых вакансий не нашлось.")
            return

        await wait_msg.edit_text(f"✅ Вот {len(vacancies)} новых вакансий:")

        for idx, v in enumerate(vacancies):
            hashtags = build_hashtags(v)
            text = (
                f"🔥 <b>{v['title']}</b>\n"
                f"🏢 {v['company']}\n"
                f"💰 {v['salary']}\n\n"
                f"📝 {v['description']}\n\n"
                f"🔗 <a href='{v['link']}'>Откликнуться на hh.ru</a>\n\n"
                f"{hashtags}"
            )
            try:
                async with async_playwright() as p:
                    browser = await p.chromium.launch(headless=True)
                    page = await browser.new_page()
                    image_path = await generate_vacancy_image(page, v, idx)
                    photo = FSInputFile(image_path)
                    await message.answer_photo(photo=photo, caption=text)
                    if os.path.exists(image_path):
                        os.remove(image_path)
                    if os.path.exists(f"card_{idx}.html"):
                        os.remove(f"card_{idx}.html")
                    await browser.close()
            except TelegramRetryAfter as e:
                print(f"⚠️ Ждем {e.retry_after} сек...")
                await asyncio.sleep(e.retry_after)
                await message.answer(text, disable_web_page_preview=True)
            except Exception as e:
                print(f"Ошибка отправки карточки: {e}")
                await message.answer(text, disable_web_page_preview=True)

            await asyncio.sleep(0.5)
            user_history.append(v["id"])

        if len(user_history) > 100:
            user_history = user_history[-100:]
        history[user_id] = user_history
        save_json(HISTORY_FILE, history)
        user_data["count"] += len(vacancies)
        limits[user_id] = user_data
        save_json(LIMITS_FILE, limits)

    except Exception as e:
        print(f"КРИТИЧЕСКАЯ ОШИБКА: {e}")
        try:
            await message.answer("⚠️ Произошла ошибка. Попробуйте позже.")
        except Exception:
            pass


@dp.callback_query(F.data == "show_tariffs")
async def show_tariffs_callback(callback: types.CallbackQuery):
    await callback.message.edit_text(get_tariffs_text(), reply_markup=get_tariffs_keyboard())


@dp.callback_query(F.data.startswith("select_"))
async def select_tariff(callback: types.CallbackQuery):
    tier = callback.data.split("_")[1]
    tier_name = "Premium" if tier == "premium" else "VIP"
    await callback.message.edit_text(
        f"Вы выбрали тариф <b>{tier_name}</b>.\nВыберите удобный способ оплаты:",
        reply_markup=get_payment_method_keyboard(tier),
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("pay_card_"))
async def process_payment_card(callback: types.CallbackQuery):
    tier = callback.data.split("_")[2]
    if tier == "premium":
        title, price, payload = "Premium на 5 дней", 200, "premium_5days"
    else:
        title, price, payload = "VIP на 30 дней", 990, "vip_30days"
    try:
        await bot.send_invoice(
            chat_id=callback.from_user.id,
            title=title,
            description="Доступ к вакансиям",
            payload=payload,
            provider_token=PROVIDER_TOKEN,
            currency="RUB",
            prices=[LabeledPrice(label=title, amount=price * 100)],
            start_parameter="create_invoice",
        )
    except Exception as e:
        await callback.message.answer(f"❌ Ошибка карты: {e}")
    await callback.answer()


@dp.callback_query(F.data.startswith("pay_sbp_"))
async def process_payment_sbp(callback: types.CallbackQuery):
    tier = callback.data.split("_")[2]
    if tier == "premium":
        amount_value, description, payload = "200.00", "Premium на 5 дней", "premium_5days"
    else:
        amount_value, description, payload = "990.00", "VIP на 30 дней", "vip_30days"
    try:
        payment = Payment.create(
            {
                "amount": {"value": amount_value, "currency": "RUB"},
                "confirmation": {"type": "redirect", "return_url": "https://t.me/v_rabotebot"},
                "capture": True,
                "description": description,
                "metadata": {"user_id": callback.from_user.id, "payload": payload},
                "payment_method": "sbp",
            }
        )
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="📱 Перейти к оплате СБП", url=payment.confirmation.confirmation_url)]
            ]
        )
        await callback.message.answer("Для завершения оплаты через СБП перейдите по ссылке:", reply_markup=keyboard)
    except Exception as e:
        await callback.message.answer(f"❌ Ошибка СБП: {e}")
    await callback.answer()


@dp.pre_checkout_query()
async def process_pre_checkout_query(pre_checkout_query: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)


@dp.message(F.successful_payment)
async def process_successful_payment(message: types.Message):
    await grant_tariff(str(message.from_user.id), message.successful_payment.invoice_payload)


async def yookassa_webhook(request):
    try:
        event_json = await request.json()
        if event_json.get("event") == "payment.succeeded":
            payment_object = event_json.get("object", {})
            metadata = payment_object.get("metadata", {})
            user_id = metadata.get("user_id")
            payload = metadata.get("payload")
            if user_id and payload:
                await grant_tariff(str(user_id), payload)
        return web.Response(status=200)
    except Exception:
        return web.Response(status=500)


async def grant_tariff(user_id: str, payload: str):
    today = datetime.now().date()
    limits = load_json(LIMITS_FILE)
    user_data = limits.get(user_id, {})
    user_data["count"] = 0
    user_data["date"] = today.strftime("%Y-%m-%d")

    if payload in ["premium_5days", "premium_3days"]:
        days = 5 if payload == "premium_5days" else 3
        expires, tier_name, user_data["tier"] = today + timedelta(days=days), "Premium", "premium"
    elif payload == "vip_30days":
        expires, tier_name, user_data["tier"] = today + timedelta(days=30), "VIP", "vip"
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
            f"Лимит вакансий обновлен!",
        )
    except Exception:
        pass


async def main():
    app = web.Application()
    app.router.add_post("/yookassa/webhook", yookassa_webhook)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", 8080)
    await site.start()
    print("Веб-сервер для вебхуков запущен на порту 8080")
    print("Бот с тарифами и тёмными карточками запущен!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())