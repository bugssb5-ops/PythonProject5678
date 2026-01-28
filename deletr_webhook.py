import asyncio
from aiogram import Bot

API_TOKEN = '8401095307:AAFoFVHKlHfv5oHhWLMp1vFrmJ_ospddfPA'

async def delete_webhook():
    bot = Bot(token=API_TOKEN)
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        print("✅ Вебхук успешно удален")
    except Exception as e:
        print(f"❌ Ошибка: {e}")
    finally:
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(delete_webhook())