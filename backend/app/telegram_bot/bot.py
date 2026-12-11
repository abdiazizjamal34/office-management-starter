
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from telegram import BotCommand
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from .api_client import PlatformAPI
from .handlers import (
    start,
    menu_command,
    help_command,
    health_command,
    link_command,
    me_command,
    handle_text,
    service_callback,
    staff_callback,
    ticket_callback,
    progress_command,
    ticket_command,
    payments_command,
)


BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"

load_dotenv(dotenv_path=ENV_FILE, override=True)

logger = logging.getLogger(__name__)


def build_application() -> Application:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()

    api_url = os.getenv(
        "PLATFORM_API_URL",
        "http://127.0.0.1:8000",
    ).strip()

    bot_secret = os.getenv("TELEGRAM_LINKING_SECRET", "").strip()
    mini_app_url = os.getenv("TELEGRAM_MINI_APP_URL", "").strip()

    if not token:
        raise RuntimeError(
            f"TELEGRAM_BOT_TOKEN is missing. Check: {ENV_FILE}"
        )

    if not bot_secret:
        raise RuntimeError(
            f"TELEGRAM_LINKING_SECRET is missing. Check: {ENV_FILE}"
        )

    if mini_app_url and not mini_app_url.startswith("https://"):
        raise RuntimeError("TELEGRAM_MINI_APP_URL must use HTTPS")

    application = (
        Application.builder()
        .token(token)
        .post_init(register_bot_commands)
        .build()
    )

    application.bot_data["platform_api"] = PlatformAPI(
        base_url=api_url,
        bot_secret=bot_secret,
    )
    application.bot_data["telegram_mini_app_url"] = mini_app_url

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("menu", menu_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("health", health_command))
    application.add_handler(CommandHandler("link", link_command))
    application.add_handler(CommandHandler("me", me_command))
    application.add_handler(CommandHandler("progress", progress_command))
    application.add_handler(CommandHandler("ticket", ticket_command))
    application.add_handler(CommandHandler("payments", payments_command))

    # Handle service catalogue and customer selection buttons.
    application.add_handler(
        CallbackQueryHandler(staff_callback, pattern=r"^staff:")
    )

    application.add_handler(
        CallbackQueryHandler(service_callback, pattern=r"^svc:")
    )

    application.add_handler(
        CallbackQueryHandler(ticket_callback, pattern=r"^ticket:")
    )

    # Handle ordinary text messages. Commands are excluded.
    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            handle_text,
        )
    )

    return application


async def register_bot_commands(application: Application) -> None:
    await application.bot.set_my_commands([
        BotCommand("start", "Open the main menu"),
        BotCommand("menu", "Show the main menu"),
        BotCommand("help", "Show help"),
        BotCommand("health", "Check platform API"),
        BotCommand("link", "Link your platform account"),
        BotCommand("me", "View your profile"),
        BotCommand("progress", "View request progress timeline"),
        BotCommand("ticket", "Record ticket details"),
        BotCommand("payments", "Record payment"),
    ])


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    # Avoid logging Telegram API URLs containing the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    application = build_application()

    logger.info("Starting Office Management Telegram bot (polling mode)")

    application.run_polling(
        allowed_updates=["message", "callback_query"]
    )


if __name__ == "__main__":
    main()
