import telebot
from telebot import apihelper, types
import sqlite3
import random
import json
import math
import time
import requests

# ===== ФИКС ДЛЯ XIROGRAM =====
apihelper.API_URL = "https://xirogram.com/botapi/bot{0}/{1}"

def safe_get_me(self):
    url = f"https://xirogram.com/botapi/bot{self.token}/getMe"
    r = requests.get(url).json()
    if r.get("ok"):
        res = r["result"]
        old = {
            "id": res.get("id", 0),
            "is_bot": True,
            "first_name": res.get("first_name", "Bot"),
            "username": res.get("username", "bot"),
            "can_join_groups": res.get("can_join_groups", False),
            "can_read_all_group_messages": res.get("can_read_all_group_messages", False),
            "supports_inline_queries": res.get("supports_inline_queries", False),
        }
        return telebot.types.User.de_json(old)
    return None

telebot.TeleBot.get_me = safe_get_me
# ======================================================

TOKEN = "1780244181:xAt2QaVzsJ0THNjrtzFmGjwyU5nlJue_SUp"
MAIN_ADMIN = "jason"

bot = telebot.TeleBot(TOKEN, parse_mode="HTML", threaded=False)

# ================= БАЗА =================
conn = sqlite3.connect("casino.db", check_same_thread=False)
cur = conn.cursor()

cur.execute("""CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY, username TEXT, balance INTEGER DEFAULT 0, used_promos TEXT DEFAULT ''
)""")
cur.execute("""CREATE TABLE IF NOT EXISTS admins (
    user_id INTEGER PRIMARY KEY, username TEXT, level INTEGER DEFAULT 1
)""")
cur.execute("""CREATE TABLE IF NOT EXISTS promos (
    code TEXT PRIMARY KEY, reward INTEGER, uses_left INTEGER DEFAULT 1
)""")
cur.execute("""CREATE TABLE IF NOT EXISTS withdrawals (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, username TEXT, amount INTEGER, status TEXT DEFAULT 'pending'
)""")
cur.execute("CREATE TABLE IF NOT EXISTS active_games (user_id INTEGER PRIMARY KEY, data TEXT)")
cur.execute("SELECT 1 FROM sqlite_master WHERE name='tx'")
first_run = not cur.fetchone()
cur.execute("""CREATE TABLE IF NOT EXISTS tx (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, kind TEXT, amount INTEGER, note TEXT, ts INTEGER
)""")
if first_run:  # старые балансы тоже нужно отыграть
    cur.execute("INSERT INTO tx (user_id,kind,amount,note,ts) SELECT user_id,'old',balance,'',? FROM users WHERE balance>0", (int(time.time()),))
conn.commit()

try:
    cur.execute("ALTER TABLE promos ADD COLUMN uses_left INTEGER DEFAULT 1")
    conn.commit()
except:
    pass

cur.execute("SELECT * FROM admins WHERE lower(username)=lower(?)", (MAIN_ADMIN,))
if not cur.fetchone():
    cur.execute("INSERT INTO admins (user_id, username, level) VALUES (0, ?, 4)", (MAIN_ADMIN,))
    conn.commit()
else:
    cur.execute("UPDATE admins SET level=4 WHERE lower(username)=lower(?)", (MAIN_ADMIN,))
    conn.commit()

# ================= ФУНКЦИИ =================
def get_user(uid):
    cur.execute("SELECT * FROM users WHERE user_id=?", (uid,))
    u = cur.fetchone()
    if not u:
        cur.execute("INSERT INTO users (user_id,balance) VALUES (?,0)", (uid,))
        conn.commit()
        cur.execute("SELECT * FROM users WHERE user_id=?", (uid,))
        u = cur.fetchone()
    return u

def update_username(uid, uname):
    if uname:
        cur.execute("UPDATE users SET username=? WHERE user_id=?", (uname, uid))
        cur.execute("UPDATE admins SET username=? WHERE user_id=?", (uname, uid))
        conn.commit()

def upd_bal(uid, amt, kind, note=""):
    cur.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (amt, uid))
    cur.execute("INSERT INTO tx (user_id,kind,amount,note,ts) VALUES (?,?,?,?,?)",
                (uid, kind, amt, note, int(time.time())))
    conn.commit()

def total(uid, *kinds):
    marks = ",".join("?" * len(kinds))
    cur.execute(f"SELECT COALESCE(SUM(ABS(amount)),0) FROM tx WHERE user_id=? AND kind IN ({marks})", (uid, *kinds))
    return cur.fetchone()[0]

WAGER_PERCENT = 15

def wager_left(uid):
    credited = total(uid, "dep", "promo", "give", "luck", "old")
    need = (credited * WAGER_PERCENT + 99) // 100
    return max(0, need - total(uid, "bet"))

def num(msg):
    t = (msg.text or "").strip()
    return int(t) if t.isascii() and t.isdigit() and len(t) <= 9 else 0

def stop_input(c):
    bot.clear_step_handler_by_chat_id(c.message.chat.id)

def is_admin(uid, uname):
    if uname and uname.lower() == MAIN_ADMIN.lower():
        return 4
    if uname:
        cur.execute("SELECT level FROM admins WHERE lower(username)=lower(?) OR user_id=?", (uname, uid))
    else:
        cur.execute("SELECT level FROM admins WHERE user_id=?", (uid,))
    r = cur.fetchone()
    return r[0] if r else 0

def is_main(uid, uname):
    if uname and uname.lower() == MAIN_ADMIN.lower():
        return True
    cur.execute("SELECT 1 FROM admins WHERE lower(username)=lower(?)", (MAIN_ADMIN,))
    return False

def lvl_name(l):
    return {1: "Moder", 2: "Admin", 3: "Coder", 4: "Owner"}.get(l, "Игрок")

# ================= КНОПКИ =================
def main_kb(uid=None, uname=None):
    m = types.InlineKeyboardMarkup(row_width=2)
    m.add(types.InlineKeyboardButton("💰 Пополнить", callback_data="dep"),
          types.InlineKeyboardButton("💸 Вывести", callback_data="wd"))
    m.add(types.InlineKeyboardButton("☘️ Игры", callback_data="games"),
          types.InlineKeyboardButton("🎟️ Промокод", callback_data="promo"))
    if uid and is_admin(uid, uname):
        m.add(types.InlineKeyboardButton("⛔ Панель администратора", callback_data="admin"))
    return m

def back_kb(cb="menu"):
    m = types.InlineKeyboardMarkup()
    m.add(types.InlineKeyboardButton("Меню", callback_data=cb))
    return m

def games_kb():
    m = types.InlineKeyboardMarkup(row_width=2)
    m.add(types.InlineKeyboardButton("🚀 Ракетка", callback_data="g_rocket"),
          types.InlineKeyboardButton("💣 Мины", callback_data="g_mines"))
    m.add(types.InlineKeyboardButton("🪙 Орёл/Решка", callback_data="coin"),
          types.InlineKeyboardButton("🃏 Выше/Ниже", callback_data="g_hilo"))
    m.add(types.InlineKeyboardButton("🎁 Кейсы", callback_data="g_cases"))
    m.add(types.InlineKeyboardButton("Меню", callback_data="menu"))
    return m

def coin_side_kb():
    m = types.InlineKeyboardMarkup(row_width=2)
    m.add(types.InlineKeyboardButton("🦅 Орёл", callback_data="side_o"),
          types.InlineKeyboardButton("🪙 Решка", callback_data="side_r"))
    m.add(types.InlineKeyboardButton("Меню", callback_data="menu"))
    return m

def dep_kb():
    m = types.InlineKeyboardMarkup(row_width=3)
    m.add(types.InlineKeyboardButton("100", callback_data="buy_100"),
          types.InlineKeyboardButton("300", callback_data="buy_300"),
          types.InlineKeyboardButton("500", callback_data="buy_500"))
    m.add(types.InlineKeyboardButton("✏️ Своя сумма", callback_data="dep_custom"))
    m.add(types.InlineKeyboardButton("Меню", callback_data="menu"))
    return m

def admin_kb():
    m = types.InlineKeyboardMarkup(row_width=2)
    m.add(types.InlineKeyboardButton("📊 Статистика", callback_data="stats"),
          types.InlineKeyboardButton("🧾 Транзакции", callback_data="txmenu"))
    m.add(types.InlineKeyboardButton("Создать промо", callback_data="cp"),
          types.InlineKeyboardButton("Администраторы", callback_data="admins"))
    m.add(types.InlineKeyboardButton("Выставить удачу", callback_data="luck"),
          types.InlineKeyboardButton("Выдать звёзды", callback_data="give"))
    m.add(types.InlineKeyboardButton("Рассылка", callback_data="broadcast"))
    m.add(types.InlineKeyboardButton("Меню", callback_data="menu"))
    return m

def wd_kb(wid):
    m = types.InlineKeyboardMarkup()
    m.add(types.InlineKeyboardButton("✅ Выплачено", callback_data=f"pay_{wid}"),
          types.InlineKeyboardButton("❌ Отказано", callback_data=f"deny_{wid}"))
    return m

# ================= СТАРТ =================
def menu_text(uid, uname):
    u = get_user(uid)
    cur.execute("SELECT COUNT(*) FROM tx WHERE user_id=? AND kind='bet'", (uid,))
    games = cur.fetchone()[0]
    cur.execute("SELECT COALESCE(SUM(amount),0) FROM withdrawals WHERE user_id=? AND status='paid'", (uid,))
    paid = cur.fetchone()[0]
    line = "━━━━━━━━━━━"
    return (f"{line}\n⚡ @RedUpBot\n⚡ Статистика игрока @{uname}\n{line}\n\n"
            f"Баланс: {u[2]} ⭐️\nВсего игр: {games} игр(ы)\n"
            f"Оборот звёзд: {total(uid, 'bet')} ⭐️\nВсего выиграно: {total(uid, 'win')} ⭐️\n"
            f"Всего пополнено: {total(uid, 'dep')} ⭐️\nВсего выведено: {paid} ⭐️\n{line}")

def send_menu(chat_id, uid, uname, edit=None):
    get_user(uid)
    update_username(uid, None if uname == "игрок" else uname)
    txt = menu_text(uid, uname)
    kb = main_kb(uid, None if uname == "игрок" else uname)
    if edit:
        bot.edit_message_text(txt, chat_id, edit, reply_markup=kb)
    else:
        bot.send_message(chat_id, txt, reply_markup=kb)

@bot.message_handler(commands=['start'], chat_types=['private'])
def start(msg):
    send_menu(msg.chat.id, msg.from_user.id, msg.from_user.username or "игрок")

@bot.callback_query_handler(func=lambda c: c.data == "menu")
def cb_menu(c):
    stop_input(c)
    send_menu(c.message.chat.id, c.from_user.id, c.from_user.username or "игрок", c.message.message_id)
    bot.answer_callback_query(c.id)

# ================= ПОПОЛНЕНИЕ =================
@bot.callback_query_handler(func=lambda c: c.data == "dep")
def cb_dep(c):
    stop_input(c)
    bot.edit_message_text(">Пополнить\nВыбери нужную сумму:", c.message.chat.id, c.message.message_id, reply_markup=dep_kb())
    bot.answer_callback_query(c.id)

@bot.callback_query_handler(func=lambda c: c.data.startswith("buy_"))
def cb_buy(c):
    amount = int(c.data.split("_")[1])
    try:
        send_bill(c.message.chat.id, c.from_user.id, amount)
        bot.answer_callback_query(c.id, "Счёт отправлен!")
    except Exception as e:
        bot.answer_callback_query(c.id, f"Ошибка оплаты: {e}", show_alert=True)

def send_bill(chat_id, uid, amount):
        bot.send_invoice(
            chat_id=chat_id,
            title=f"Пополнение на {amount}⭐",
            description=f"Покупка {amount} звёзд в RedUp",
            invoice_payload=f"dep_{uid}_{amount}_{random.randint(1000,9999)}",
            provider_token="",
            currency="XTR",
            prices=[types.LabeledPrice(label=f"{amount}⭐", amount=amount)],
            start_parameter="dep"
        )

@bot.callback_query_handler(func=lambda c: c.data == "dep_custom")
def cb_dep_custom(c):
    stop_input(c)
    bot.edit_message_text("Введи сумму пополнения (от 1 до 100000 ⭐):",
                          c.message.chat.id, c.message.message_id, reply_markup=back_kb())
    bot.answer_callback_query(c.id)
    bot.register_next_step_handler(c.message, dep_custom_step)

def dep_custom_step(msg):
    amount = num(msg)
    if not 1 <= amount <= 100000:
        bot.send_message(msg.chat.id, "❌ Нужно число от 1 до 100000", reply_markup=dep_kb())
        return
    try:
        send_bill(msg.chat.id, msg.from_user.id, amount)
    except Exception as e:
        bot.send_message(msg.chat.id, f"Ошибка оплаты: {e}", reply_markup=back_kb())

@bot.pre_checkout_query_handler(func=lambda q: True)
def pre_checkout(q):
    bot.answer_pre_checkout_query(q.id, ok=True)

@bot.message_handler(content_types=['successful_payment'])
def pay_ok(msg):
    payload = msg.successful_payment.invoice_payload
    parts = payload.split("_")
    amount = int(parts[2])
    get_user(msg.from_user.id)
    upd_bal(msg.from_user.id, amount, "dep", msg.successful_payment.telegram_payment_charge_id)
    bot.send_message(msg.chat.id, f"✅ Оплата прошла! Начислено {amount}⭐", reply_markup=back_kb())

# ================= ВЫВОД =================
@bot.callback_query_handler(func=lambda c: c.data == "wd")
def cb_wd(c):
    stop_input(c)
    left = wager_left(c.from_user.id)
    if left:
        bot.answer_callback_query(c.id, f"Вывод пока закрыт. Отыграй ещё {left}⭐ (нужно {WAGER_PERCENT}% от суммы).", show_alert=True)
        return
    txt = ("💸 Вывести\nПривет!\nНапиши, сколько хочешь вывести,\n"
           "Ограничение \"За раз не больше 100.000⭐\"")
    bot.edit_message_text(txt, c.message.chat.id, c.message.message_id, reply_markup=back_kb())
    bot.answer_callback_query(c.id)
    bot.register_next_step_handler(c.message, wd_amt_step)

def wd_amt_step(msg):
    amt = num(msg)
    if amt < 1:
        bot.send_message(msg.chat.id, "❌ Введи число больше нуля!", reply_markup=back_kb())
        return
    if wager_left(msg.from_user.id):
        bot.send_message(msg.chat.id, f"❌ Отыграй ещё {wager_left(msg.from_user.id)}⭐", reply_markup=back_kb())
        return
    if amt > 50000:
        bot.send_message(msg.chat.id, "❌ Максимум 50.000⭐", reply_markup=back_kb())
        return
    u = get_user(msg.from_user.id)
    if u[2] < amt:
        bot.send_message(msg.chat.id, "❌ Недостаточно средств!", reply_markup=back_kb())
        return
    upd_bal(msg.from_user.id, -amt, "wd")
    un = msg.from_user.username or "игрок"
    cur.execute("INSERT INTO withdrawals (user_id,username,amount) VALUES (?,?,?)", (msg.from_user.id, un, amt))
    conn.commit()
    wid = cur.lastrowid
    bot.send_message(msg.chat.id, f"✅ Заявка #{wid} на вывод {amt}⭐ создана!", reply_markup=back_kb())

    cur.execute("SELECT user_id, username FROM admins WHERE level >= 2")
    for aid, aun in cur.fetchall():
        try:
            target = aid
            if target == 0:
                cur.execute("SELECT user_id FROM users WHERE lower(username)=lower(?)", (aun,))
                rr = cur.fetchone()
                if rr:
                    target = rr[0]
            if target and target != 0:
                bot.send_message(target,
                    f"💸 ВЫВОДЫ\nЗаявка #{wid}\nЮзернейм @{un}\nРеквизиты: @{un}\nКоличество звёзд: {amt}",
                    reply_markup=wd_kb(wid))
        except Exception:
            pass

@bot.callback_query_handler(func=lambda c: c.data.startswith(("pay_", "deny_")))
def wd_cb(c):
    if is_admin(c.from_user.id, c.from_user.username) < 2:
        bot.answer_callback_query(c.id, "⛔ Нет доступа!", show_alert=True)
        return
    act, wid = c.data.split("_")
    wid = int(wid)
    cur.execute("SELECT user_id, amount, status FROM withdrawals WHERE id=?", (wid,))
    r = cur.fetchone()
    if not r or r[2] != "pending":
        bot.answer_callback_query(c.id, "Уже обработано!")
        return
    if act == "pay":
        cur.execute("UPDATE withdrawals SET status='paid' WHERE id=?", (wid,))
        bot.edit_message_text(c.message.text + "\n✅ Выплачено", c.message.chat.id, c.message.message_id)
        bot.send_message(r[0], f"✅ Заявка #{wid} на {r[1]}⭐ выплачена!")
    else:
        cur.execute("UPDATE withdrawals SET status='denied' WHERE id=?", (wid,))
        upd_bal(r[0], r[1], "refund")
        bot.edit_message_text(c.message.text + "\n❌ Отказано", c.message.chat.id, c.message.message_id)
        bot.send_message(r[0], f"❌ Заявка #{wid} отклонена. Звёзды возвращены.")
    conn.commit()
    bot.answer_callback_query(c.id)

# ================= ИГРЫ =================
EDGE = 0.95   # игроку в среднем возвращается 95% ставки (кроме орла/решки: 100%)
ROCKET = [1.2, 1.5, 2, 3, 5, 10]
CASE_PRICES = [25, 100, 500]
CASE_DROPS = [0, 0.5, 1, 2, 4, 10]          # множители цены кейса
CASE_CHANCES = [27, 35, 20, 12, 4.5, 1.5]   # шансы в %
CARDS = {11: "В", 12: "Д", 13: "К", 14: "Т"}

def card(n):
    return CARDS.get(n, str(n))

def btn(text, data):
    return types.InlineKeyboardButton(text, callback_data=data)

def load_game(uid):
    cur.execute("SELECT data FROM active_games WHERE user_id=?", (uid,))
    r = cur.fetchone()
    return json.loads(r[0]) if r else None

def save_game(uid, g):
    cur.execute("INSERT OR REPLACE INTO active_games VALUES (?,?)", (uid, json.dumps(g)))
    conn.commit()

def end_game(uid):
    cur.execute("DELETE FROM active_games WHERE user_id=?", (uid,))
    conn.commit()

def payout(g):
    return int(g["bet"] * g["mult"] + 1e-9)

def game_view(g, reveal=False):
    m = types.InlineKeyboardMarkup(row_width=5)
    head = f"Ставка: {g['bet']}⭐ | x{g['mult']:.2f}"
    if g["type"] == "rocket":
        head = "🚀 Ракетка\n" + head
        if not reveal and g["step"] < len(ROCKET):
            m.add(btn(f"🚀 Лететь до x{ROCKET[g['step']]}", "a_fly"))
    elif g["type"] == "mines":
        head = f"💣 Мины: {g['count']}\n" + head
        cells = []
        for i in range(25):
            face = "💎" if i in g["open"] else "💣" if reveal and i in g["mines"] else "⬜"
            cells.append(btn(face, f"a_{i}"))
        m.add(*cells)
    else:
        c = g["card"]
        head = f"🃏 Карта: {card(c)}\n" + head
        if not reveal:
            row = []
            if c < 14:
                row.append(btn(f"⬆️ Выше x{13 / (14 - c):.2f}", "a_hi"))
            if c > 2:
                row.append(btn(f"⬇️ Ниже x{13 / (c - 2):.2f}", "a_lo"))
            m.add(*row)
    if not reveal and g["step"] > 0:
        m.add(btn(f"💰 Забрать {payout(g)}⭐", "a_take"))
    return head, m

@bot.callback_query_handler(func=lambda c: c.data == "games")
def cb_games(c):
    stop_input(c)
    g = load_game(c.from_user.id)
    if g:  # сначала доиграть начатое
        head, m = game_view(g)
        sent = bot.edit_message_text(head, c.message.chat.id, c.message.message_id, reply_markup=m)
        g["msg"] = c.message.message_id
        save_game(c.from_user.id, g)
    else:
        bot.edit_message_text(">игры\nВыбери игру:", c.message.chat.id, c.message.message_id, reply_markup=games_kb())
    bot.answer_callback_query(c.id)

def ask_bet(c, game, extra=None):
    stop_input(c)
    if load_game(c.from_user.id):
        bot.answer_callback_query(c.id, "Сначала доиграй: нажми «Игры»", show_alert=True)
        return
    bot.edit_message_text(f"Твой баланс: {get_user(c.from_user.id)[2]}⭐\nВведи сумму ставки:",
                          c.message.chat.id, c.message.message_id, reply_markup=back_kb("games"))
    bot.answer_callback_query(c.id)
    bot.register_next_step_handler(c.message, bet_step, game, extra)

def bet_step(msg, game, extra):
    uid, bet = msg.from_user.id, num(msg)
    if bet < 1 or get_user(uid)[2] < bet:
        bot.send_message(msg.chat.id, "❌ Неверная ставка или не хватает звёзд", reply_markup=back_kb("games"))
        return
    if load_game(uid):
        bot.send_message(msg.chat.id, "Сначала доиграй начатую игру", reply_markup=back_kb("games"))
        return
    if game == "coin":
        upd_bal(uid, -bet, "bet", "орёл/решка")
        res = random.choice(["Орёл", "Решка"])
        if res == extra:
            upd_bal(uid, bet * 2, "win", "орёл/решка")
            text = f"🪙 Выпал: {res}\n🎉 Выигрыш {bet * 2}⭐"
        else:
            text = f"🪙 Выпал: {res}\n😢 Проигрыш {bet}⭐"
        bot.send_message(msg.chat.id, text, reply_markup=games_kb())
        return
    upd_bal(uid, -bet, "bet", game)
    g = {"type": game, "bet": bet, "step": 0, "mult": 1.0}
    if game == "mines":
        g.update(count=extra, mines=random.sample(range(25), extra), open=[])
    if game == "hilo":
        g.update(card=random.randint(2, 14), mult=EDGE)
    head, m = game_view(g)
    g["msg"] = bot.send_message(msg.chat.id, head, reply_markup=m).message_id
    save_game(uid, g)

@bot.callback_query_handler(func=lambda c: c.data in ("g_rocket", "g_hilo"))
def cb_start_game(c):
    ask_bet(c, c.data[2:])

@bot.callback_query_handler(func=lambda c: c.data == "g_mines")
def cb_mines(c):
    stop_input(c)
    m = types.InlineKeyboardMarkup(row_width=3)
    m.add(*[btn(f"{n} мин", f"mn_{n}") for n in (3, 5, 10)])
    m.add(btn("Назад", "games"))
    bot.edit_message_text("💣 Сколько мин на поле 5×5?", c.message.chat.id, c.message.message_id, reply_markup=m)
    bot.answer_callback_query(c.id)

@bot.callback_query_handler(func=lambda c: c.data in ("mn_3", "mn_5", "mn_10"))
def cb_mines_count(c):
    ask_bet(c, "mines", int(c.data[3:]))

@bot.callback_query_handler(func=lambda c: c.data == "coin")
def cb_coin(c):
    stop_input(c)
    bot.edit_message_text("Выбери сторону (выигрыш x2):", c.message.chat.id, c.message.message_id,
                          reply_markup=coin_side_kb())
    bot.answer_callback_query(c.id)

@bot.callback_query_handler(func=lambda c: c.data in ["side_o", "side_r"])
def cb_side(c):
    ask_bet(c, "coin", "Орёл" if c.data == "side_o" else "Решка")

@bot.callback_query_handler(func=lambda c: c.data.startswith("a_"))
def cb_action(c):
    uid, a = c.from_user.id, c.data[2:]
    g = load_game(uid)
    if not g or g["msg"] != c.message.message_id:
        bot.answer_callback_query(c.id, "Эта игра уже закончена")
        return
    lost, note = False, ""
    if a == "take":
        if g["step"] == 0:
            bot.answer_callback_query(c.id)
            return
    elif a == "fly" and g["type"] == "rocket" and g["step"] < len(ROCKET):
        target = ROCKET[g["step"]]
        chance = EDGE / target if g["step"] == 0 else g["mult"] / target
        if random.random() < chance:
            g["mult"], g["step"] = target, g["step"] + 1
        else:
            lost, note = True, "💥 Ракета взорвалась!"
    elif a.isdigit() and g["type"] == "mines":
        i = int(a)
        if i in g["open"] or not 0 <= i < 25:
            bot.answer_callback_query(c.id)
            return
        if i in g["mines"]:
            lost, note = True, "💥 Мина!"
        else:
            left = 25 - len(g["open"])
            factor = left / (left - g["count"])
            g["mult"] = (EDGE if g["step"] == 0 else g["mult"]) * factor
            g["open"].append(i)
            g["step"] += 1
    elif a in ("hi", "lo") and g["type"] == "hilo":
        old = g["card"]
        ways = 14 - old if a == "hi" else old - 2
        if ways == 0:
            bot.answer_callback_query(c.id)
            return
        g["card"] = random.randint(2, 14)
        if (g["card"] > old) if a == "hi" else (g["card"] < old):
            g["mult"] *= 13 / ways
            g["step"] += 1
        else:
            lost, note = True, f"❌ Выпала {card(g['card'])}. Равная карта тоже проигрыш."
    else:
        bot.answer_callback_query(c.id)
        return

    done = (a == "take"
            or (g["type"] == "rocket" and g["step"] == len(ROCKET))
            or (g["type"] == "mines" and len(g["open"]) == 25 - g["count"]))
    if lost or done:
        end_game(uid)
        head, m = game_view(g, reveal=True)
        if lost:
            head += f"\n\n{note}\nПроигрыш {g['bet']}⭐"
        else:
            upd_bal(uid, payout(g), "win", g["type"])
            head += f"\n\n🎉 Ты забрал {payout(g)}⭐"
        m.add(btn("🎮 Игры", "games"), btn("Меню", "menu"))
    else:
        save_game(uid, g)
        head, m = game_view(g)
    bot.edit_message_text(head, c.message.chat.id, c.message.message_id, reply_markup=m)
    bot.answer_callback_query(c.id)

@bot.callback_query_handler(func=lambda c: c.data == "g_cases")
def cb_cases(c):
    stop_input(c)
    m = types.InlineKeyboardMarkup(row_width=3)
    m.add(*[btn(f"🎁 {p}⭐", f"case_{p}") for p in CASE_PRICES])
    m.add(btn("Назад", "games"))
    drops = "\n".join(f"x{d} цены: {ch}%" for d, ch in zip(CASE_DROPS, CASE_CHANCES))
    bot.edit_message_text(f"🎁 Кейсы\nЧто может выпасть:\n{drops}",
                          c.message.chat.id, c.message.message_id, reply_markup=m)
    bot.answer_callback_query(c.id)

@bot.callback_query_handler(func=lambda c: c.data.startswith("case_"))
def cb_open_case(c):
    uid, price = c.from_user.id, int(c.data[5:])
    if price not in CASE_PRICES or get_user(uid)[2] < price:
        bot.answer_callback_query(c.id, "❌ Не хватает звёзд", show_alert=True)
        return
    upd_bal(uid, -price, "bet", "кейс")
    prize = int(price * random.choices(CASE_DROPS, weights=CASE_CHANCES)[0])
    if prize:
        upd_bal(uid, prize, "win", "кейс")
    m = types.InlineKeyboardMarkup()
    m.add(btn(f"Открыть ещё ({price}⭐)", f"case_{price}"))
    m.add(btn("Назад", "g_cases"), btn("Меню", "menu"))
    bot.send_message(c.message.chat.id, f"🎁 Кейс за {price}⭐\nВыпало: {prize}⭐\nБаланс: {get_user(uid)[2]}⭐", reply_markup=m)
    bot.answer_callback_query(c.id)

# ================= ПРОМО =================
@bot.callback_query_handler(func=lambda c: c.data == "promo")
def cb_promo(c):
    stop_input(c)
    txt = (">Промокод\nВведи существующий промокод:\n"
           "-Промокод не существует или активации закончилось\n"
           "- Успешно +(количество звезд)\n(Можно использовать один раз)")
    bot.edit_message_text(txt, c.message.chat.id, c.message.message_id, reply_markup=back_kb())
    bot.answer_callback_query(c.id)
    bot.register_next_step_handler(c.message, promo_step)

def promo_step(msg):
    code = (msg.text or "").upper().strip()
    cur.execute("SELECT reward, uses_left FROM promos WHERE code=?", (code,))
    p = cur.fetchone()
    if not p or p[1] <= 0:
        bot.send_message(msg.chat.id, "-Промокод не существует или активации закончилось", reply_markup=back_kb())
        return
    u = get_user(msg.from_user.id)
    used = u[3].split(",") if u[3] else []
    if code in used:
        bot.send_message(msg.chat.id, "❌ Ты уже использовал этот промокод!", reply_markup=back_kb())
        return
    upd_bal(msg.from_user.id, p[0], "promo", code)
    used.append(code)
    cur.execute("UPDATE users SET used_promos=? WHERE user_id=?", (",".join(used), msg.from_user.id))
    cur.execute("UPDATE promos SET uses_left = uses_left - 1 WHERE code=?", (code,))
    conn.commit()
    bot.send_message(msg.chat.id, f"✅ Успешно +{p[0]}⭐", reply_markup=back_kb())

# ================= АДМИН ПАНЕЛЬ =================
@bot.callback_query_handler(func=lambda c: c.data == "admin")
def cb_admin(c):
    stop_input(c)
    if is_admin(c.from_user.id, c.from_user.username) == 0:
        bot.answer_callback_query(c.id, "⛔ Нет доступа!", show_alert=True)
        return
    bot.edit_message_text(">Админ панель", c.message.chat.id, c.message.message_id, reply_markup=admin_kb())
    bot.answer_callback_query(c.id)

@bot.callback_query_handler(func=lambda c: c.data == "cp")
def cb_cp(c):
    if is_admin(c.from_user.id, c.from_user.username) < 2:
        bot.answer_callback_query(c.id, "⛔ Нужен 2 уровень!", show_alert=True)
        return
    bot.edit_message_text("Введи: КОД СУММА КОЛ_АКТИВАЦИЙ\n(Пример: SUMMER 500 10)",
                          c.message.chat.id, c.message.message_id, reply_markup=back_kb("admin"))
    bot.answer_callback_query(c.id)
    bot.register_next_step_handler(c.message, save_promo)

def save_promo(msg):
    parts = (msg.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        bot.send_message(msg.chat.id, "❌ Неверный формат! Пример: SUMMER 500 10", reply_markup=back_kb("admin"))
        return
    code = parts[0].upper()
    reward = int(parts[1])
    uses = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else 1
    cur.execute("INSERT OR REPLACE INTO promos (code,reward,uses_left) VALUES (?,?,?)", (code, reward, uses))
    conn.commit()
    bot.send_message(msg.chat.id, f"✅ Промокод {code} на {reward}⭐ (активаций: {uses}) создан!", reply_markup=admin_kb())

@bot.callback_query_handler(func=lambda c: c.data == "give")
def cb_give(c):
    if is_admin(c.from_user.id, c.from_user.username) < 3:
        bot.answer_callback_query(c.id, "⛔ Нужен 3 уровень!", show_alert=True)
        return
    bot.edit_message_text("Введи @username и сумму через пробел:", c.message.chat.id, c.message.message_id, reply_markup=back_kb("admin"))
    bot.answer_callback_query(c.id)
    bot.register_next_step_handler(c.message, give_step)

def give_step(msg):
    parts = (msg.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        bot.send_message(msg.chat.id, "❌ Неверный формат.", reply_markup=back_kb("admin"))
        return
    un = parts[0].lstrip("@")
    amt = int(parts[1])
    cur.execute("SELECT user_id FROM users WHERE lower(username)=lower(?)", (un,))
    r = cur.fetchone()
    if not r:
        bot.send_message(msg.chat.id, "❌ Игрок не найден (пусть напишет /start).", reply_markup=back_kb("admin"))
        return
    upd_bal(r[0], amt, "give", f"админ {msg.from_user.id}")
    bot.send_message(msg.chat.id, f"✅ Выдано {amt}⭐ игроку @{un}", reply_markup=admin_kb())
    try: bot.send_message(r[0], f"🎁 Админ выдал тебе {amt}⭐!")
    except: pass

@bot.callback_query_handler(func=lambda c: c.data == "luck")
def cb_luck(c):
    if is_admin(c.from_user.id, c.from_user.username) < 4:
        bot.answer_callback_query(c.id, "⛔ Только Кодер (4 лвл)!", show_alert=True)
        return
    bot.edit_message_text("Введи @username и сумму удачи через пробел:", c.message.chat.id, c.message.message_id, reply_markup=back_kb("admin"))
    bot.answer_callback_query(c.id)
    bot.register_next_step_handler(c.message, luck_step)

def luck_step(msg):
    parts = (msg.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        bot.send_message(msg.chat.id, "❌ Неверный формат.", reply_markup=back_kb("admin"))
        return
    un = parts[0].lstrip("@")
    amt = int(parts[1])
    cur.execute("SELECT user_id FROM users WHERE lower(username)=lower(?)", (un,))
    r = cur.fetchone()
    if not r:
        bot.send_message(msg.chat.id, "❌ Игрок не найден.", reply_markup=back_kb("admin"))
        return
    upd_bal(r[0], amt, "luck", f"админ {msg.from_user.id}")
    bot.send_message(msg.chat.id, f"✅ Удача +{amt}⭐ игроку @{un}", reply_markup=admin_kb())
    try: bot.send_message(r[0], f"🍀 Удача казино: +{amt}⭐!")
    except: pass

# ================= СТАТИСТИКА И ТРАНЗАКЦИИ =================
KINDS = {"dep": "Пополнение", "bet": "Ставка", "win": "Выигрыш", "wd": "Заявка на вывод",
         "refund": "Возврат", "promo": "Промокод", "give": "Выдача", "luck": "Удача", "old": "Старый баланс"}
PER_PAGE = 10

def one(sql):
    cur.execute(sql)
    return cur.fetchone()[0] or 0

def denied(c):
    if is_admin(c.from_user.id, c.from_user.username) < 2:
        bot.answer_callback_query(c.id, "⛔ Нужен 2 уровень!", show_alert=True)
        return True
    return False

@bot.callback_query_handler(func=lambda c: c.data == "stats")
def cb_stats(c):
    if denied(c):
        return
    s = lambda k: one(f"SELECT SUM(ABS(amount)) FROM tx WHERE kind='{k}'")
    txt = (f"📊 Статистика\n\nИгроков: {one('SELECT COUNT(*) FROM users')}\n"
           f"Балансы игроков: {one('SELECT SUM(balance) FROM users')}⭐\n"
           f"Игр: {one("SELECT COUNT(*) FROM tx WHERE kind='bet'")}\n"
           f"Оборот: {s('bet')}⭐\nВыиграно игроками: {s('win')}⭐\n"
           f"Пополнено: {s('dep')}⭐\n"
           f"Выведено: {one("SELECT SUM(amount) FROM withdrawals WHERE status='paid'")}⭐\n"
           f"Ждут выплаты: {one("SELECT SUM(amount) FROM withdrawals WHERE status='pending'")}⭐")
    bot.edit_message_text(txt, c.message.chat.id, c.message.message_id, reply_markup=back_kb("admin"))
    bot.answer_callback_query(c.id)

@bot.callback_query_handler(func=lambda c: c.data == "txmenu")
def cb_txmenu(c):
    if denied(c):
        return
    stop_input(c)
    m = types.InlineKeyboardMarkup(row_width=1)
    m.add(types.InlineKeyboardButton("Все транзакции", callback_data="tx_0_0"),
          types.InlineKeyboardButton("Один игрок", callback_data="txuser"),
          types.InlineKeyboardButton("⬅️ Назад", callback_data="admin"))
    bot.edit_message_text("🧾 Транзакции", c.message.chat.id, c.message.message_id, reply_markup=m)
    bot.answer_callback_query(c.id)

def tx_page(uid, page):
    where, args = ("WHERE t.user_id=?", (uid,)) if uid else ("", ())
    cur.execute(f"SELECT COUNT(*) FROM tx t {where}", args)
    pages = max(1, math.ceil(cur.fetchone()[0] / PER_PAGE))
    page = max(0, min(page, pages - 1))
    cur.execute(f"""SELECT t.id, t.kind, t.amount, t.ts, t.user_id, u.username FROM tx t
                    LEFT JOIN users u ON u.user_id=t.user_id {where}
                    ORDER BY t.id DESC LIMIT ? OFFSET ?""", (*args, PER_PAGE, page * PER_PAGE))
    lines = [f"#{i} {time.strftime('%d.%m %H:%M', time.localtime(ts))} @{un or u}: {KINDS.get(k, k)} {amt:+}⭐"
             for i, k, amt, ts, u, un in cur.fetchall()]
    m = types.InlineKeyboardMarkup(row_width=2)
    nav = []
    if page > 0:
        nav.append(types.InlineKeyboardButton("⬅️", callback_data=f"tx_{uid}_{page - 1}"))
    if page < pages - 1:
        nav.append(types.InlineKeyboardButton("➡️", callback_data=f"tx_{uid}_{page + 1}"))
    if nav:
        m.add(*nav)
    m.add(types.InlineKeyboardButton("Назад", callback_data="txmenu"))
    return f"🧾 Стр. {page + 1}/{pages}\n\n" + ("\n".join(lines) or "Пусто"), m

@bot.callback_query_handler(func=lambda c: c.data.startswith("tx_"))
def cb_tx(c):
    if denied(c):
        return
    _, uid, page = c.data.split("_")
    txt, m = tx_page(int(uid), int(page))
    bot.edit_message_text(txt, c.message.chat.id, c.message.message_id, reply_markup=m)
    bot.answer_callback_query(c.id)

@bot.callback_query_handler(func=lambda c: c.data == "txuser")
def cb_txuser(c):
    if denied(c):
        return
    stop_input(c)
    bot.edit_message_text("Введи @username или ID игрока:", c.message.chat.id, c.message.message_id, reply_markup=back_kb("txmenu"))
    bot.answer_callback_query(c.id)
    bot.register_next_step_handler(c.message, txuser_step)

def txuser_step(msg):
    q = (msg.text or "").strip().lstrip("@")
    cur.execute("SELECT user_id FROM users WHERE lower(username)=lower(?) OR CAST(user_id AS TEXT)=?", (q, q))
    r = cur.fetchone()
    if not r:
        bot.send_message(msg.chat.id, "❌ Игрок не найден", reply_markup=back_kb("txmenu"))
        return
    txt, m = tx_page(r[0], 0)
    bot.send_message(msg.chat.id, txt, reply_markup=m)

# ================= РАССЫЛКА =================
@bot.callback_query_handler(func=lambda c: c.data == "broadcast")
def cb_broadcast(c):
    if is_admin(c.from_user.id, c.from_user.username) < 3:
        bot.answer_callback_query(c.id, "⛔ Нужен 3 уровень (Овнер)!", show_alert=True)
        return
    bot.edit_message_text("Введи текст для массовой рассылки:",
                          c.message.chat.id, c.message.message_id, reply_markup=back_kb("admin"))
    bot.answer_callback_query(c.id)
    bot.register_next_step_handler(c.message, broadcast_step)

def broadcast_step(msg):
    text = msg.text
    if not text:
        bot.send_message(msg.chat.id, "❌ Нужен текст", reply_markup=admin_kb())
        return
    cur.execute("SELECT user_id FROM users")
    users = cur.fetchall()
    sent = 0
    failed = 0
    for (uid,) in users:
        try:
            bot.send_message(uid, f"📢 <b>Рассылка</b>\n\n{text}")
            sent += 1
        except Exception:
            failed += 1
    bot.send_message(msg.chat.id, f"✅ Рассылка завершена.\nОтправлено: {sent}\nОшибок: {failed}", reply_markup=admin_kb())

# ================= АДМИНЫ =================
@bot.callback_query_handler(func=lambda c: c.data == "admins")
def cb_admins(c):
    if is_admin(c.from_user.id, c.from_user.username) < 2:
        bot.answer_callback_query(c.id, "⛔ Нужен 2 уровень!", show_alert=True)
        return
    cur.execute("SELECT user_id, username, level FROM admins")
    txt = ">Админы\nСписок админов:\n"
    mk = types.InlineKeyboardMarkup(row_width=1)
    for uid, un, lvl in cur.fetchall():
        txt += f"@{un} :: {lvl} лвл ({lvl_name(lvl)})\n"
        mk.add(types.InlineKeyboardButton(f"@{un} ({lvl} лвл)", callback_data=f"adm_{un}"))
    mk.add(types.InlineKeyboardButton("➕ Добавить админа", callback_data="add_admin"))
    mk.add(types.InlineKeyboardButton("⬅️ Назад", callback_data="admin"))
    bot.edit_message_text(txt, c.message.chat.id, c.message.message_id, reply_markup=mk)
    bot.answer_callback_query(c.id)

@bot.callback_query_handler(func=lambda c: c.data.startswith("lvlup_"))
def lvlup_cb(c):
    lvl = is_admin(c.from_user.id, c.from_user.username)
    if lvl < 3:
        bot.answer_callback_query(c.id, "⛔ Нужен 3 лвл (Овнер)!", show_alert=True)
        return
    un = c.data.split("_", 1)[1]
    cur.execute("SELECT level,user_id FROM admins WHERE lower(username)=lower(?)", (un,))
    a = cur.fetchone()
    if not a:
        return
    if a[0] == 4 and not is_main(c.from_user.id, c.from_user.username):
        bot.answer_callback_query(c.id, f"⛔ Только @{MAIN_ADMIN} может менять 4 лвл!", show_alert=True)
        return
    nl = min(a[0] + 1, 4)
    cur.execute("UPDATE admins SET level=? WHERE lower(username)=lower(?)", (nl, un))
    conn.commit()
    bot.answer_callback_query(c.id, f"Повышено до {nl}!")
    bot.edit_message_text(f"✅ @{un} повышен до {nl} лвла ({lvl_name(nl)})!",
                          c.message.chat.id, c.message.message_id)
    cur.execute("SELECT user_id FROM users WHERE lower(username)=lower(?)", (un,))
    r = cur.fetchone()
    if r:
        try: bot.send_message(r[0], f"🎉 Твой уровень админа повышен до {nl} ({lvl_name(nl)})!")
        except: pass

@bot.callback_query_handler(func=lambda c: c.data.startswith("lvldown_"))
def lvldown_cb(c):
    lvl = is_admin(c.from_user.id, c.from_user.username)
    if lvl < 3:
        bot.answer_callback_query(c.id, "⛔ Нужен 3 лвл (Овнер)!", show_alert=True)
        return
    un = c.data.split("_", 1)[1]
    cur.execute("SELECT level,user_id FROM admins WHERE lower(username)=lower(?)", (un,))
    a = cur.fetchone()
    if not a:
        return
    if un.lower() == MAIN_ADMIN.lower():
        bot.answer_callback_query(c.id, f"⛔ @{MAIN_ADMIN} нельзя понизить!", show_alert=True)
        return
    if a[0] == 4 and not is_main(c.from_user.id, c.from_user.username):
        bot.answer_callback_query(c.id, f"⛔ Только @{MAIN_ADMIN} может менять 4 лвл!", show_alert=True)
        return
    nl = max(a[0] - 1, 1)
    if nl == a[0]:
        bot.answer_callback_query(c.id, "Уже 1 лвл.")
        return
    cur.execute("UPDATE admins SET level=? WHERE lower(username)=lower(?)", (nl, un))
    conn.commit()
    bot.answer_callback_query(c.id, f"Понижено до {nl}")
    bot.edit_message_text(f"⬇️ @{un} понижен до {nl} лвла ({lvl_name(nl)})!",
                          c.message.chat.id, c.message.message_id)
    cur.execute("SELECT user_id FROM users WHERE lower(username)=lower(?)", (un,))
    r = cur.fetchone()
    if r:
        try: bot.send_message(r[0], f"⬇️ Твой уровень админа понижен до {nl} ({lvl_name(nl)})!")
        except: pass

@bot.callback_query_handler(func=lambda c: c.data.startswith("kick_"))
def kick_cb(c):
    lvl = is_admin(c.from_user.id, c.from_user.username)
    if lvl < 3:
        bot.answer_callback_query(c.id, "⛔ Нужен 3 лвл (Овнер)!", show_alert=True)
        return
    un = c.data.split("_", 1)[1]
    if un.lower() == MAIN_ADMIN.lower():
        bot.answer_callback_query(c.id, f"⛔ @{MAIN_ADMIN} нельзя выгнать!", show_alert=True)
        return
    cur.execute("SELECT level,user_id FROM admins WHERE lower(username)=lower(?)", (un,))
    a = cur.fetchone()
    if not a:
        return
    if a[0] == 4 and not is_main(c.from_user.id, c.from_user.username):
        bot.answer_callback_query(c.id, f"⛔ Только @{MAIN_ADMIN} может выгнать 4 лвл!", show_alert=True)
        return
    cur.execute("DELETE FROM admins WHERE lower(username)=lower(?)", (un,))
    conn.commit()
    bot.answer_callback_query(c.id, f"@{un} выгнан")
    bot.edit_message_text(f"🗑 @{un} выгнан из админов!", c.message.chat.id, c.message.message_id)
    cur.execute("SELECT user_id FROM users WHERE lower(username)=lower(?)", (un,))
    r = cur.fetchone()
    if r:
        try: bot.send_message(r[0], "❌ Ты больше не админ TiriUp Casino.")
        except: pass

@bot.message_handler(func=lambda m: m.text and m.text.startswith(".lvlup"))
def cmd_lvlup(msg):
    if is_admin(msg.from_user.id, msg.from_user.username) < 3:
        bot.send_message(msg.chat.id, "⛔ Нужен 3 лвл (Овнер)!")
        return
    parts = msg.text.split()
    if len(parts) < 2:
        bot.send_message(msg.chat.id, "Использование: .lvlup @username")
        return
    un = parts[1].lstrip("@")
    cur.execute("SELECT level, user_id FROM admins WHERE lower(username)=lower(?)", (un,))
    a = cur.fetchone()
    if not a:
        bot.send_message(msg.chat.id, f"❌ @{un} не в списке админов.")
        return
    if a[0] == 4 and not is_main(msg.from_user.id, msg.from_user.username):
        bot.send_message(msg.chat.id, f"⛔ Только @{MAIN_ADMIN} может менять 4 лвл!")
        return
    old_lvl = a[0]
    new_lvl = min(old_lvl + 1, 4)
    if new_lvl == old_lvl:
        bot.send_message(msg.chat.id, f"⚠️ @{un} уже максимального уровня (4 — Кодер).")
        return
    cur.execute("UPDATE admins SET level=? WHERE lower(username)=lower(?)", (new_lvl, un))
    conn.commit()
    bot.send_message(msg.chat.id, f"✅ @{un} повышен до {new_lvl} лвла ({lvl_name(new_lvl)})!")
    cur.execute("SELECT user_id FROM users WHERE lower(username)=lower(?)", (un,))
    r = cur.fetchone()
    if r:
        try:
            bot.send_message(r[0], f"🎉 Твой уровень админа повышен до {new_lvl} ({lvl_name(new_lvl)})!")
        except Exception:
            pass

@bot.callback_query_handler(func=lambda c: c.data.startswith("adm_"))
def cb_adm_card(c):
    if denied(c):
        return
    un = c.data[4:]
    m = types.InlineKeyboardMarkup(row_width=2)
    m.add(types.InlineKeyboardButton("⬆️ Повысить", callback_data=f"lvlup_{un}"),
          types.InlineKeyboardButton("⬇️ Понизить", callback_data=f"lvldown_{un}"))
    m.add(types.InlineKeyboardButton("🗑 Выгнать", callback_data=f"kick_{un}"))
    m.add(types.InlineKeyboardButton("⬅️ Назад", callback_data="admins"))
    bot.edit_message_text(f"Админ @{un}", c.message.chat.id, c.message.message_id, reply_markup=m)
    bot.answer_callback_query(c.id)

@bot.callback_query_handler(func=lambda c: c.data == "add_admin")
def cb_add_admin(c):
    if is_admin(c.from_user.id, c.from_user.username) < 3:
        bot.answer_callback_query(c.id, "⛔ Нужен 3 уровень!", show_alert=True)
        return
    bot.edit_message_text("Введи @username нового админа:", c.message.chat.id, c.message.message_id, reply_markup=back_kb("admin"))
    bot.answer_callback_query(c.id)
    bot.register_next_step_handler(c.message, add_admin_step)

def add_admin_step(msg):
    un = (msg.text or "").strip().lstrip("@")
    cur.execute("SELECT user_id FROM users WHERE lower(username)=lower(?)", (un,))
    r = cur.fetchone()
    if not r:
        bot.send_message(msg.chat.id, "❌ Игрок не найден (пусть напишет /start).", reply_markup=back_kb("admin"))
        return
    cur.execute("INSERT OR IGNORE INTO admins (user_id,username,level) VALUES (?,?,1)", (r[0], un))
    conn.commit()
    bot.send_message(msg.chat.id, f"✅ @{un} теперь админ 1 лвл", reply_markup=admin_kb())

# ================= ЗАПУСК =================
print("Бот запущен...")
bot.infinity_polling(),
