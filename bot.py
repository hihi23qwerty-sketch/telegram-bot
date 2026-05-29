import re
import sqlite3
import asyncio
from datetime import datetime, timedelta
import pytz

from telegram import Update
from telegram.ext import ApplicationBuilder, MessageHandler, filters, ContextTypes

from apscheduler.schedulers.asyncio import AsyncIOScheduler

# ================= CONFIG =================
BOT_TOKEN = "8155308558:AAGFBpTnxfD-UvbOUbZncpbtgYGfAWoR1x8"
CHAT_ID = -5222972261

CT = pytz.timezone("US/Central")
DB = "loads.db"

# ================= DB =================
def init_db():
    conn = sqlite3.connect(DB)
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS loads (
        load_id TEXT PRIMARY KEY,
        pu_time TEXT,
        del_time TEXT,
        rate REAL,
        finished INTEGER DEFAULT 0,
        finished_time TEXT
    )
    """)

    conn.commit()
    conn.close()

# ================= PARSER =================
def parse_load(text):
    try:
        load_id = re.search(r'LOAD ID\s*:\s*(\S+)', text).group(1)

        legs = re.findall(r'(\d+\w+)\s+([A-Z0-9]+).*?\n.*?\n(.*?)\n', text)

        pu = legs[0]
        de = legs[-1]

        pu_time = pu[2]
        del_time = de[2]

        rate = float(
            re.search(r'Rate:\s*\$([\d\s,\.]+)', text)
            .group(1)
            .replace(",", "")
            .strip()
        )

        return {
            "load_id": load_id,
            "pu_time": pu_time,
            "del_time": del_time,
            "rate": rate
        }
    except:
        return None

# ================= SAVE =================
def save_load(data):
    conn = sqlite3.connect(DB)
    cur = conn.cursor()

    cur.execute("""
    INSERT OR REPLACE INTO loads (load_id, pu_time, del_time, rate)
    VALUES (?, ?, ?, ?)
    """, (data["load_id"], data["pu_time"], data["del_time"], data["rate"]))

    conn.commit()
    conn.close()

# ================= FINISHED =================
def mark_finished(load_id):
    conn = sqlite3.connect(DB)
    cur = conn.cursor()

    now = datetime.now(CT).isoformat()

    cur.execute("""
    UPDATE loads
    SET finished = 1, finished_time = ?
    WHERE load_id = ?
    """, (now, load_id))

    conn.commit()
    conn.close()

# ================= WEEK =================
def get_week_start(dt):
    dt = dt.astimezone(CT)
    start = dt - timedelta(days=(dt.weekday() + 1) % 7)
    return start.date()

# ================= GROSS =================
def calculate_gross():
    conn = sqlite3.connect(DB)
    cur = conn.cursor()

    cur.execute("SELECT * FROM loads")
    rows = cur.fetchall()

    result = {}

    for row in rows:
        load_id, pu, del_t, rate, finished, finished_time = row

        try:
            if finished and finished_time:
                dt = datetime.fromisoformat(finished_time)
            else:
                dt = datetime.strptime(del_t, "%d %b, %H:%M %Z")
        except:
            continue

        week = str(get_week_start(dt))

        if week not in result:
            result[week] = 0

        result[week] += rate

    conn.close()
    return result

# ================= ACTIVE =================
def get_active_loads():
    conn = sqlite3.connect(DB)
    cur = conn.cursor()

    cur.execute("SELECT load_id FROM loads WHERE finished = 0")
    rows = cur.fetchall()

    conn.close()
    return [r[0] for r in rows]

# ================= CHECK LOADS =================
async def check_loads(bot):
    conn = sqlite3.connect(DB)
    cur = conn.cursor()

    cur.execute("SELECT load_id, pu_time, del_time, finished FROM loads")
    rows = cur.fetchall()

    for row in rows:
        load_id, pu, del_t, finished = row

        if finished:
            continue

        try:
            pu_dt = datetime.strptime(pu, "%d %b, %H:%M %Z")
            del_dt = datetime.strptime(del_t, "%d %b, %H:%M %Z")

            # если больше суток
            if (del_dt - pu_dt).total_seconds() > 86400:
                await bot.send_message(
                    chat_id=CHAT_ID,
                    text=f"⏰ Load {load_id} still in progress. Finished?"
                )
        except:
            pass

    conn.close()

# ================= TELEGRAM =================
async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text

    # FINISHED
    match = re.search(r'(\S+)\s+finished', text)
    if match:
        load_id = match.group(1)
        mark_finished(load_id)
        await update.message.reply_text(f"✅ {load_id} marked finished")
        return

    # GROSS
    if text.lower() == "gross":
        data = calculate_gross()

        if not data:
            await update.message.reply_text("No data")
            return

        msg = "💰 Gross by week:\n\n"
        for k, v in sorted(data.items()):
            msg += f"{k}: ${round(v,2)}\n"

        await update.message.reply_text(msg)
        return

    # ACTIVE
    if text.lower() == "loads":
        loads = get_active_loads()

        if not loads:
            await update.message.reply_text("No active loads")
            return

        msg = "🚛 Active loads:\n" + "\n".join(loads)
        await update.message.reply_text(msg)
        return

    # LOAD PARSE
    data = parse_load(text)
    if data:
        save_load(data)
        await update.message.reply_text(f"✅ Saved {data['load_id']}")

# ================= MAIN =================
async def main():
    init_db()

    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(MessageHandler(filters.TEXT, handle))

    scheduler = AsyncIOScheduler(timezone=CT)

    scheduler.add_job(
        lambda: asyncio.create_task(check_loads(app.bot)),
        "cron",
        hour=17,
        minute=0
    )

    scheduler.start()

    print("BOT STARTED...")
    await app.run_polling()

if __name__ == "__main__":
    asyncio.run(main())