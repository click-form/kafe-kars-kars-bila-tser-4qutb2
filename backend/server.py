#!/usr/bin/env python3
"""Booking backend: receives a table reservation from the site and sends it to Telegram.

Standard library only. NOT used on GitHub Pages (static hosting only).
Run it on your own hosting:  python3 server.py
See README.md for setup.
"""
import hmac
import html
import json
import os
import re
import threading
import time
import datetime
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
SITE_NAME = os.environ.get("SITE_NAME", "Сайт")
ALLOWED_ORIGINS = [o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
PORT = int(os.environ.get("PORT", "8080"))
TRUST_PROXY = os.environ.get("TRUST_PROXY", "0") == "1"
RATE_LIMIT = int(os.environ.get("RATE_LIMIT", "5"))
RATE_WINDOW = int(os.environ.get("RATE_WINDOW_SECONDS", "600"))
MAX_BODY = 4096
BOOKINGS_FILE = os.environ.get("BOOKINGS_FILE", "bookings.jsonl")
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
MAX_GUESTS = int(os.environ.get("MAX_GUESTS", "20"))
MIN_ADVANCE_MINUTES = int(os.environ.get("MIN_ADVANCE_MINUTES", "0"))
MAX_DAYS_AHEAD = int(os.environ.get("MAX_DAYS_AHEAD", "180"))
log_lock = threading.Lock()

hits = defaultdict(deque)
PHONE_RE = re.compile(r"^[0-9+()\- ]{7,20}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^\d{2}:\d{2}$")


def clean(value, limit):
    value = str(value or "")
    value = "".join(ch for ch in value if ch.isprintable())
    return value.strip()[:limit]


def rate_limited(ip):
    now = time.time()
    q = hits[ip]
    while q and now - q[0] > RATE_WINDOW:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        return True
    q.append(now)
    return False


# Generated from this site's selectable menu. Never accept client-provided dish names.
DISHES = {"0":"Капуста квашена · (олія, цибуля), 150/20/50 · 30.00","1":"Маслини · 100г · 40.00","2":"Соління асорті · (огірки мариновані, помідори мариновані, · 5.00","3":"перець маринований · 1 шт · 6.00","4":"Маринований часник · 100г · 25.00","5":"Гриби мариновані · (шампіньйони), 100г · 30.00","6":"Оселедец з цибулею · 100г · 35.00","7":"Бастурма · (в'ялена яловичина в спеціях), 100г · 55.00","8":"Бринза · 100г · 35.00","9":"Сир сулугуні · 100г · 35.00","10":"Ніжка свина маринована · 1 шт · 40.00","11":"Зелень · (кінза, петрушка, зел.цибуля), 40г · 20.00","12":"Лимон з цукром · 0,5 шт · 20.00","13":"Хліб український, білий · 1 шт · 1.00","14":"Лаваш · 1 шт · 10.00","15":"Сало з часником · (2 шмат.хліба), 50 г · 25.00","16":"Язик відварний · 100г · 40.00","17":"Рулет м'ясний · 100г · 55.00","18":"Овочеве асорті з редисом · 250г · 45.00","19":"Салат «Грецький» · 65.00","20":"Салат «По-домашньому» · (огірки, помідори, цибуля), 250г · 45.00","21":"Салат з капусти · (капуста, огірок, кріп, олія запашна), 200г · 30.00","22":"Салат «П'ятихвилинка» · (огірки, часник, кріп), 200г · 40.00","23":"Овочеве асорті · (огірки, помідори, перець), 250г · 45.00","24":"«Цезар» · 80.00","25":"«Столичний» · 65.00","26":"«Ситний» · 65.00","27":"«Улюблений» · 65.00","28":"«Оленка» · 65.00","29":"«Пікантний» · 65.00","30":"«Едем» · 80.00","31":"«Смачний» · 80.00","32":"Карасики смажені на сковороді · -100г · 24.00","33":"Борщ «Український» зі сметаною · 350г · 35.00","34":"Солянка збірна · 350г · 35.00","35":"Бульйон курячий з лапшою та зеленню · 350г · 35.00","36":"Уха по-царськи з сьомгою · 350г · 35.00","37":"Окрошка · 200г · 35.00","38":"Картопля пюре · 200г · 30.00","39":"Картопля фрі · 200г · 30.00","40":"Картопля по-селянськи з часником · 200г · 30.00","41":"Картопля «молода» по сезону · 200г · 30.00","42":"Деруни зі сметаною · 1порц. · 40.00","43":"Шашлик «По-карськи» (чалағач) · 100г · 32.00","44":"Шашлик з ребра · 250г · 75.00","45":"Люля кебаб (курка) · 200г · 55.00","46":"Люля кебаб (яловичина) · 200г · 65.00","47":"Перепілка · 100г · 34.00","48":"Шашлик з овочів «Літній» (баклажан, перець, помідор) по сезону · 1порц. · 50.00","49":"Печінка теляча · 100г · 25.00","50":"Шашлик з філе телятини (шматочки) · 100г · 32.00","51":"Свинина шматочками (м'якоть) · 100г · 32.00","52":"Картопля з салом (смажена на шампурі) · 200г · 30.00","53":"Картопля з вершковим маслом (смажена на шампурі) · 200г · 30.00","54":"Сьомга · 100г · 60.00","55":"Скумбрія (половина рибини) · 1/4 · 45.00","56":"Лимон до риби · 10.00 · Уточнити в закладі","57":"Кетчуп · 100г · 12.00","58":"Сметана · 100г · 20.00","59":"Майонез · 100г · 20.00","60":"Ткемалі · 100г · 20.00","61":"Гранатовий · 50г · 20.00","62":"Гірчиця · 30г · 10.00","63":"Хрін · 30г · 10.00","64":"Морозиво з топінгом (в асортименті) · 150г · 30.00","65":"Морозиво з фруктами (морозиво, фрукти, вершки) · 200г · 40.00","66":"«Солодкий негр» (морозиво, банан, рідкий шоколад) · 150г · 40.00","67":"Асорті фруктове (яблуко, банан, ківі, апельсин) · 4 шт · 80.00","68":"Млинці з сиром · 2 шт · 40.00","69":"Млинці з м'ясом · 2 шт · 50.00","70":"Хачапурі з бринзою · 1 шт · 25.00"}

def order_details(data):
    mode = data.get("mode", "menu")
    cutlery = data.get("cutlery", 0)
    if mode not in ("callback", "onsite", "menu", "pickup") or type(cutlery) is not int or not 0 <= cutlery <= 99:
        raise ValueError("invalid order")
    result = {"mode": mode, "cutlery": cutlery, "items": []}
    if mode in ("callback", "onsite"):
        return result
    items = data.get("items", [])
    if (mode == "pickup" and not items) or not isinstance(items, list) or len(items) > 40:
        raise ValueError("invalid items")
    seen = set()
    for entry in items:
        if not isinstance(entry, dict):
            raise ValueError("invalid entry")
        idx, qty = entry.get("id"), entry.get("qty")
        if type(idx) is not int or str(idx) not in DISHES or idx in seen or type(qty) is not int or not 1 <= qty <= 99:
            raise ValueError("invalid selection")
        seen.add(idx)
        result["items"].append({"id":idx, "name":DISHES[str(idx)], "qty":qty})
    return result

def order_message(order):
    text = "\nКомплектів приборів: %d" % order["cutlery"]
    if order["mode"] == "onsite":
        return text + "\nГість обере страви в закладі."
    if order["mode"] == "callback":
        return text + "\n☎ Передзвоніть гостю, щоб узгодити страви телефоном. Кошик не передано."
    if not order["items"]:
        return text + "\nБез попереднього вибору страв."
    return text + "\nСтрави:\n" + "\n".join("%d × %s" % (i["qty"], html.escape(i["name"])) for i in order["items"])

def save_booking(rec):
    try:
        with log_lock, open(BOOKINGS_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as exc:
        print("save error:", exc)


def read_bookings(limit=100):
    if not os.path.exists(BOOKINGS_FILE):
        return []
    with open(BOOKINGS_FILE, encoding="utf-8") as fh:
        rows = [json.loads(x) for x in fh if x.strip()]
    return rows[-limit:][::-1]


def date_ok(date, time_):
    try:
        when = datetime.datetime.strptime(date + " " + time_, "%Y-%m-%d %H:%M")
    except ValueError:
        return False
    now = datetime.datetime.now()
    if when < now + datetime.timedelta(minutes=MIN_ADVANCE_MINUTES):
        return False
    return when <= now + datetime.timedelta(days=MAX_DAYS_AHEAD)


def send_telegram(text):
    url = "https://api.telegram.org/bot%s/sendMessage" % BOT_TOKEN
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status == 200


class Handler(BaseHTTPRequestHandler):
    server_version = "Booking"
    sys_version = ""

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.client_address[0], fmt % args))

    def client_ip(self):
        if TRUST_PROXY:
            fwd = self.headers.get("X-Forwarded-For", "")
            if fwd:
                return fwd.split(",")[0].strip()
        return self.client_address[0]

    def cors_origin(self):
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if origin and origin in ALLOWED_ORIGINS:
            return origin
        return ""

    def reply(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, {"ok": True})
        if self.path.split("?")[0] == "/api/bookings":
            auth = self.headers.get("Authorization", "")
            if not ADMIN_TOKEN or not hmac.compare_digest(auth, "Bearer " + ADMIN_TOKEN):
                return self.reply(401, {"ok": False, "error": "unauthorized"})
            return self.reply(200, {"ok": True, "bookings": read_bookings()})
        self.reply(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        if self.path != "/api/booking":
            return self.reply(404, {"ok": False, "error": "not_found"})
        if ALLOWED_ORIGINS and not self.cors_origin():
            return self.reply(403, {"ok": False, "error": "origin_not_allowed"})
        if rate_limited(self.client_ip()):
            return self.reply(429, {"ok": False, "error": "too_many_requests"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return self.reply(413, {"ok": False, "error": "bad_size"})
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError
        except Exception:
            return self.reply(400, {"ok": False, "error": "bad_json"})

        # Honeypot: real users never fill this hidden field. Pretend success to bots.
        if data.get("website"):
            return self.reply(200, {"ok": True})

        name = clean(data.get("name"), 80)
        phone = clean(data.get("phone"), 20)
        date = clean(data.get("date"), 10)
        time_ = clean(data.get("time"), 5)
        try:
            guests = int(clean(data.get("guests"), 3) or 2)
        except ValueError:
            guests = 0
        try:
            order = order_details(data)
        except ValueError:
            return self.reply(422, {"ok": False, "error": "invalid_order"})
        comment = clean(data.get("comment"), 300)
        pickup = order["mode"] == "pickup"
        if pickup:
            guests = None
        if (not pickup and not 1 <= guests <= MAX_GUESTS) or not date_ok(date, time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not name or not PHONE_RE.match(phone) or not DATE_RE.match(date) or not TIME_RE.match(time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not BOT_TOKEN or not CHAT_ID:
            return self.reply(500, {"ok": False, "error": "server_not_configured"})

        title = "Самовивіз · без бронювання столика" if pickup else "Нове бронювання столика"
        text = f"<b>{title}</b>\n{html.escape(SITE_NAME)}\n\nІм'я: {html.escape(name)}\nТелефон: {html.escape(phone)}\n"
        if pickup:
            text += f"Дата отримання: {date}\nЧас отримання: {time_}\n"
        else:
            text += f"Дата: {date}\nЧас: {time_}\nГостей: {guests}\n"
        text += "Коментар: " + html.escape(comment or "-")
        text += order_message(order)
        if len(text) > 4000:
            return self.reply(422, {"ok": False, "error": "order_too_long"})
        save_booking({"order": order, "created": datetime.datetime.now().isoformat(timespec="seconds"), "name": name, "phone": phone, "date": date, "time": time_, "guests": guests, "comment": comment, "ip": self.client_ip()})
        try:
            send_telegram(text)
        except Exception as exc:
            print("telegram error:", exc)
            return self.reply(502, {"ok": False, "error": "telegram_failed"})
        self.reply(200, {"ok": True})


if __name__ == "__main__":
    print("Booking backend on port %d" % PORT)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
