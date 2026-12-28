import os, logging, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import psycopg2
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, ConversationHandler, ContextTypes, filters

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("ssroot")
TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN = int(os.getenv("ADMIN_CHAT_ID", "0"))
CHANNEL = os.getenv("NEWS_CHANNEL_ID", "")
GROUP = os.getenv("TESTERS_GROUP_ID", "")
DB_URL = os.getenv("DATABASE_URL", "")
PORT = int(os.getenv("PORT", "10000"))
MODEL, ANDROID, EDITION, REJECT, DIRECT = range(5)

def db():
    if not DB_URL: raise RuntimeError("DATABASE_URL is missing")
    return psycopg2.connect(DB_URL)

def init_db():
    with db() as c, c.cursor() as x:
        x.execute("""CREATE TABLE IF NOT EXISTS applications(
        id BIGSERIAL PRIMARY KEY,user_id BIGINT NOT NULL,username TEXT,full_name TEXT,
        model TEXT NOT NULL,android TEXT NOT NULL,edition TEXT NOT NULL,
        status TEXT DEFAULT 'pending',reason TEXT,created_at TIMESTAMPTZ DEFAULT NOW())""")
        x.execute("""CREATE TABLE IF NOT EXISTS testers(
        user_id BIGINT PRIMARY KEY,username TEXT,full_name TEXT,added_at TIMESTAMPTZ DEFAULT NOW())""")
        x.execute("""CREATE TABLE IF NOT EXISTS bot_news(
        id BIGSERIAL PRIMARY KEY,body TEXT NOT NULL,created_at TIMESTAMPTZ DEFAULT NOW())""")

def admin(uid): return bool(ADMIN and uid == ADMIN)
def menu():
    return InlineKeyboardMarkup([[InlineKeyboardButton("📨 Подать заявку",callback_data="apply")],
    [InlineKeyboardButton("📰 Новости",callback_data="news"),InlineKeyboardButton("ℹ️ О SSRoot",callback_data="about")]])
def panel():
    return InlineKeyboardMarkup([[InlineKeyboardButton("📥 Заявки",callback_data="apps"),InlineKeyboardButton("📊 Статистика",callback_data="stats")],
    [InlineKeyboardButton("📰 Новость в канал",callback_data="news_post")],
    [InlineKeyboardButton("👥 Тестировщики",callback_data="testers")],
    [InlineKeyboardButton("✉️ Сообщение",callback_data="direct"),InlineKeyboardButton("📣 Рассылка",callback_data="broadcast")]])

async def start(u: Update, c: ContextTypes.DEFAULT_TYPE):
    await u.message.reply_text("Привет! Это бот проекта SSRoot. Здесь можно подать заявку на тестирование и следить за новостями.",reply_markup=menu())
    if admin(u.effective_user.id): await u.message.reply_text("Админ-панель:",reply_markup=panel())

async def help_cmd(u,c):
    await u.message.reply_text("/start — меню\n/apply — заявка\n/news — новости\n/admin — панель\n/cancel — отмена")

async def admin_cmd(u,c):
    if not admin(u.effective_user.id): return await u.message.reply_text("Нет доступа.")
    await u.message.reply_text("Админ-панель:",reply_markup=panel())

async def apply_start(u,c):
    q=u.callback_query
    if q: await q.answer(); await q.message.reply_text("Напиши модель телефона:")
    else: await u.message.reply_text("Напиши модель телефона:")
    return MODEL
async def model(u,c):
    c.user_data["model"]=u.message.text[:200]
    await u.message.reply_text("Какая версия Android установлена?")
    return ANDROID
async def android(u,c):
    c.user_data["android"]=u.message.text[:100]
    await u.message.reply_text("Какую комплектацию хочешь тестировать? Минимальная, базовая, максимальная или разработчик.")
    return EDITION
async def edition(u,c):
    user=u.effective_user; edition=u.message.text[:100]
    with db() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO applications(user_id,username,full_name,model,android,edition) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id",
        (user.id,user.username,user.full_name,c.user_data["model"],c.user_data["android"],edition))
        aid=cur.fetchone()[0]
    await u.message.reply_text(f"✅ Заявка №{aid} отправлена. Ответ придёт сюда.",reply_markup=menu())
    kb=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Одобрить",callback_data=f"ok:{aid}"),InlineKeyboardButton("❌ Отклонить",callback_data=f"no:{aid}")],
    [InlineKeyboardButton("✉️ Написать",callback_data=f"to:{user.id}")]])
    await c.bot.send_message(ADMIN,f"📨 Заявка №{aid}\nИмя: {user.full_name}\n@{user.username or 'нет username'}\nID: {user.id}\nТелефон: {c.user_data['model']}\nAndroid: {c.user_data['android']}\nКомплектация: {edition}",reply_markup=kb)
    c.user_data.clear()
    return ConversationHandler.END

async def cancel(u,c):
    c.user_data.clear(); await u.message.reply_text("Отменено.",reply_markup=menu()); return ConversationHandler.END

async def news(u,c):
    if CHANNEL: await u.effective_message.reply_text(f"Новости SSRoot публикуются в канале {CHANNEL}.")
    else: await u.effective_message.reply_text("Канал пока не настроен.")

async def approve(aid, msg, c):
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT user_id,username,full_name,status FROM applications WHERE id=%s",(aid,))
        r=cur.fetchone()
        if not r: return await msg.reply_text("Заявка не найдена.")
        if r[3] != "pending": return await msg.reply_text("Заявка уже обработана.")
        cur.execute("UPDATE applications SET status='approved' WHERE id=%s",(aid,))
        cur.execute("INSERT INTO testers(user_id,username,full_name) VALUES(%s,%s,%s) ON CONFLICT(user_id) DO NOTHING",(r[0],r[1],r[2]))
    invite=""
    if GROUP:
        try:
            link=await c.bot.create_chat_invite_link(GROUP,member_limit=1,name=f"SSRoot application {aid}")
            invite="\n\nПерсональная ссылка в группу тестировщиков:\n"+link.invite_link
        except Exception:
            log.exception("Invite link error")
            invite="\n\nОдобрено, но ссылку создать не удалось. Напиши администратору."
    try: await c.bot.send_message(r[0],f"🎉 Заявка №{aid} одобрена!{invite}")
    except Exception: log.exception("User notification failed")
    await msg.reply_text(f"Заявка №{aid} одобрена.")

async def callback(u,c):
    q=u.callback_query; await q.answer(); data=q.data
    if data=="apply": return await apply_start(u,c)
    if data=="news": return await news(u,c)
    if data=="about":
        return await q.message.reply_text("SSRoot (Super System Root) — мобильная ОС на базе Ubuntu Touch, с переработанным Lomiri, совместимостью Android через Waydroid и инструментами разработчика.")
    if not admin(q.from_user.id): return await q.message.reply_text("Нет доступа.")
    if data=="apps":
        with db() as conn, conn.cursor() as cur:
            cur.execute("SELECT id,full_name,model FROM applications WHERE status='pending' ORDER BY id LIMIT 15"); rows=cur.fetchall()
        if not rows: return await q.message.reply_text("Новых заявок нет.")
        for aid,name,modelname in rows:
            await q.message.reply_text(f"Заявка №{aid}\n{name}\nТелефон: {modelname}",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Одобрить",callback_data=f"ok:{aid}"),InlineKeyboardButton("❌ Отклонить",callback_data=f"no:{aid}")]]))
    elif data=="stats":
        with db() as conn, conn.cursor() as cur:
            cur.execute("SELECT COUNT(*),COUNT(*) FILTER(WHERE status='pending'),COUNT(*) FILTER(WHERE status='approved'),COUNT(*) FILTER(WHERE status='rejected') FROM applications"); a=cur.fetchone()
            cur.execute("SELECT COUNT(*) FROM testers"); t=cur.fetchone()[0]
        await q.message.reply_text(f"Заявок: {a[0]}\nОжидают: {a[1]}\nОдобрено: {a[2]}\nОтклонено: {a[3]}\nТестировщиков: {t}")
    elif data=="testers":
        with db() as conn, conn.cursor() as cur:
            cur.execute("SELECT full_name,username,user_id FROM testers ORDER BY added_at DESC LIMIT 40"); rows=cur.fetchall()
        await q.message.reply_text("Тестировщики:\n"+("\n".join(f"{r[0]} (@{r[1] or 'нет'}, {r[2]})" for r in rows) or "Пока пусто."))
    elif data.startswith("ok:"): await approve(int(data.split(":")[1]),q.message,c)
    elif data.startswith("no:"):
        c.user_data["reject_id"]=int(data.split(":")[1]); await q.message.reply_text("Напиши причину отклонения:")
        return REJECT
    elif data.startswith("to:"):
        c.user_data["target"]=int(data.split(":")[1]); await q.message.reply_text("Напиши сообщение пользователю:")
        return DIRECT
    elif data=="news_post":
        c.user_data["mode"]="news"; await q.message.reply_text("Отправь текст новости для публикации:")
    elif data=="broadcast":
        c.user_data["mode"]="broadcast"; await q.message.reply_text("Отправь текст рассылки всем пользователям с заявками:")
    elif data=="direct":
        c.user_data["mode"]="direct"; await q.message.reply_text("Отправь сообщение в формате: USER_ID текст")
async def reject_reason(u,c):
    aid=c.user_data.pop("reject_id")
    reason=u.message.text[:1000]
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT user_id,status FROM applications WHERE id=%s",(aid,)); r=cur.fetchone()
        if not r or r[1]!="pending": await u.message.reply_text("Заявка уже обработана или не найдена."); return ConversationHandler.END
        cur.execute("UPDATE applications SET status='rejected',reason=%s WHERE id=%s",(reason,aid))
    try: await c.bot.send_message(r[0],f"Заявка №{aid} отклонена.\nПричина: {reason}")
    except Exception: log.exception("Reject notice failed")
    await u.message.reply_text("Заявка отклонена."); return ConversationHandler.END
async def direct_message(u,c):
    target=c.user_data.pop("target")
    try: await c.bot.send_message(target,u.message.text); await u.message.reply_text("Сообщение отправлено.")
    except Exception as e: await u.message.reply_text(f"Не удалось отправить: {e}")
    return ConversationHandler.END
async def admin_text(u,c):
    if not admin(u.effective_user.id): return
    mode=c.user_data.pop("mode",None); text=u.message.text
    if mode=="news":
        if not CHANNEL: return await u.message.reply_text("NEWS_CHANNEL_ID не задан.")
        try:
            await c.bot.send_message(CHANNEL,text)
            with db() as conn, conn.cursor() as cur: cur.execute("INSERT INTO bot_news(body) VALUES(%s)",(text,))
            await u.message.reply_text("✅ Новость опубликована.")
        except Exception as e: await u.message.reply_text(f"Ошибка публикации: {e}")
    elif mode=="broadcast":
        with db() as conn, conn.cursor() as cur:
            cur.execute("SELECT DISTINCT user_id FROM applications"); ids=[x[0] for x in cur.fetchall()]
        sent=failed=0
        for uid in ids:
            try: await c.bot.send_message(uid,text); sent+=1
            except Exception: failed+=1
        await u.message.reply_text(f"Рассылка завершена. Отправлено: {sent}, ошибок: {failed}.")
    elif mode=="direct":
        try:
            target,body=text.split(maxsplit=1); await c.bot.send_message(int(target),body); await u.message.reply_text("Отправлено.")
        except Exception: await u.message.reply_text("Формат: USER_ID текст")

class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"SSRoot Bot is running")
    def log_message(self,*a): pass
def run_health(): threading.Thread(target=lambda:HTTPServer(("0.0.0.0",PORT),Health).serve_forever(),daemon=True).start()

def main():
    if not TOKEN or not ADMIN: raise RuntimeError("Set BOT_TOKEN and ADMIN_CHAT_ID")
    init_db(); run_health()
    app=Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start",start)); app.add_handler(CommandHandler("help",help_cmd))
    app.add_handler(CommandHandler("admin",admin_cmd)); app.add_handler(CommandHandler("news",news))
    app.add_handler(ConversationHandler(entry_points=[CommandHandler("apply",apply_start),CallbackQueryHandler(apply_start,pattern="^apply$")],
        states={MODEL:[MessageHandler(filters.TEXT&~filters.COMMAND,model)],ANDROID:[MessageHandler(filters.TEXT&~filters.COMMAND,android)],EDITION:[MessageHandler(filters.TEXT&~filters.COMMAND,edition)]},
        fallbacks=[CommandHandler("cancel",cancel)],allow_reentry=True))
    app.add_handler(ConversationHandler(entry_points=[CallbackQueryHandler(callback,pattern="^(no:|to:)")],
        states={REJECT:[MessageHandler(filters.TEXT&~filters.COMMAND,reject_reason)],DIRECT:[MessageHandler(filters.TEXT&~filters.COMMAND,direct_message)]},
        fallbacks=[CommandHandler("cancel",cancel)],allow_reentry=True))
    app.add_handler(CallbackQueryHandler(callback))
    app.add_handler(MessageHandler(filters.TEXT&~filters.COMMAND,admin_text))
    app.run_polling(allowed_updates=Update.ALL_TYPES)
if __name__=="__main__": main()

