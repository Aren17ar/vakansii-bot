import asyncio
from aiogram import Bot

BOT_TOKEN = "9235980172:AAHqWF4v9cAKyCXTrWTsExTyIFgSA-Y2GjQ"
CHANNEL_ID = "-1003893782273"

async def main():
    bot = Bot(token=BOT_TOKEN)
    try:
        # 1. Проверяем, чей это токен
        me = await bot.get_me()
        print(f"✅ Токен рабочий. Бот: {me.first_name} (@{me.username})")
        
        # 2. Пробуем отправить сообщение
        print("Пробую отправить сообщение...")
        await bot.send_message(CHANNEL_ID, "Привет! Это тест связи с каналом.")
        print("🎉 УСПЕХ! Сообщение отправлено в канал.")
        
    except Exception as e:
        print(f"❌ ОШИБКА: {e}")

if __name__ == "__main__":
    asyncio.run(main())