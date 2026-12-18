
import os
import asyncio
from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.types import Update
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

TOKEN = os.getenv("BOT_TOKEN")
WEBHOOK_HOST = os.getenv("WEBHOOK_HOST")

bot = Bot(token=TOKEN)
dp = Dispatcher()

@dp.chat_join_request()
async def approve_request(event):
    await bot.approve_chat_join_request(
        chat_id=event.chat.id,
        user_id=event.from_user.id
    )
    print(f"Approved: {event.from_user.id}")

async def main():
    await bot.set_webhook(f"{WEBHOOK_HOST}/webhook")

    app = web.Application()
    SimpleRequestHandler(
        dispatcher=dp,
        bot=bot
    ).register(app, path="/webhook")

    setup_application(app, dp, bot=bot)

    runner = web.AppRunner(app)
    await runner.setup()

    site = web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", 10000)))
    await site.start()

    await asyncio.Event().wait()

asyncio.run(main())
