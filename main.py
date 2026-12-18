import asyncio
import hashlib
import logging
import os
import sys

from aiogram import Bot, Dispatcher
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.types import ChatJoinRequest
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiohttp import web

# ---------------------------------------------------------------- config ----
TOKEN = os.getenv("BOT_TOKEN", "").strip()
PORT = int(os.getenv("PORT", "10000"))  # Render injects PORT
WEBHOOK_PATH = "/webhook"
MAX_ATTEMPTS = 4


def _base_url() -> str:
    # WEBHOOK_HOST (manual) wins; otherwise Render's automatic public URL.
    raw = (os.getenv("WEBHOOK_HOST") or os.getenv("RENDER_EXTERNAL_URL") or "").strip()
    raw = raw.rstrip("/")
    if raw and not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    return raw


BASE_URL = _base_url()
WEBHOOK_URL = f"{BASE_URL}{WEBHOOK_PATH}"
# Telegram sends this value in X-Telegram-Bot-Api-Secret-Token; requests
# without it are rejected. Derived from the token (one-way) unless overridden.
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET") or hashlib.sha256(
    f"webhook:{TOKEN}".encode()
).hexdigest()

# ---------------------------------------------------------------- logging ---
class RedactingFormatter(logging.Formatter):
    """Never let the bot token reach the logs (messages or tracebacks)."""

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        return text.replace(TOKEN, "***") if TOKEN else text


logging.basicConfig(level=logging.INFO)
for _h in logging.getLogger().handlers:
    _h.setFormatter(
        RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
log = logging.getLogger("autoapprove")

# --------------------------------------------------------------- handlers ---
dp = Dispatcher()


@dp.chat_join_request()
async def approve_request(event: ChatJoinRequest, bot: Bot) -> None:
    chat_id, user_id = event.chat.id, event.from_user.id
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            await bot.approve_chat_join_request(chat_id=chat_id, user_id=user_id)
            log.info("Approved user %s in chat %s", user_id, chat_id)
            return
        except TelegramRetryAfter as e:
            log.warning("Flood limit, sleeping %ss (attempt %s)", e.retry_after, attempt)
            await asyncio.sleep(e.retry_after + 1)
        except TelegramNetworkError as e:
            log.warning("Network error (attempt %s): %s", attempt, e)
            await asyncio.sleep(2 * attempt)
        except TelegramForbiddenError as e:
            log.error("Bot lacks rights in chat %s (needs admin + 'Invite users'): %s", chat_id, e)
            return
        except TelegramBadRequest as e:
            # USER_ALREADY_PARTICIPANT, HIDE_REQUESTER_MISSING, request expired...
            log.warning("Cannot approve user %s in chat %s: %s", user_id, chat_id, e)
            return
        except TelegramAPIError:
            log.exception("Telegram API error approving user %s in chat %s", user_id, chat_id)
            return
    log.error("Gave up approving user %s in chat %s after %s attempts", user_id, chat_id, MAX_ATTEMPTS)


@dp.startup()
async def on_startup(bot: Bot) -> None:
    await bot.set_webhook(
        url=WEBHOOK_URL,
        secret_token=WEBHOOK_SECRET,
        allowed_updates=dp.resolve_used_update_types(),  # ["chat_join_request"]
    )
    me = await bot.get_me()
    log.info("Webhook set to %s for @%s", WEBHOOK_URL, me.username)


# -------------------------------------------------------------------- app ---
async def health(_: web.Request) -> web.Response:
    return web.Response(text="ok")


def build_app() -> web.Application:
    bot = Bot(token=TOKEN)
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/healthz", health)
    SimpleRequestHandler(
        dispatcher=dp, bot=bot, secret_token=WEBHOOK_SECRET
    ).register(app, path=WEBHOOK_PATH)
    setup_application(app, dp, bot=bot)
    return app


def main() -> None:
    if not TOKEN:
        sys.exit("BOT_TOKEN is not set (Render -> Environment).")
    if not BASE_URL:
        sys.exit("No public URL: set WEBHOOK_HOST or run on Render (RENDER_EXTERNAL_URL).")
    web.run_app(build_app(), host="0.0.0.0", port=PORT, print=None)


if __name__ == "__main__":
    main()
