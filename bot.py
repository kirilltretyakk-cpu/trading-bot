import telebot
import threading
import time
import os
import pandas as pd
import yfinance as yf
from telebot import types
from flask import Flask

TOKEN = "8990538340:AAGoQRmDRJZI1dp-MVOyLCfzf-LPuP8VkY0"

bot = telebot.TeleBot(TOKEN)

PAIRS = {
    "EUR/USD": "EURUSD=X", "USD/JPY": "USDJPY=X", "GBP/USD": "GBPUSD=X",
    "AUD/USD": "AUDUSD=X", "USD/CAD": "USDCAD=X", "USD/CHF": "USDCHF=X",
    "EUR/JPY": "EURJPY=X", "GBP/JPY": "GBPJPY=X", "AUD/JPY": "AUDJPY=X",
    "GBP/AUD": "GBPAUD=X", "XAU/USD": "GC=F",
}

TIMES = {"1 мин": "1m", "5 мин": "5m", "15 мин": "15m", "30 мин": "30m"}

user_choice = {}
search_active = {}


def fmt_price(symbol, value):
    if "JPY" in symbol:
        return f"{value:.3f}"
    if symbol == "GC=F":
        return f"{value:.2f}"
    return f"{value:.5f}"


def get_klines(symbol, interval):
    try:
        df = yf.Ticker(symbol).history(period="1d", interval=interval)
        if df is None or len(df) < 30:
            return None
        return df
    except Exception as e:
        print("Ошибка данных:", e)
        return None


def analyze(df):
    close = df["Close"].values
    op = df["Open"].values
    high = df["High"].values
    low = df["Low"].values
    s = pd.Series(close)
    delta = s.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rsi = (100 - 100 / (1 + gain / (loss + 1e-9))).iloc[-1]
    ma20 = s.rolling(20).mean().iloc[-1]
    support = low[-20:].min()
    resistance = high[-20:].max()
    price = close[-1]
    score = 0
    reasons = []
    if rsi < 35:
        score += 2; reasons.append(f"RSI {rsi:.0f} - перепродан")
    elif rsi < 45:
        score += 1; reasons.append(f"RSI {rsi:.0f} - ниже нормы")
    elif rsi > 65:
        score -= 2; reasons.append(f"RSI {rsi:.0f} - перекуплен")
    elif rsi > 55:
        score -= 1; reasons.append(f"RSI {rsi:.0f} - выше нормы")
    if price <= support * 1.003:
        score += 1; reasons.append("цена у поддержки")
    if price >= resistance * 0.997:
        score -= 1; reasons.append("цена у сопротивления")
    if price < ma20 * 0.998:
        score += 1; reasons.append("цена ниже MA20 - ждём отскок вверх")
    elif price > ma20 * 1.002:
        score -= 1; reasons.append("цена выше MA20 - ждём откат вниз")
    if close[-1] > op[-1] and close[-2] < op[-2] and rsi < 50:
        score += 1; reasons.append("зелёная свеча после красной - разворот вверх")
    if close[-1] < op[-1] and close[-2] > op[-2] and rsi > 50:
        score -= 1; reasons.append("красная свеча после зелёной - разворот вниз")
    if score >= 3:
        signal = "BUY"
    elif score <= -3:
        signal = "SELL"
    else:
        signal = "WAIT"
    return {"signal": signal, "score": score, "reasons": reasons, "rsi": rsi, "price": price, "support": support, "resistance": resistance}


def make_text(pair_name, time_name, r, symbol):
    if r["signal"] == "BUY":
        head = "🟢 СИГНАЛ: ВВЕРХ (BUY)"
    else:
        head = "🔴 СИГНАЛ: ВНИЗ (SELL)"
    conf = min(abs(r["score"]), 5)
    stars = "★" * conf + "☆" * (5 - conf)
    reasons = "\n".join("   • " + x for x in r["reasons"][:4])
    lines = []
    lines.append("🤖 NEXORA SIGNALS")
    lines.append("━━━━━━━━━━━━━━━━━━")
    lines.append("📊 " + pair_name + " · " + time_name)
    lines.append("💵 Цена: " + fmt_price(symbol, r["price"]))
    lines.append("")
    lines.append(head)
    lines.append("🎯 Уверенность: " + stars)
    lines.append("")
    lines.append("📋 Почему:")
    lines.append(reasons)
    lines.append("")
    lines.append("📏 Уровни:")
    lines.append("   📉 Поддержка: " + fmt_price(symbol, r["support"]))
    lines.append("   📈 Сопротивление: " + fmt_price(symbol, r["resistance"]))
    lines.append("   📊 RSI: " + f"{r['rsi']:.1f}")
    lines.append("")
    lines.append("⚠️ Не финансовый совет. Торгуй с осторожностью.")
    return "\n".join(lines)


def signal_keyboard():
    m = types.InlineKeyboardMarkup()
    m.add(types.InlineKeyboardButton("🔍 Искать ещё сигнал", callback_data="search_again"))
    m.add(types.InlineKeyboardButton("📊 Другая пара", callback_data="new_signal"))
    return m


def search_loop(chat_id, user_id, symbol, interval, pair_name, time_name):
    while search_active.get(user_id):
        df = get_klines(symbol, interval)
        if df is not None:
            r = analyze(df)
            if r["signal"] != "WAIT":
                bot.send_message(chat_id, make_text(pair_name, time_name, r, symbol), reply_markup=signal_keyboard())
                search_active[user_id] = False
                return
        time.sleep(30)
    bot.send_message(chat_id, "⏹ Поиск остановлен.")


@bot.message_handler(commands=["start"])
def cmd_start(message):
    search_active[message.from_user.id] = False
    user_choice[message.from_user.id] = {}
    m = types.InlineKeyboardMarkup()
    names = list(PAIRS.items())
    for i in range(0, len(names), 2):
        row = [types.InlineKeyboardButton(text=n, callback_data=f"pair_{k}") for n, k in names[i:i+2]]
        m.add(*row)
    bot.send_message(message.chat.id, "👋 Привет! Я NEXORA SIGNALS.\n\nВыбери инструмент:", reply_markup=m)


@bot.callback_query_handler(func=lambda c: c.data.startswith("pair_"))
def select_pair(call):
    search_active[call.from_user.id] = False
    key = call.data.split("_", 1)[1]
    user_choice[call.from_user.id] = {"pair": key}
    name = [k for k, v in PAIRS.items() if v == key][0]
    m = types.InlineKeyboardMarkup()
    for t, v in TIMES.items():
        m.add(types.InlineKeyboardButton(text=t, callback_data=f"time_{v}"))
    bot.edit_message_text(f"✅ {name}\n\n⏱ Выбери время сделки:", call.message.chat.id, call.message.message_id, reply_markup=m)


@bot.callback_query_handler(func=lambda c: c.data.startswith("time_"))
def select_time(call):
    interval = call.data.split("_", 1)[1]
    data = user_choice.get(call.from_user.id, {})
    symbol = data.get("pair")
    if not symbol:
        bot.answer_callback_query(call.id, "Сначала выбери пару через /start")
        return
    pair_name = [k for k, v in PAIRS.items() if v == symbol][0]
    time_name = [k for k, v in TIMES.items() if v == interval][0]
    bot.edit_message_text("⏳ Анализирую рынок...", call.message.chat.id, call.message.message_id)
    df = get_klines(symbol, interval)
    if df is None:
        bot.edit_message_text("❌ Нет данных. Попробуй другую пару.", call.message.chat.id, call.message.message_id)
        return
    r = analyze(df)
    if r["signal"] != "WAIT":
        bot.edit_message_text(make_text(pair_name, time_name, r, symbol), call.message.chat.id, call.message.message_id, reply_markup=signal_keyboard())
    else:
        m = types.InlineKeyboardMarkup()
        m.add(types.InlineKeyboardButton("⏹ Остановить поиск", callback_data="stop_search"))
        bot.edit_message_text(f"🔍 {pair_name} · {time_name}\n\nСейчас чёткого сигнала нет — рынок в боковике.\nЯ буду следить за графиком каждые 30 секунд и напишу сам, как только появится момент 📡", call.message.chat.id, call.message.message_id, reply_markup=m)
        search_active[call.from_user.id] = True
        threading.Thread(target=search_loop, args=(call.message.chat.id, call.from_user.id, symbol, interval, pair_name, time_name), daemon=True).start()


@bot.callback_query_handler(func=lambda c: c.data == "search_again")
def search_again(call):
    data = user_choice.get(call.from_user.id, {})
    symbol = data.get("pair")
    if symbol and not search_active.get(call.from_user.id):
        pair_name = [k for k, v in PAIRS.items() if v == symbol][0]
        m = types.InlineKeyboardMarkup()
        for t, v in TIMES.items():
            m.add(types.InlineKeyboardButton(text=t, callback_data=f"time_{v}"))
        bot.edit_message_text(f"🔍 {pair_name}\nВыбери время для поиска:", call.message.chat.id, call.message.message_id, reply_markup=m)


@bot.callback_query_handler(func=lambda c: c.data == "stop_search")
def stop_search(call):
    search_active[call.from_user.id] = False
    bot.edit_message_text("⏹ Поиск остановлен. Нажми /start для нового.", call.message.chat.id, call.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data == "new_signal")
def new_signal(call):
    search_active[call.from_user.id] = False
    m = types.InlineKeyboardMarkup()
    names = list(PAIRS.items())
    for i in range(0, len(names), 2):
        row = [types.InlineKeyboardButton(text=n, callback_data=f"pair_{k}") for n, k in names[i:i+2]]
        m.add(*row)
    bot.edit_message_text("Выбери инструмент:", call.message.chat.id, call.message.message_id, reply_markup=m)


app = Flask(__name__)

@app.route('/')
def health():
    return 'OK'

def run_server():
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 8080)))


if __name__ == "__main__":
    threading.Thread(target=run_server, daemon=True).start()
    print("Бот запущен...")
    bot.polling(none_stop=True)
