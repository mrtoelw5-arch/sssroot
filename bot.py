
import os
import sqlite3
import asyncio
import logging
import threading

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# ==========================================
# SSROOT TELEGRAM BOT
# ==========================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_ID = int(os.getenv("ADMIN_CHAT_ID", "0"))

DB_PATH = os.getenv("DB_PATH", "ssroot.db")

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)

logger = logging.getLogger("SSRoot")

db_lock = threading.Lock()


# ==========================================
# DATABASE
# ==========================================

def init_database():
    with db_lock:
        with sqlite3.connect(DB_PATH) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS applications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    username TEXT,
                    phone TEXT NOT NULL,
                    android TEXT NOT NULL,
                    profile TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            db.execute("""
                CREATE TABLE IF NOT EXISTS news (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    text TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            db.commit()


def save_application(user, phone, android, profile):
    with db_lock:
        with sqlite3.connect(DB_PATH) as db:
            cursor = db.execute(
                """
                INSERT INTO applications
                (user_id, username, phone, android, profile)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    user.id,
                    user.username or user.first_name,
                    phone,
                    android,
                    profile,
                ),
            )
            return cursor.lastrowid


def get_applications():
    with db_lock:
        with sqlite3.connect(DB_PATH) as db:
            return db.execute("""
                SELECT id, username, phone, android, profile
                FROM applications
                ORDER BY id DESC
                LIMIT 20
            """).fetchall()


def save_news(text):
    with db_lock:
        with sqlite3.connect(DB_PATH) as db:
            db.execute(
                "INSERT INTO news (text) VALUES (?)",
                (text,),
            )
            db.commit()


def get_latest_news():
    with db_lock:
        with sqlite3.connect(DB_PATH) as db:
            return db.execute("""
                SELECT text FROM news
                ORDER BY id DESC
                LIMIT 1
            """).fetchone()


# ==========================================
# RENDER HEALTH SERVER
# ==========================================

class HealthHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        if self.path not in ("/", "/health"):
            self.send_error(404)
            return

        body = b"SSRoot Telegram Bot is running"

        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


def start_health_server():
    port = int(os.environ.get("PORT", "10000"))

    server = ThreadingHTTPServer(
        ("0.0.0.0", port),
        HealthHandler,
    )

    logger.info("Health server listening on port %s", port)
    server.serve_forever()


# ==========================================
# HELPERS
# ==========================================

def is_admin(user_id):
    return ADMIN_ID != 0 and user_id == ADMIN_ID


# ==========================================
# /START
# ==========================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    context.user_data.clear()

    await update.message.reply_text(
        "🖥 Добро пожаловать в SSRoot!\n\n"
        "SSRoot — проект собственной мобильной "
        "операционной системы.\n\n"
        "Доступные команды:\n\n"
        "/apply — заявка на тестирование\n"
        "/news — новости проекта\n"
        "/help — помощь\n\n"
        "Спасибо за интерес к SSRoot!"
    )


# ==========================================
# /HELP
# ==========================================

async def help_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):

    text = (
        "📖 SSRoot — справка\n\n"
        "Пользовательские команды:\n"
        "/start — главное меню\n"
        "/apply — подать заявку\n"
        "/news — последние новости\n"
        "/help — эта справка\n"
        "/cancel — отменить действие\n"
    )

    if is_admin(update.effective_user.id):
        text += (
            "\nАдминистрирование:\n"
            "/addnews Текст — добавить новость\n"
            "/list — последние заявки\n"
        )

    await update.message.reply_text(text)


# ==========================================
# /CANCEL
# ==========================================

async def cancel(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):

    context.user_data.pop("awaiting_apply", None)

    await update.message.reply_text(
        "Действие отменено."
    )


# ==========================================
# /APPLY
# ==========================================

async def apply(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):

    context.user_data["awaiting_apply"] = True

    await update.message.reply_text(
        "📱 Заявка на тестирование SSRoot\n\n"
        "Отправь одним сообщением три значения "
        "через запятую:\n\n"
        "1. Модель телефона\n"
        "2. Версия Android\n"
        "3. Комплектация SSRoot\n\n"
        "Пример:\n"
        "Pixel 7, Android 15, разработчик\n\n"
        "Доступные комплектации:\n"
        "Минимальная, базовая, максимальная, разработчик\n\n"
        "/cancel — отменить заявку"
    )


# ==========================================
# APPLICATION MESSAGE HANDLER
# ==========================================

async def handle_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):

    if not update.message or not update.message.text:
        return

    if not context.user_data.get("awaiting_apply"):
        await update.message.reply_text(
            "Используй /help, чтобы посмотреть команды SSRoot."
        )
        return

    parts = [
        item.strip()
        for item in update.message.text.split(",")
    ]

    if len(parts) != 3 or not all(parts):
        await update.message.reply_text(
            "❌ Неверный формат.\n\n"
            "Отправь три значения через запятую:\n"
            "Модель, Android, комплектация."
        )
        return

    phone, android, profile = parts

    if len(update.message.text) > 500:
        await update.message.reply_text(
            "Слишком длинная заявка. Попробуй ещё раз."
        )
        return

    user = update.effective_user

    try:
        application_id = save_application(
            user,
            phone,
            android,
            profile,
        )
    except sqlite3.Error:
        logger.exception("Could not save application")

        await update.message.reply_text(
            "Не удалось сохранить заявку. "
            "Попробуй позднее."
        )
        return

    context.user_data.pop("awaiting_apply", None)

    await update.message.reply_text(
        f"✅ Заявка №{application_id} принята!\n\n"
        "Спасибо за участие в развитии SSRoot."
    )

    if ADMIN_ID:
        try:
            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=(
                    f"📥 Новая заявка SSRoot №{application_id}\n\n"
                    f"Пользователь: {user.first_name}\n"
                    f"Username: @{user.username or 'не указан'}\n"
                    f"User ID: {user.id}\n"
                    f"Телефон: {phone}\n"
                    f"Android: {android}\n"
                    f"Комплектация: {profile}"
                ),
            )
        except Exception:
            logger.exception("Admin notification failed")


# ==========================================
# /NEWS
# ==========================================

async def news(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):

    try:
        result = get_latest_news()
    except sqlite3.Error:
        logger.exception("News database error")

        await update.message.reply_text(
            "Ошибка получения новостей."
        )
        return

    if not result:
        await update.message.reply_text(
            "📰 Пока новостей SSRoot нет.\n"
            "Следи за обновлениями!"
        )
        return

    await update.message.reply_text(
        f"📰 Последняя новость SSRoot:\n\n{result[0]}"
    )


# ==========================================
# /ADDNEWS
# ==========================================

async def addnews(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):

    if not is_admin(update.effective_user.id):
        await update.message.reply_text(
            "⛔ Команда доступна только администратору."
        )
        return

    text = " ".join(context.args).strip()

    if not text:
        await update.message.reply_text(
            "Использование:\n"
            "/addnews Текст новости"
        )
        return

    if len(text) > 4000:
        await update.message.reply_text(
            "Новость слишком длинная."
        )
        return

    try:
        save_news(text)
    except sqlite3.Error:
        logger.exception("Could not save news")

        await update.message.reply_text(
            "Не удалось сохранить новость."
        )
        return

    await update.message.reply_text(
        "✅ Новость SSRoot опубликована!"
    )


# ==========================================
# /LIST
# ==========================================

async def list_apps(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):

    if not is_admin(update.effective_user.id):
        await update.message.reply_text(
            "⛔ Команда доступна только администратору."
        )
        return

    try:
        rows = get_applications()
    except sqlite3.Error:
        logger.exception("Could not read applications")

        await update.message.reply_text(
            "Ошибка чтения базы заявок."
        )
        return

    if not rows:
        await update.message.reply_text(
            "Заявок пока нет."
        )
        return

    lines = ["📋 Последние заявки SSRoot:\n"]

    for row in rows:
        app_id, username, phone, android, profile = row

        lines.append(
            f"№{app_id}\n"
            f"Пользователь: {username}\n"
            f"Телефон: {phone}\n"
            f"Android: {android}\n"
            f"Комплектация: {profile}\n"
            "--------------------"
        )

    result = "\n".join(lines)

    # Telegram limits message length.
    for position in range(0, len(result), 3500):
        await update.message.reply_text(
            result[position:position + 3500]
        )


# ==========================================
# ERROR HANDLER
# ==========================================

async def error_handler(
    update: object,
    context: ContextTypes.DEFAULT_TYPE,
):

    logger.error(
        "Telegram update error",
        exc_info=context.error,
    )


# ==========================================
# BOT STARTUP
# ==========================================

async def run_bot():

    if not BOT_TOKEN:
        raise RuntimeError(
            "BOT_TOKEN is missing in environment variables"
        )

    init_database()

    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .build()
    )

    application.add_handler(
        CommandHandler("start", start)
    )

    application.add_handler(
        CommandHandler("help", help_command)
    )

    application.add_handler(
        CommandHandler("cancel", cancel)
    )

    application.add_handler(
        CommandHandler("apply", apply)
    )

    application.add_handler(
        CommandHandler("news", news)
    )

    application.add_handler(
        CommandHandler("addnews", addnews)
    )

    application.add_handler(
        CommandHandler("list", list_apps)
    )

    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            handle_message,
        )
    )

    application.add_error_handler(error_handler)

    logger.info("Starting SSRoot Telegram bot...")

    await application.initialize()
    await application.start()

    if application.updater is None:
        raise RuntimeError("Telegram updater is unavailable")

    try:
        await application.updater.start_polling(
            drop_pending_updates=False
        )

        logger.info("SSRoot bot is ONLINE")

        await asyncio.Event().wait()

    finally:
        if application.updater.running:
            await application.updater.stop()

        await application.stop()
        await application.shutdown()


# ==========================================
# MAIN
# ==========================================

async def main():

    health_thread = threading.Thread(
        target=start_health_server,
        daemon=True,
    )

    health_thread.start()

    await run_bot()


if __name__ == "__main__":

    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        logger.info("SSRoot bot stopped")

    except Exception:
        logger.exception("SSRoot bot crashed")
        raise
