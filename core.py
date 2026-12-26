"""Радар. Облачная версия, Python 3.12+, без внешних пакетов."""

import os
import zlib
import html
import json
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen, HTTPRedirectHandler

SOURCES = {
    "Freelancehunt": "https://freelancehunt.com/projects.rss",
    "Хабр Карьера": "https://career.habr.com/vacancies/rss",
    "FL.ru": "https://www.fl.ru/rss/all.xml",
}
LEGACY = [
    (
        "Видеомонтаж",
        "видеомонтаж, монтаж видео, монтажёр, видеоредактор, reels, shorts, davinci, premiere pro, видеоролик",
    ),
    ("Дизайн", "дизайн, логотип, figma, иллюстратор, photoshop"),
    (
        "Программирование",
        "разработ, программист, python, javascript, developer, backend, frontend",
    ),
    ("Фото", "фотограф, фотосъем, ретуш"),
    ("Тексты", "копирайт, рерайт, редактор текст, написание статей"),
    ("SMM", "smm, контент-менеджер, ведение соц, продвижение в соц"),
    ("Озвучка", "озвуч, диктор, закадровый голос"),
]
from catalog import (
    TOPICS,
    GROUPS,
    EXTRA,
    PROJECTS,
    INTERVAL,
    RUSSIA,
    json_feed,
    russian_feed,
)
from html import escape as esc

SOURCES.update(EXTRA)


from settings import accept, order, LANGS, KINDS, RATES, facts, rub
from owner import owner
from settings import CURRENCIES, amount

BANNER = Path(__file__).with_name("banner.png")


def payload(args):
    if not isinstance(args.get("photo"), Path):
        return json.dumps(args).encode(), "application/json"
    import secrets

    boundary = secrets.token_hex(16)
    data = bytearray()
    for k, v in args.items():
        data.extend(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"'.encode()
        )
        if k == "photo":
            data.extend(b'; filename="radar.png"\r\nContent-Type: image/png\r\n\r\n')
            data.extend(v.read_bytes())
        else:
            data.extend(b"\r\n\r\n")
            data.extend(
                (
                    v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
                ).encode()
            )
        data.extend(b"\r\n")
    data.extend(f"--{boundary}--\r\n".encode())
    return bytes(data), "multipart/form-data; boundary=" + boundary


def now():
    return int(time.time())


def clean(text):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", text or "")).split())


def parse(source, raw):
    if len(raw) > 8_000_000:
        raise ValueError("Размер")
    if source == RUSSIA:
        return russian_feed(raw, clean)
    if source in ("Jobicy", "Arbeitnow"):
        return json_feed(source, raw, clean)
    if len(raw) > 3_000_000 or b"<!DOCTYPE" in raw.upper() or b"\0" in raw:
        raise ValueError("XML")
    result = []
    for item in ET.fromstring(raw).findall("./channel/item"):

        def field(name):
            return clean(item.findtext(name))

        url = field("link")
        u = urlsplit(url)
        domain = urlsplit(SOURCES[source]).hostname
        if (
            u.scheme != "https"
            or u.netloc not in {domain, domain.removeprefix("www.")}
            or len(url) > 900
        ):
            continue
        title = field("title")[:240]
        if not title:
            continue
        try:
            stamp = int(parsedate_to_datetime(field("pubDate")).timestamp())
        except (ValueError, TypeError, OverflowError):
            stamp = now()
        tags = ", ".join(clean(x.text) for x in item.findall("category"))
        details = " · ".join(x for x in [field("author"), tags] if x)
        if len(details) > 145:
            details = details[:142] + "…"
        desc = (details + "\n" + field("description")).strip()[:2000]
        if 0 < stamp < 4102444800:
            result.append((url, source, stamp, title, desc))
    if not result:
        raise ValueError("RSS")
    return result


def fetch(source):
    try:
        with urlopen(SOURCES[source], timeout=40 if source == RUSSIA else 15) as r:
            return parse(source, r.read(8_000_001)), "OK"
    except HTTPError as exc:
        return [], "HTTP " + str(exc.code)
    except Exception as exc:
        return [], type(exc).__name__


def norm(s):
    return s.lower().replace("ё", "е")


def match(row, query):
    text = norm(row[3] + " " + row[4])
    return any(t.strip() and t.strip() in text for t in norm(query).split(","))


class TelegramError(Exception):
    def __init__(self, code, delay=30):
        self.code, self.delay = code, delay
        super().__init__("Telegram " + str(code))


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def client(token):
    from urllib.request import build_opener

    opener = build_opener(SafeRedirect)

    def call(method, **args):
        try:
            body, mime = payload(args)
            request = Request(
                "https://api.telegram.org/bot" + token + "/" + method,
                data=body,
                headers={"Content-Type": mime},
            )
            with opener.open(request, timeout=30) as res:
                obj = json.load(res)
        except HTTPError as err:
            try:
                error = json.load(err)
                if "message is not modified" in error.get("description", ""):
                    return True
                delay = error.get("parameters", {}).get("retry_after", 30)
            except Exception:
                delay = 30
            raise TelegramError(err.code, delay) from None
        except Exception:
            raise TelegramError(0) from None
        if not obj.get("ok"):
            raise TelegramError(obj.get("error_code", 0))
        return obj["result"]

    return call


def btn(label, action):
    return {"text": label, "callback_data": action}


MENU = [
    [btn("Лента", "all:0"), btn("🔎 Поиск", "search")],
    [btn("🎯 Специальности · 30", "topics")],
    [btn("Мои совпадения", "mine:0"), btn("⭐ Избранное", "fav:0")],
    [btn("Фильтры", "filters"), btn("Площадки", "status")],
    [btn("🔔 Подписки", "subs"), btn("Кабинет", "account")],
]
HOME = [btn("‹ В меню", "home")]


class Radar:
    def __init__(self, path, api):
        self.api = api
        self.started = now()
        self.backup_label = "ещё не создана"
        self.maintenance = lambda: None
        self.db = sqlite3.connect(path)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY AUTOINCREMENT,url TEXT UNIQUE,source TEXT,stamp INTEGER,title TEXT,body TEXT);
        CREATE TABLE IF NOT EXISTS state(source TEXT PRIMARY KEY,lastgood INTEGER,status TEXT);
        CREATE TABLE IF NOT EXISTS users(chat INTEGER PRIMARY KEY,enabled INTEGER DEFAULT 1,mode TEXT DEFAULT '',query TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS subs(id INTEGER PRIMARY KEY AUTOINCREMENT,chat INTEGER,q TEXT,UNIQUE(chat,q));
        CREATE TABLE IF NOT EXISTS fav(chat INTEGER,job INTEGER,PRIMARY KEY(chat,job));
        CREATE TABLE IF NOT EXISTS queue(chat INTEGER,job INTEGER,due INTEGER DEFAULT 0,PRIMARY KEY(chat,job));
        CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v INTEGER);
        """)
        self.sql = self.db.execute
        self.edit = None
        self.photo = False
        self.file_id = None
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS prefs(chat INTEGER PRIMARY KEY, lang TEXT DEFAULT 'any',kind TEXT DEFAULT 'all',job INTEGER DEFAULT 0,task INTEGER DEFAULT 0,unknown INTEGER DEFAULT 0,priority INTEGER DEFAULT 1,rate INTEGER DEFAULT 0,sent INTEGER DEFAULT 0,opened INTEGER DEFAULT 0,searches INTEGER DEFAULT 0,currency TEXT DEFAULT 'RUB');
        CREATE TABLE IF NOT EXISTS muted(chat INTEGER,name TEXT,PRIMARY KEY(chat,name));
        CREATE TABLE IF NOT EXISTS schedule(source TEXT PRIMARY KEY,due INTEGER);
        CREATE INDEX IF NOT EXISTS recent ON jobs(stamp DESC,id DESC);
        """)
        with self.db:
            for i, (_, previous) in enumerate(LEGACY):
                if previous != TOPICS[i][1]:
                    self.sql(
                        "UPDATE OR IGNORE subs SET q=? WHERE q=?",
                        (TOPICS[i][1], previous),
                    )
                    self.sql("DELETE FROM subs WHERE q=?", (previous,))

    def meta(self, k):
        x = self.sql("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return x[0] if x else 0

    def pref(self, c):
        self.sql("INSERT OR IGNORE INTO prefs(chat) VALUES(?)", (c,))
        values = self.sql(
            "SELECT lang,kind,job,task,unknown,priority,rate,sent,opened,searches,currency FROM prefs WHERE chat=?",
            (c,),
        ).fetchone()
        return dict(
            zip(
                "lang kind job task unknown priority rate sent opened searches currency".split(),
                values,
            )
        )

    def listing(self, c, query="", only_matches=False):
        muted = self.muted(c)
        p = self.pref(c)
        subs = (
            [x[0] for x in self.sql("SELECT q FROM subs WHERE chat=?", (c,))]
            if only_matches
            else []
        )
        rows = [
            r
            for r in self.sql(
                "SELECT url,source,stamp,title,body,id FROM jobs WHERE stamp>=? ORDER BY stamp DESC,id DESC",
                (now() - 604800,),
            )
            if r[1] not in muted
            and accept(r, p)
            and (not query or match(r, query))
            and (not only_matches or any(match(r, q) for q in subs))
        ]
        if p["priority"]:
            rows.sort(key=order)
        return rows

    def home(self, c):
        count = len(self.listing(c))
        active = self.sql("SELECT COUNT(*) FROM subs WHERE chat=?", (c,)).fetchone()[0]
        title = f"В ленте   <b>{count}</b>    ·    Подписки   <b>{active}</b>"
        if not count:
            title = "Лента пуста. Проверь фильтры и состояние площадок."
        caption = (
            title + "\n\nВыбери профессию для уведомлений или напиши в чат, что ищешь."
        )
        keys = MENU + ([[btn("🛠 Администратор", "admin")]] if c == owner() else [])
        if not self.photo and BANNER.exists():
            try:
                result = self.api(
                    "sendPhoto",
                    chat_id=c,
                    photo=self.file_id or BANNER,
                    caption=caption,
                    parse_mode="HTML",
                    reply_markup={"inline_keyboard": keys},
                )
                if result and result.get("photo"):
                    self.file_id = result["photo"][-1]["file_id"]
                return
            except TelegramError as e:
                if e.code != 400:
                    raise
                self.file_id = None
        return self.say(
            c,
            ("" if self.photo else "📡 <b>РАДАР</b>   /   Работа и фриланс\n\n")
            + caption,
            keys,
        )

    def topics(self, c):
        active = {r[0] for r in self.sql("SELECT q FROM subs WHERE chat=?", (c,))}
        choices = []
        for j, (label, q) in enumerate(TOPICS):
            on = q in active
            choices.append(
                btn(
                    ("✓ " if on else "") + label,
                    ("offtopic:" if on else "topic:") + str(j),
                )
            )
        keys = [choices[j : j + 2] for j in range(0, len(choices), 2)]
        keys += [[btn("＋ Свои слова", "custom"), btn("Совпадения", "mine:0")], HOME]
        n = sum(q in active for _, q in TOPICS)
        enabled = self.sql("SELECT enabled FROM users WHERE chat=?", (c,)).fetchone()[0]
        return self.say(
            c,
            f"<b>Специальности</b>   ·   {n} из 30\n\nНажми на профессию для подписки. Повторное нажатие снимает галочку. Изменения сохраняются сразу."
            + (
                ""
                if enabled
                else "\n\n🔕 Уведомления приостановлены. Чтобы включить, открой «Подписки»."
            ),
            keys,
        )

    def filters(self, c):
        p = self.pref(c)

        def mark(ok, s):
            return ("✓ " if ok else "") + s

        def minimum(k):
            if not p[k]:
                return "без лимита"
            return rub(p[k]) if k == "job" else f"{p[k]} {p['currency']}"

        keys = [[btn(mark(p["kind"] == k, v), "kind:" + k) for k, v in KINDS.items()]]
        languages = [
            btn(mark(p["lang"] == k, v), "lang:" + k) for k, v in LANGS.items()
        ]
        keys.extend([languages[:2], languages[2:]])
        keys += [
            [btn("Бюджет заказа • " + minimum("task"), "amount:task")],
            [
                btn(mark(p["currency"] == cur, cur), "currency:" + cur)
                for cur in CURRENCIES
            ],
            [btn("Зарплата • " + minimum("job"), "amount:job")],
            [btn(mark(p["unknown"], "Без суммы или в другой валюте"), "unknown")],
            [btn(mark(p["priority"], "Сначала российские площадки"), "priority")],
            [btn("Площадки", "status"), btn("Сбросить", "reset")],
            [btn(f"Показать результаты · {len(self.listing(c))}", "all:0")],
            HOME,
        ]
        return self.say(
            c,
            "<b>Фильтры</b>\n\nПрименяются к поиску, ленте и уведомлениям. Сначала выбери валюту заказа, затем минимум. Смена валюты сбросит бюджет. Зарплата — в рублях.\n\n<i>Язык и оплата определяются по тексту. Валюты не пересчитываются.</i>",
            keys,
        )

    def account(self, c):
        p = self.pref(c)

        def count(table):
            return self.sql(
                "SELECT count(*) FROM " + table + " WHERE chat=?", (c,)
            ).fetchone()[0]

        enabled = self.sql("SELECT enabled FROM users WHERE chat=?", (c,)).fetchone()[0]
        freq = RATES[p["rate"]] if enabled else "Пауза"
        text = f"<b>Личный кабинет</b>\n\nПодписок   <b>{count('subs')}</b>     Избранное   <b>{count('fav')}</b>\nСовпадений за 7 дней   <b>{len(self.listing(c,only_matches=True))}</b>\n\nПросмотров карточек   {p['opened']}\nПоисковых запросов   {p['searches']}\nОтправлено оповещений   {p['sent']}\n<i>Счётчики ведутся с обновления 2.1</i>\n\nУведомления   ·   {freq}\nТвой ID   <code>{c}</code>"
        return self.say(
            c,
            text,
            [
                [btn("Мои совпадения", "mine:0")],
                [btn("Уведомления", "rates"), btn("Подписки", "subs")],
                [btn("Удалить мои данные", "delete")],
                HOME,
            ],
        )

    def rates(self, c):
        p = self.pref(c)
        enabled = self.sql("SELECT enabled FROM users WHERE chat=?", (c,)).fetchone()[0]
        options = [
            btn(("✓ " if enabled and p["rate"] == n else "") + v, "rate:" + str(n))
            for n, v in RATES.items()
        ]
        options.append(btn("Пауза" if enabled else "✓ Пауза", "pause"))
        return self.say(
            c,
            "<b>Частота уведомлений</b>\n\n«Сразу» — отдельная карточка после проверки площадки. По расписанию — одна подборка за выбранный интервал, если появились совпадения. Отсчёт идёт от первого совпадения.\n\nВыбор интервала возобновит уведомления.",
            [options[j : j + 2] for j in range(0, len(options), 2)] + [HOME],
        )

    def panel(self, c, a):
        if not c or c != owner():
            return self.say(
                c,
                "Панель доступна только владельцу. Введи /id, чтобы узнать свой Telegram ID.",
            )
        if a in ("adminstop", "adminstart"):
            self.sql("REPLACE INTO meta VALUES('hold',?)", (int(a == "adminstop"),))
        hold = self.meta("hold")
        n = self.sql("SELECT count(*) FROM users").fetchone()[0]
        sub = self.sql(
            "SELECT count(DISTINCT chat) FROM users JOIN subs USING(chat) WHERE enabled=1"
        ).fetchone()[0]
        sent, views, queries = self.sql(
            "SELECT coalesce(sum(sent),0),coalesce(sum(opened),0),coalesce(sum(searches),0) FROM prefs"
        ).fetchone()
        queued = self.sql("SELECT count(*) FROM queue").fetchone()[0]
        counts = dict(
            self.sql(
                "SELECT source,count(*) FROM jobs WHERE stamp>=? GROUP BY source",
                (now() - 604800,),
            )
        )
        state = dict(self.sql("SELECT source,status FROM state"))
        lines = [
            ("🟢 " if state.get(s) == "OK" else "⚪ ")
            + s
            + "  ·  "
            + str(counts.get(s, 0))
            for s in SOURCES
        ]
        body = (
            f"<b>Управление Радаром</b>\n\nПользователей   {n}    ·    С подписками   {sub}\nКарточек просмотрено   {views}\nЗапросов   {queries}    ·    Оповещений   {sent}\nВ очереди   {queued}\n\n<b>Объявления за 7 дней</b>\n"
            + "\n".join(lines)
            + "\n\nРассылка   ·   "
            + ("на паузе" if hold else "активна")
        )
        return self.say(
            c,
            body,
            [
                [btn("Обновить статистику", "admin")],
                [
                    (
                        btn("Возобновить рассылку", "adminstart")
                        if hold
                        else btn("Пауза для всех", "adminstop")
                    )
                ],
                HOME,
            ],
        )

    def muted(self, c):
        return {r[0] for r in self.sql("SELECT name FROM muted WHERE chat=?", (c,))}

    def ingest(self, source, rows, status):
        with self.db:
            old = self.sql(
                "SELECT lastgood FROM state WHERE source=?", (source,)
            ).fetchone()
            prev = old[0] if old else 0
            self.sql(
                "REPLACE INTO state VALUES(?,?,?)",
                (source, now() if rows else prev, status),
            )
            subs = self.sql(
                "SELECT chat,q FROM subs JOIN users USING(chat) WHERE enabled=1 AND chat NOT IN (SELECT chat FROM muted WHERE name=?)",
                (source,),
            ).fetchall()
            prefs = {c: self.pref(c) for c, _ in subs}
            for row in rows:
                if row[2] < now() - 7 * 86400:
                    continue
                cur = self.sql(
                    "INSERT OR IGNORE INTO jobs(url,source,stamp,title,body) VALUES(?,?,?,?,?)",
                    row,
                )
                if not cur.rowcount or not prev or row[2] < now() - 86400:
                    continue
                if source == RUSSIA and not any(
                    row[4].startswith(
                        "Создано "
                        + time.strftime("%d.%m.%Y", time.localtime(now() - d))
                    )
                    for d in (0, 86400)
                ):
                    continue
                for chat, q in subs:
                    if match(row, q) and accept(row, prefs[chat]):
                        period = prefs[chat]["rate"]
                        due = 0
                        if period:
                            due = (
                                self.sql(
                                    "SELECT min(due) FROM queue WHERE chat=?", (chat,)
                                ).fetchone()[0]
                                or now() + period
                            )
                        self.sql(
                            "INSERT OR IGNORE INTO queue(chat,job,due) VALUES(?,?,?)",
                            (chat, cur.lastrowid, due),
                        )
            self.sql(
                "DELETE FROM queue WHERE job IN (SELECT id FROM jobs WHERE stamp<?)",
                (now() - 3 * 86400,),
            )
            self.sql(
                "DELETE FROM jobs WHERE stamp<? AND id NOT IN (SELECT job FROM fav)",
                (now() - 7 * 86400,),
            )

    def say(self, c, text, keys=None):
        args = dict(
            chat_id=c,
            text=text,
            parse_mode="HTML",
            link_preview_options={"is_disabled": True},
            reply_markup={"inline_keyboard": keys or [HOME]},
        )
        if self.edit:
            try:
                if self.photo and len(text.encode("utf-16-le")) <= 2048:
                    return self.api(
                        "editMessageCaption",
                        message_id=self.edit,
                        chat_id=c,
                        caption=text,
                        parse_mode="HTML",
                        reply_markup=args["reply_markup"],
                    )
                if not self.photo:
                    return self.api("editMessageText", message_id=self.edit, **args)
            except TelegramError as e:
                if e.code != 400:
                    raise
        self.api("sendMessage", **args)

    def card(self, c, row, extra=None, heading="", back=""):
        url, source, stamp, title, body, j = row
        self.pref(c)
        if "Новое совпадение" not in heading:
            self.sql("UPDATE prefs SET opened=opened+1 WHERE chat=?", (c,))
        saved = self.sql("SELECT 1 FROM fav WHERE chat=? AND job=?", (c, j)).fetchone()
        action = ("un:" if saved else "save:") + str(j) + ("|" + back if back else "")
        keys = [
            [
                {"text": "Открыть ↗", "url": url},
                btn("★ Убрать" if saved else "☆ Сохранить", action),
            ]
        ]
        date = time.strftime("%d.%m · %H:%M", time.localtime(stamp))
        kind = "🟢 Заказ" if source in PROJECTS else "🔹 Вакансия"
        text = heading + f"{kind}  ·  <b>{esc(source)}</b>\n\n<b>{esc(title)}</b>"
        pay, unit = amount(source, title, body)
        if pay:
            text += (
                "\n<b>"
                + (rub(pay) if unit == "RUB" else f"{pay} {unit}")
                + "</b>  ·  сумма в объявлении"
            )
        if body:
            excerpt = (
                body
                if len(body) <= 370
                else body[:370].rsplit(" ", 1)[0].rstrip(".,") + "…"
            )
            text += "\n\n" + esc(excerpt)
        verb = "Обновлено" if source == RUSSIA else "Опубликовано"
        self.say(c, text + f"\n\n<i>{verb} {date}</i>", keys + (extra or []) + [HOME])

    def results(self, c, mode, n):
        q = self.sql("SELECT query FROM users WHERE chat=?", (c,)).fetchone()[0]
        if mode == "fav":
            rows = self.sql(
                "SELECT url,source,stamp,title,body,id FROM jobs JOIN fav ON job=id WHERE chat=? ORDER BY stamp DESC,id DESC",
                (c,),
            ).fetchall()
        else:
            rows = self.listing(c, q if mode == "find" else "", mode == "mine")
        pretty = {s: n for n, s in TOPICS}.get(q, q)
        label = {
            "fav": "⭐ Избранное",
            "all": "Лента",
            "mine": "Мои совпадения",
            "find": "🔎 " + esc(pretty),
        }[mode]
        tag = str(zlib.crc32(q.encode())) if mode == "find" else ""
        suffix = ":" + tag if tag else ""
        extra = (
            [[btn("🔔 Подписаться на запрос", "follow" + suffix)]]
            if mode == "find" and q
            else []
        )
        if not rows:
            note = (
                "Нажми «Сохранить» в карточке понравившегося предложения."
                if mode == "fav"
                else "Пока совпадений нет. Проверь выбранные площадки или попробуй другую фразу."
            )
            return self.say(c, f"<b>{label}</b>\n\n{note}", extra + MENU)
        n = min(max(0, n), len(rows) - 1)
        nav = []
        if n:
            nav.append(btn("‹ Назад", mode + ":" + str(n - 1) + suffix))
        if n + 1 < len(rows):
            nav.append(btn("Далее ›", mode + ":" + str(n + 1) + suffix))
        if nav:
            extra.insert(0, nav)
        self.card(
            c,
            rows[n],
            extra,
            f"<b>{label}</b>   ·   {n+1} из {len(rows)}\n\n",
            f"{mode}:{n}",
        )

    def add(self, c, q):
        if self.sql("SELECT COUNT(*) FROM subs WHERE chat=?", (c,)).fetchone()[0] >= 45:
            return self.say(c, "Уже 45 подписок. Сначала удали одну.")
        self.sql("INSERT OR IGNORE INTO subs(chat,q) VALUES(?,?)", (c, q))
        self.sql("UPDATE users SET enabled=1 WHERE chat=?", (c,))
        label = {s: n for n, s in TOPICS}.get(q, q)
        self.say(
            c,
            "🔔 <b>Подписка активна</b>\n\n"
            + esc(label)
            + "\nПришлю новые совпадения с выбранных площадок.",
            [[btn("＋ Ещё специальность", "topics")]] + MENU,
        )

    def handle(self, update):
        cb = update.get("callback_query", {})
        m = cb.get("message") or update.get("message", {})
        if cb:
            try:
                self.api("answerCallbackQuery", callback_query_id=cb["id"])
            except TelegramError:
                pass
        if m.get("chat", {}).get("type") != "private":
            return
        c = m["chat"]["id"]
        text = m.get("text", "").strip()
        a = cb.get("data") or {
            "/start": "home",
            "/account": "account",
            "/filters": "filters",
            "/admin": "admin",
            "/id": "id",
            "/notifications": "rates",
            "/menu": "home",
            "/stop": "pause",
            "/delete": "delete",
            "/jobs": "all:0",
            "/topics": "topics",
            "/sources": "status",
        }.get(text, "")
        self.edit = m.get("message_id") if cb else None
        self.photo = bool(cb and m.get("photo"))
        try:
            return self.route(c, a, text)
        finally:
            self.edit = None
            self.photo = False

    def route(self, c, a, text):
        self.sql("INSERT OR IGNORE INTO users(chat) VALUES(?)", (c,))
        mode, q = self.sql("SELECT mode,query FROM users WHERE chat=?", (c,)).fetchone()
        self.sql("UPDATE users SET mode='' WHERE chat=?", (c,))
        op, _, value = a.partition(":")
        val, _, back = value.partition("|")
        if op == "find":
            val, _, tag = val.partition(":")
            if tag and tag != str(zlib.crc32(q.encode())):
                return self.say(
                    c, "Запрос уже сменился. Отправь нужные слова ещё раз.", MENU
                )
        if op == "follow" and value != str(zlib.crc32(q.encode())):
            return self.say(c, "Этот поиск уже завершён. Напиши слова снова.", MENU)
        i = int(val) if val.isdigit() and len(val) < 16 else 0
        p = self.pref(c)
        if text == "/health" and not a:
            if c != owner():
                return self.say(c, "Проверка доступна владельцу.")
            lines = [
                f"<b>Радар · облако</b>",
                "Работает с "
                + time.strftime("%d.%m %H:%M", time.localtime(self.started)),
                "Время сервера " + time.strftime("%d.%m %H:%M"),
                "Последняя резервная копия " + self.backup_label,
            ]
            for name, stamp, status in self.sql("SELECT * FROM state ORDER BY source"):
                lines.append(
                    esc(name)
                    + " · "
                    + esc(status)
                    + " · "
                    + (
                        time.strftime("%d.%m %H:%M", time.localtime(stamp))
                        if stamp
                        else "—"
                    )
                )
            return self.say(c, "\n".join(lines))
        if a == "id":
            return self.say(c, f"Твой Telegram ID\n<code>{c}</code>")
        if a.startswith("admin"):
            return self.panel(c, a)
        if a == "account":
            return self.account(c)
        if a == "rates":
            return self.rates(c)
        if op == "rate" and i in RATES:
            self.sql("UPDATE prefs SET rate=? WHERE chat=?", (i, c))
            self.sql("UPDATE users SET enabled=1 WHERE chat=?", (c,))
            self.sql("UPDATE queue SET due=? WHERE chat=?", (now() + i, c))
            return self.rates(c)
        if a == "filters":
            return self.filters(c)
        if op in ("lang", "kind") and value in (LANGS if op == "lang" else KINDS):
            self.sql(f"UPDATE prefs SET {op}=? WHERE chat=?", (value, c))
            return self.filters(c)
        if a in ("priority", "unknown"):
            self.sql(f"UPDATE prefs SET {a}=1-{a} WHERE chat=?", (c,))
            return self.filters(c)
        if op == "currency" and value in CURRENCIES:
            if value != p["currency"]:
                self.sql("UPDATE prefs SET currency=?,task=0 WHERE chat=?", (value, c))
            return self.filters(c)
        if a == "reset":
            self.sql(
                "UPDATE prefs SET lang='any',kind='all',priority=1,unknown=0,task=0,job=0,currency='RUB' WHERE chat=?",
                (c,),
            )
            self.sql("DELETE FROM muted WHERE chat=?", (c,))
            return self.filters(c)
        if op == "amount" and value in ("job", "task"):
            self.sql("UPDATE users SET mode=? WHERE chat=?", (value, c))
            unit = p["currency"] if value == "task" else "RUB"
            choices = (
                [0, 1000, 3000, 5000, 10000, 20000]
                if value == "task"
                else [0, 30000, 50000, 80000, 100000, 150000]
            )
            if unit in ("USD", "EUR"):
                choices = [0, 20, 50, 100, 200, 500]
            keys = [
                btn(f"{v} {unit}" if v else "Любая", f"pay{value}:{v}") for v in choices
            ]
            return self.say(
                c,
                "<b>Минимальная оплата</b>\n\nВыбери сумму или напиши число в выбранной валюте. Ноль снимает ограничение.",
                [keys[j : j + 2] for j in range(0, len(keys), 2)]
                + [[btn("‹ Фильтры", "filters")]],
            )
        if not a and mode in ("job", "task"):
            value = "".join(text.split())
            if not re.fullmatch("[0-9]{1,9}", value):
                self.sql("UPDATE users SET mode=? WHERE chat=?", (mode, c))
                return self.say(
                    c,
                    "Введи сумму цифрами, например 5000.",
                    [[btn("Отмена", "filters")]],
                )
            i = int(value)
            op = "pay" + mode
        if op in ("payjob", "paytask") and i <= 999999999:
            self.sql(f"UPDATE prefs SET {op[3:]}=? WHERE chat=?", (i, c))
            return self.filters(c)
        if a == "delete":
            return self.say(
                c,
                "Удалить все твои настройки, подписки и избранное?",
                [[btn("Да, удалить", "erase")], HOME],
            )
        if a == "erase":
            for t in ["users", "queue", "fav", "subs", "muted", "prefs"]:
                self.sql("DELETE FROM " + t + " WHERE chat=?", (c,))
            return self.say(c, "Данные удалены. Для возврата отправь /start.")
        if a == "topics" or op == "group":
            return self.topics(c)
        if op in ("topic", "offtopic") and i < len(TOPICS):
            query = TOPICS[i][1]
            if op == "offtopic":
                self.sql("DELETE FROM subs WHERE chat=? AND q=?", (c, query))
            elif (
                self.sql("SELECT count(*) FROM subs WHERE chat=?", (c,)).fetchone()[0]
                < 45
            ):
                self.sql("INSERT OR IGNORE INTO subs(chat,q) VALUES(?,?)", (c, query))
            else:
                return self.say(
                    c,
                    "Лимит 45 подписок. Удали одну.",
                    [[btn("Подписки", "subs")], HOME],
                )
            return self.topics(c)
        if op == "preview" and i < len(TOPICS):
            self.sql("UPDATE users SET query=? WHERE chat=?", (TOPICS[i][1], c))
            return self.results(c, "find", 0)
        if a in ("search", "custom"):
            self.sql("UPDATE users SET mode=? WHERE chat=?", (a, c))
            return self.say(
                c,
                (
                    "<b>🔎 Что ищем?</b>"
                    if a == "search"
                    else "<b>🔔 На что подписаться?</b>"
                )
                + "\n\nНапиши одну или несколько фраз через запятую. Достаточно совпадения с одной.\n\n<code>видеомонтаж, reels, video editor</code>",
            )
        if op == "mute" and i < len(SOURCES):
            name = list(SOURCES)[i]
            muted = self.muted(c)
            if name in muted:
                self.sql("DELETE FROM muted WHERE chat=? AND name=?", (c, name))
            elif len(muted) < len(SOURCES) - 1:
                self.sql("INSERT INTO muted VALUES(?,?)", (c, name))
            else:
                return self.say(
                    c, "Оставь хотя бы одну площадку.", [[btn("К площадкам", "status")]]
                )
            a = "status"
        if a == "status":
            state = {s: (t, k) for s, t, k in self.sql("SELECT * FROM state")}
            lines = []
            keys = []
            muted = self.muted(c)
            for index, name in enumerate(SOURCES):
                t, k = state.get(name, (0, "загрузка…"))
                status = (
                    time.strftime("%d.%m %H:%M", time.localtime(t)) if k == "OK" else k
                )
                lines.append(("🟢 " if k == "OK" else "⚪ ") + name + " · " + status)
                keys.append(
                    btn(("○ " if name in muted else "✓ ") + name, "mute:" + str(index))
                )
            return self.say(
                c,
                "🌐 <b>Площадки</b>\n<i>Последняя проверка · время компьютера</i>\n\n"
                + "\n".join(lines)
                + "\n\nНажми на площадку, чтобы включить или убрать её из поиска и уведомлений. Галочка означает, что источник выбран.",
                [keys[j : j + 2] for j in range(0, len(keys), 2)] + [HOME],
            )
        if op in ("fav", "all", "find", "mine"):
            return self.results(c, op, i)
        if op in ("save", "un"):
            if op == "save":
                self.sql(
                    "INSERT OR IGNORE INTO fav SELECT ?,id FROM jobs WHERE id=?", (c, i)
                )
            else:
                self.sql("DELETE FROM fav WHERE chat=? AND job=?", (c, i))
            if re.fullmatch(r"(fav|all|find|mine):\d{1,8}", back):
                part, num = back.split(":")
                return self.results(c, part, int(num))
            row = self.sql(
                "SELECT url,source,stamp,title,body,id FROM jobs WHERE id=?", (i,)
            ).fetchone()
            if row:
                return self.card(
                    c, row, heading="⭐ Сохранено\n\n" if op == "save" else ""
                )
            return self.say(c, "Эта запись уже удалена из ленты.")
        if op == "follow" and q:
            return self.add(c, q)
        if op == "drop":
            self.sql("DELETE FROM subs WHERE chat=? AND id=?", (c, i))
            a = "subs"
        if a in ("pause", "resume"):
            self.sql("UPDATE users SET enabled=? WHERE chat=?", (int(a == "resume"), c))
            if a == "pause":
                self.sql("DELETE FROM queue WHERE chat=?", (c,))
            a = "subs"
        if a == "subs":
            enabled = self.sql(
                "SELECT enabled FROM users WHERE chat=?", (c,)
            ).fetchone()[0]
            rows = self.sql(
                "SELECT id,q FROM subs WHERE chat=? ORDER BY id", (c,)
            ).fetchall()
            names = {s: n for n, s in TOPICS}
            keys = [
                [btn("✕ " + names.get(s, s)[:45], "drop:" + str(j))] for j, s in rows
            ]
            keys += [
                [btn("＋ Добавить", "topics"), btn("Частота", "rates")],
                [
                    (
                        btn("⏸ Приостановить", "pause")
                        if enabled
                        else btn("▶ Возобновить", "resume")
                    )
                ],
                HOME,
            ]
            return self.say(
                c,
                ("<b>🔔 Оповещения включены</b>" if enabled else "<b>🔕 На паузе</b>")
                + (
                    f"\nПодписок · {len(rows)}\nНажми ✕ для удаления."
                    if rows
                    else "\nДобавь первую подписку."
                ),
                keys,
            )
        if not a and text and not text.startswith("/"):
            query = ", ".join(t.strip() for t in text.split(",") if t.strip())
            if not query or len(query) > 200:
                self.sql("UPDATE users SET mode=? WHERE chat=?", (mode, c))
                return self.say(c, "Введи от 1 до 200 символов.")
            if mode == "custom":
                return self.add(c, query)
            self.sql("UPDATE prefs SET searches=searches+1 WHERE chat=?", (c,))
            self.sql("UPDATE users SET query=? WHERE chat=?", (query, c))
            return self.results(c, "find", 0)
        return self.home(c)

    def deliver(self):
        if self.meta("hold"):
            return
        pending = self.sql(
            "SELECT chat,job FROM queue WHERE due<=? ORDER BY due,job LIMIT 1", (now(),)
        ).fetchone()
        if not pending:
            return
        c, j = pending
        with self.db:
            p = self.pref(c)
            muted = self.muted(c)
            subs = [
                s
                for s, in self.sql(
                    "SELECT q FROM subs JOIN users USING(chat) WHERE chat=? AND enabled=1",
                    (c,),
                )
            ]
            sql = "SELECT url,source,stamp,title,body,id FROM jobs JOIN queue ON job=id WHERE chat=? AND due<=?"
            rows = self.sql(
                sql + (" ORDER BY stamp DESC" if p["rate"] else " AND id=?"),
                (c, now()) if p["rate"] else (c, now(), j),
            ).fetchall()
            valid = [
                r
                for r in rows
                if r[1] not in muted and accept(r, p) and any(match(r, q) for q in subs)
            ]
            if p["priority"]:
                valid.sort(key=order)
            if valid:
                try:
                    if p["rate"]:
                        lines = [f"<b>🔔 Новых совпадений · {len(valid)}</b>"]
                        for r in valid[:6]:
                            lines.append(
                                f'• <a href="{esc(r[0])}">{esc(r[3][:90])}</a> · {esc(r[1])}'
                            )
                        self.say(
                            c,
                            "\n\n".join(lines),
                            [[btn("Все мои совпадения", "mine:0")], HOME],
                        )
                    else:
                        self.card(c, valid[0], heading="🔔 <b>Новое совпадение</b>\n\n")
                    self.sql("UPDATE prefs SET sent=sent+1 WHERE chat=?", (c,))
                except TelegramError as e:
                    if e.code == 403:
                        self.sql("UPDATE users SET enabled=0 WHERE chat=?", (c,))
                        self.sql("DELETE FROM queue WHERE chat=?", (c,))
                    elif e.code != 400:
                        self.sql(
                            "UPDATE queue SET due=? WHERE chat=? AND due<=?",
                            (now() + e.delay, c, now()),
                        )
                        return
            self.sql(
                "DELETE FROM queue WHERE chat=? AND job NOT IN (SELECT id FROM jobs)",
                (c,),
            )
            self.db.executemany(
                "DELETE FROM queue WHERE chat=? AND job=?", [(c, r[5]) for r in rows]
            )
            self.sql(
                "UPDATE queue SET due=? WHERE chat=? AND due<=?", (now() + 2, c, now())
            )

    def run(self, pool):
        offset = (self.sql("SELECT v FROM meta WHERE k='offset'").fetchone() or [0])[0]
        next_check = {k: v for k, v in self.sql("SELECT * FROM schedule")}
        tasks = {}
        while True:
            self.maintenance()
            for name in SOURCES:
                if name not in tasks and next_check.get(name, 0) <= now():
                    due = now() + INTERVAL.get(name, 300)
                    next_check[name] = due
                    with self.db:
                        self.sql("REPLACE INTO schedule VALUES(?,?)", (name, due))
                    tasks[name] = pool.submit(fetch, name)
            for s, f in list(tasks.items()):
                if f.done():
                    rows, status = f.result()
                    self.ingest(s, rows, status)
                    print(s, status, len(rows))
                    del tasks[s]
            try:
                self.deliver()
                busy = (
                    tasks
                    or self.sql(
                        "SELECT 1 FROM queue WHERE due<=?", (now() + 3,)
                    ).fetchone()
                )
                batch = self.api(
                    "getUpdates",
                    offset=offset,
                    timeout=2 if busy else 12,
                    limit=20,
                    allowed_updates=["message", "callback_query"],
                )
                for u in batch:
                    with self.db:
                        try:
                            self.handle(u)
                        except TelegramError as e:
                            if e.code not in (400, 403):
                                raise
                        offset = u["update_id"] + 1
                        self.sql("REPLACE INTO meta VALUES('offset',?)", (offset,))
            except TelegramError as e:
                if e.code in (401, 409, 404):
                    raise
                print("Telegram временно недоступен. Повтор через", e.delay, "сек.")
                time.sleep(e.delay)
