"""Радар 3.5. Управление в личном чате. SQL выполняет один поток."""

import time, os, json, sqlite3, secrets, re, hashlib
from pathlib import Path
from html import escape as e
from urllib.parse import urlsplit
from contextlib import closing
from datetime import datetime
import core as k


def owner():
    return k.owner()


DAY = 86400


def ts():
    return k.now()


def when(t):
    return time.strftime("%d.%m.%y %H:%M", time.localtime(t)) if t else "—"


def B(label, action):
    return {"text": label, "callback_data": "z:" + action}


def one(label, a):
    return [B(label, a)]


def link(s):
    try:
        p = urlsplit(s)
        return (
            not policy.banned(s)
            and len(s) <= 800
            and p.scheme == "https"
            and p.hostname
            and "." in p.hostname
            and not p.username
            and not re.search(r'[\s<>\\"]', s)
        )
    except ValueError:
        return False


TERMS = """<b>Радар · Условия использования 3.0</b>
{who}

1. Радар бесплатно ищет и группирует вакансии и разовые заказы по запросам и подпискам. Мы показываем сокращённые сведения из внешних источников и карточки, добавленные редакцией со ссылкой на оригинал. Сортировка, суммы и совпадения определяются автоматически и могут быть неточными.

2. Проверяй актуальность, условия и личность контрагента в первоисточнике. Появление в выдаче не означает проверку работодателя. Мы не гарантируем трудоустройство, оплату или безопасность сделки. Сервис не принимает деньги за отклик, не подписывает договоры за пользователей и не участвует в расчётах.

3. Не плати за доступ к вакансии, не передавай коды, данные карты и сканы документов неизвестным лицам. При подозрении на обман прекрати общение. Через /support можно передать ссылку и описание проблемы без лишних личных данных. Мы проверим информацию и при необходимости ограничим показ.

4. Не используй сервис для спама, обмана, нарушения чужих прав и массового копирования базы. При злоупотреблениях доступ может быть ограничен. Каждая сторона отвечает за свои действия по закону РФ. Эти условия не отменяют обязательных гарантий и законных прав пользователя.

5. Условия действуют с момента принятия кнопкой. Изменения существенных условий потребуют нового принятия. /stop приостанавливает уведомления о работе. /news управляет отдельной подпиской на новости. /delete прекращает использование и удаляет профиль после подтверждения."""
PRIV = """<b>Обработка данных · Радар 3.0</b>
{who}

Для работы поиска, уведомлений, поддержки и управления доступом используются Telegram ID, доступное имя @username, время активности и принятия условий, запросы, фильтры, подписки, просмотры, избранное, обращения и отметки отправок. До принятия условий для ответа на запрос и показа правил бот уже получает идентификатор, доступное имя и время обращения. Данные поступают через Telegram и хранятся в базе и резервных копиях на хостинге. К ним в пределах ролей имеют доступ владелец и уполномоченные сотрудники. Для отчётов используются счётчики. Переходы на внешние сайты регулируются их правилами.

Основание для необходимых операций — заключение по твоей инициативе и исполнение соглашения. Необязательные новости включаются отдельно в /news. Не отправляй документы, пароли, сведения о здоровье и данные других людей. Бот не отправляет профиль работодателям.

Профиль хранится на время использования, списки выдачи очищаются по истечении суток, обращения и журнал — по истечении 30 дней при очередной почасовой очистке. /delete удаляет профиль из рабочей базы. Копии обновляются отдельно, переписка в Telegram этим действием не удаляется. Для доступа, уточнения, прекращения обработки и удаления данных обратись к владельцу. Доступ защищается разграничением ролей и ограничениями доступа к файлам."""
NAMES = ["Пользователь", "Модератор", "Администратор", "Владелец"]
PUBLIC = {
    "rules",
    "privacy",
    "agree",
    "support",
    "ticket",
    "news",
    "opt",
    "ask",
    "safe",
}
MOD = {
    "main",
    "stats",
    "excel",
    "box",
    "read",
    "reply",
    "close",
    "jobs",
    "job",
    "add",
    "remove",
    "word",
    "unword",
    "dupes",
    "fill",
    "searchjob",
    "matchjob",
    "publish",
}
ADMIN = {
    "users",
    "finduser",
    "person",
    "ban",
    "casts",
    "compose",
    "aud",
    "pick",
    "preview",
    "send",
    "later",
    "cancel",
    "report",
    "button",
    "clearbutton",
}
ROOT = {
    "wipe",
    "role",
    "staff",
    "config",
    "set",
    "toggle",
    "sites",
    "site",
    "site35",
    "links35",
    "permit35",
    "force",
    "system",
    "log",
    "backup",
    "copy",
    "restore",
    "pause",
    "resetbanner",
    "maint",
    "faults",
}
CONFIG = {
    "interval": ("Проверка, мин (0 — авто)", 0, 1440),
    "size": ("Размер страницы", 1, 7),
    "limit": ("Уведомлений в сутки (0 — ∞)", 0, 100),
    "days": ("Хранение, дней", 1, 60),
    "welcome": ("Приветствие", 1, 350),
    "banner": ("Баннер", 0, 0),
    "who": ("ФИО и контакт владельца", 6, 200),
}
SW = {
    "exports": "Выгрузка",
    "feedback": "Новые обращения",
    "letters": "Отправка новостей",
    "tracking": "Учёт запросов ссылки",
}


def workbook(rows):
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    book = f'<workbook xmlns="{ns}" xmlns:r="{k.OFFICE_NS}"><sheets><sheet name="Радар" sheetId="1" r:id="rId1"/></sheets></workbook>'
    data = ""
    for i, (label, n) in enumerate(rows, 1):
        data += f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t>{k.xml23(label)}</t></is></c><c r="B{i}"><v>{int(n)}</v></c></row>'
    sh = f'<worksheet xmlns="{ns}"><cols><col min="1" max="1" width="64" customWidth="1"/><col min="2" max="2" width="16" customWidth="1"/></cols><sheetData>{data}</sheetData></worksheet>'
    root = "xl/workbook.xml"
    sheet = "xl/worksheets/sheet1.xml"
    return k.package23(
        root,
        {
            root: book,
            sheet: sh,
            "xl/_rels/workbook.xml.rels": k.rels23(
                [(1, "worksheet", "worksheets/sheet1.xml")]
            ),
        },
        {
            root: k.MIME23["xlsx"] + ".main+xml",
            sheet: "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
        },
    )


import safety

PUBLIC.update(safety.PUBLIC31)
MOD.update(safety.MOD31)
ADMIN.update(safety.ADMIN31)


import donations
import geo
import policy35 as policy

PUBLIC.update(donations.PUBLIC)
ROOT.update(donations.OWNER)


class Desk(safety.Safety, donations.Donations):
    def initdesk(self, path):
        self.path = Path(path)
        self.flow = {}
        self.force = set()
        self.pending = ""
        self.lastclean = 0
        self.cpu = (time.monotonic(), time.process_time())
        self.db.executescript("""
  CREATE TABLE IF NOT EXISTS config(name TEXT PRIMARY KEY,val TEXT);
  CREATE TABLE IF NOT EXISTS people(chat INTEGER PRIMARY KEY,username TEXT DEFAULT '',joined INTEGER DEFAULT 0,active INTEGER DEFAULT 0,role INTEGER DEFAULT 0,ban INTEGER DEFAULT 0,blocked INTEGER DEFAULT 0,terms TEXT DEFAULT '',accepted INTEGER DEFAULT 0,news INTEGER DEFAULT 0,day TEXT DEFAULT '',sent INTEGER DEFAULT 0);
  INSERT OR IGNORE INTO people(chat) SELECT chat FROM users;
  CREATE TABLE IF NOT EXISTS identity30(chat INTEGER PRIMARY KEY,tag TEXT);
  INSERT OR IGNORE INTO identity30 SELECT chat,hex(randomblob(16)) FROM people;
  CREATE TABLE IF NOT EXISTS audit(at INTEGER,chat INTEGER,event TEXT);
  CREATE TABLE IF NOT EXISTS faults(at INTEGER,msg TEXT);
  CREATE TABLE IF NOT EXISTS tickets(id INTEGER PRIMARY KEY AUTOINCREMENT,chat INTEGER,at INTEGER,kind TEXT,msg TEXT,closed INTEGER DEFAULT 0);
  CREATE TABLE IF NOT EXISTS counters(day TEXT,kind TEXT,label TEXT,n INTEGER,PRIMARY KEY(day,kind,label));
  CREATE TABLE IF NOT EXISTS banned(id INTEGER PRIMARY KEY,word TEXT UNIQUE);
  CREATE TABLE IF NOT EXISTS removed(url TEXT PRIMARY KEY);
  CREATE TABLE IF NOT EXISTS casts(id INTEGER PRIMARY KEY AUTOINCREMENT,chat INTEGER,body TEXT,photo TEXT,label TEXT,url TEXT,topic INTEGER,due INTEGER,status TEXT);
  CREATE TABLE IF NOT EXISTS targets(cid INTEGER,chat INTEGER,state TEXT,due INTEGER,PRIMARY KEY(cid,chat));
  CREATE INDEX IF NOT EXISTS outbox ON targets(state,due);
  CREATE TABLE IF NOT EXISTS received(source TEXT PRIMARY KEY,at INTEGER,n INTEGER);
  """)
        self.db.create_function("lower_ru", 1, lambda s: (s or "").casefold())
        self.words = [w for w, in self.sql("select word from banned")]
        self.drafts = {}
        self.flowquery = {}
        self.init31()
        self.db.executescript(donations.SCHEMA)
        self.db.executescript(geo.SCHEMA)

    def scalar(self, q, *args, default=0):
        r = self.sql(q, args).fetchone()
        return r[0] if r else default

    def cfg(self, key, d=""):
        return self.scalar("select val from config where name=?", key, default=d)

    def put(self, key, v):
        self.sql("replace into config values(?,?)", (key, str(v)))

    def lvl(self, c):
        return (
            3
            if c and c == owner()
            else self.scalar("select role from people where chat=?", c)
        )

    def audit(self, c, msg):
        self.sql("insert into audit values(?,?,?)", (ts(), c, msg))

    def version(self):
        return (
            "3.0-"
            + hashlib.sha256((TERMS + PRIV + self.cfg("who")).encode()).hexdigest()[:12]
        )

    def accepted(self, c):
        return bool(
            self.cfg("who")
            and self.scalar(
                "select accepted from people where chat=? and terms=?",
                c,
                self.version(),
            )
        )

    def blocked(self, c):
        return self.scalar("select ban from people where chat=?", c) > ts()

    def fault(self, msg):
        last = self.scalar("select max(at) from faults where msg=?", msg) or 0
        self.sql("insert into faults values(?,?)", (ts(), msg))
        if owner() and ts() - last > 3600:
            try:
                self.api("sendMessage", chat_id=owner(), text="⚠️ Радар · " + msg)
            except k.TelegramError:
                pass

    def countup(self, kind, label):
        self.sql(
            "insert into counters values(?,?,?,1) on conflict(day,kind,label) do update set n=n+1",
            (time.strftime("%Y-%m-%d"), kind, label),
        )

    def metrics(self):
        n = ts()
        start = int(
            datetime.now()
            .replace(hour=0, minute=0, second=0, microsecond=0)
            .timestamp()
        )
        out = [("Пользователи", self.scalar("select count(*) from users"))]
        for label, t in [
            ("сегодня", start),
            ("7 дней", n - 7 * DAY),
            ("30 дней", n - 30 * DAY),
        ]:
            for field, title in [("joined", "Новые"), ("active", "Активные")]:
                out.append(
                    (
                        title + " · " + label,
                        self.scalar(
                            "select count(*) from people where " + field + ">=?", t
                        ),
                    )
                )
        for name, q in [
            ("Вакансии и заказы", "count(*) from jobs"),
            ("Уведомления", "coalesce(sum(sent),0) from prefs"),
            ("Поиск", "coalesce(sum(searches),0) from prefs"),
            ("Недоступны (403)", "count(*) from people where blocked>0"),
            ("Подписаны на новости", "count(*) from people where news>0"),
            ("Открытые обращения", "count(*) from tickets where closed=0"),
        ]:
            out.append((name, self.scalar("select " + q)))
        for label, q in k.TOPICS:
            out.append(
                (
                    "Профессия · " + label,
                    self.scalar("select count(*) from subs where q=?", q),
                )
            )
        for name, q in [
            (
                "Просмотры",
                "select title,count(*) from seen22 join jobs on job=id group by job",
            ),
            (
                "Поиск ≥3 пользователей",
                "select lower_ru(query),count(*) from users where length(query) between 2 and 45 and query not glob '*[@0-9]*' group by lower_ru(query) having count(*)>=3",
            ),
            (
                "Ссылки",
                'select label,sum(n) from counters where kind="link" group by label',
            ),
        ]:
            out.extend(
                (name + " · " + x[:54], v)
                for x, v in self.sql(q + " order by 2 desc limit 10")
            )
        for i in reversed(range(7)):
            d = start - i * DAY
            out.append(
                (
                    when(d)[:5],
                    self.scalar(
                        "select count(*) from people where joined>=? and joined<?",
                        d,
                        d + DAY,
                    ),
                )
            )
        return out

    def purge(self, c):
        self.forget31(c)
        self.erase32(c)
        for (
            tab
        ) in "people identity30 targets tickets casts audit users queue fav subs muted prefs options22 seen22 lists23 geo34".split():
            if tab == "casts":
                self.sql(
                    "delete from targets where cid in (select id from casts where chat=?)",
                    (c,),
                )
            self.sql("delete from " + tab + " where chat=?", (c,))
        self.flow.pop(c, None)
        self.drafts.pop(c, None)
        self.flowquery.pop(c, None)

    def dropjob(self, j):
        self.sql("insert or ignore into removed select url from jobs where id=?", (j,))
        for t in ["fav", "seen22", "queue"]:
            self.sql("delete from " + t + " where job=?", (j,))
        self.sql("delete from jobs where id=?", (j,))

    def denyrow(self, r):
        return self.scalar("select 1 from removed where url=?", r[0]) or any(
            w in (r[3] + " " + r[4]).casefold() for w in self.words
        )

    def before(self, c, a, text, m, user):
        if user.get("id", c) != c:
            return True
        self.sql("insert or ignore into identity30 values(?,hex(randomblob(16)))", (c,))
        self.sql("insert or ignore into people(chat,joined) values(?,?)", (c, ts()))
        self.sql(
            "update people set active=?,username=?,blocked=0 where chat=?",
            (ts(), user.get("username", "")[:45], c),
        )
        self.sql("insert or ignore into users(chat) values(?)", (c,))
        old = self.flow.pop(c, None)
        if a in ("delete", "erase", "pause", "id"):
            if a == "erase":
                self.purge(c)
                self.say(
                    c,
                    "Профиль удалён из рабочей базы. /start — начать заново.",
                    [k.HOME],
                )
                return True
            return False
        cmd = (
            {
                "/donate": "donate",
                "/start radar_support": "donate",
                "/terms": "payterms",
                "/paysupport": "paysupport",
                "/safety": "safetyinfo",
                "/rules": "rules",
                "/privacy": "privacy",
                "/support": "support",
                "/news": "news",
                "/admin": "main",
            }.get(text, "")
            if not a
            else ""
        )
        if a in ("adminstop", "adminstart") and c == owner():
            self.sql("replace into meta values('hold',?)", (int(a == "adminstop"),))
            self.audit(c, a)
        if a.startswith("admin"):
            cmd = "main"
        if a.startswith("z:"):
            cmd = a[2:]
        val = None
        if (
            not cmd
            and not a
            and old
            and len(old) == 2
            and old[0] > ts()
            and not text.startswith("/")
        ):
            cmd = old[1]
            val = text
        op = cmd.split(":")[0]
        if op == "safetyinfo" and old and old[1].startswith("evidence:"):
            self.flow[c] = old
        if op not in ("submit", "safetyinfo"):
            self.proofs31.pop(c, None)
        if (
            op
            in (
                "rules",
                "privacy",
                "agree",
                "news",
                "opt",
                "support",
                "ask",
                "safetyinfo",
                "paysupport",
                "payterms",
            )
            or self.lvl(c) == 3
            and cmd
        ):
            pass
        elif (self.blocked(c) or self.meta("maintenance")) and self.lvl(c) != 3:
            self.say(
                c,
                (
                    "Доступ ограничен. /support · /delete"
                    if self.blocked(c)
                    else "🛠 Радар обновляется. Попробуй позже. /support · /delete"
                ),
            )
            return True
        elif not self.accepted(c) and self.lvl(c) != 3:
            cmd = "rules"
            val = None
        if not cmd and not a and old and old[1].startswith("evidence:"):
            self.say(c, "Время отправки истекло. Открой жалобу заново.")
            return True
        if cmd:
            self.sql("update users set mode='' where chat=?", (c,))
            try:
                self.dispatch(c, cmd, val, m, old)
            except (ValueError, IndexError, OverflowError):
                self.say(c, "Неверный формат или кнопка устарела. Открой меню снова.")
            return True
        if a.startswith(("xlsx:", "docx:")) and self.cfg("exports") == "0":
            self.say(c, "Выгрузка временно отключена.")
            return True
        if a.startswith("go:"):
            j = int(a[3:]) if re.fullmatch("[0-9]{1,16}", a[3:]) else 0
            r = self.sql("select source,url from visible31 where id=?", (j,)).fetchone()
            if r:
                if self.cfg("tracking") == "1":
                    self.countup("link", r[0])
                self.say(
                    c,
                    "Источник · " + e(r[0]) + "\nНикому не переводи деньги за отклик.",
                    [[{"text": "На площадку ↗", "url": r[1]}], k.HOME],
                )
            else:
                self.say(c, "Объявление недоступно.")
            return True
        return False

    def dispatch(self, c, cmd, val, m, old):
        role = self.lvl(c)

        def show(t, rows=None):
            return self.say(
                c,
                t,
                (rows or [])
                + ([one("‹ Управление", "main")] if role and op != "main" else [])
                + [k.HOME],
            )

        op, _, p = cmd.partition(":")
        if op == "yes":
            if (
                not p
                or not old
                or old[0] < ts()
                or old[1] != "yes:" + p
                or len(old) < 3
            ):
                return show("Подтверждение устарело.")
            op, _, p = old[2].partition(":")
            val = old[3]
        elif cmd.startswith("yes"):
            return
        need = (
            0
            if op in PUBLIC
            else 1 if op in MOD else 2 if op in ADMIN else 3 if op in ROOT else 4
        )
        if role < need:
            return show("Нет доступа.")

        def prompt(action, txt):
            self.flow[c] = (ts() + 600, action)
            return show(txt + "\n\nСледующее сообщение · 10 минут. /menu — отмена.")

        def confirm(action, txt, data=None):
            key = "yes:" + secrets.token_hex(6)
            self.flow[c] = (ts() + 300, key, action, data)
            return show(txt, [one("Подтверждаю", key)])

        approved = cmd.startswith("yes:") and old and len(old) == 4
        if op in donations.PUBLIC | donations.OWNER:
            return self.donations32(c, op, p, val, approved, show, prompt, confirm)
        if op in safety.PUBLIC31 | safety.MOD31 | safety.ADMIN31:
            return self.safety31(c, op, p, val, m, approved, show, prompt, confirm)
        if op in ("rules", "privacy", "agree"):
            who = self.cfg("who")
            if op == "agree" and who and p == self.version():
                self.sql(
                    "update people set terms=?,accepted=? where chat=?", (p, ts(), c)
                )
                self.edit = None
                self.photo = False
                if self.blocked(c) or self.meta("maintenance") and role != 3:
                    return show("Условия приняты. Доступ временно ограничен.")
                return self.home(c)
            rows = [
                (
                    one("Как обрабатываются данные", "privacy")
                    if op != "privacy"
                    else one("Пользовательское соглашение", "rules")
                ),
                one("🛡 Жалобы и данные", "safetyinfo"),
                one("Связаться", "support"),
            ]
            if who and op != "privacy" and not self.accepted(c):
                rows.insert(0, one("Принимаю соглашение", "agree:" + self.version()))
            return show(
                (PRIV if op == "privacy" else TERMS).format(
                    who="Владелец · " + e(who or "сервис настраивается") + " · /support"
                )
                + "\n\n"
                + (
                    "Версия " + self.version()
                    if who
                    else "До запуска владелец должен заполнить /admin → Настройки → ФИО."
                ),
                rows,
            )
        if op in ("news", "opt"):
            if op == "opt":
                if p == "1" and (not self.accepted(c) or self.blocked(c)):
                    return show("Сначала открой /rules.")
                self.sql(
                    "update people set news=? where chat=?",
                    (ts() if p == "1" else 0, c),
                )
                if p != "1":
                    self.sql(
                        "update targets set state='skip' where chat=? and state='wait'",
                        (c,),
                    )
            on = self.scalar("select news from people where chat=?", c)
            return show(
                "📬 Новости Радара · "
                + ("включены" if on else "выключены")
                + "\nОтдельная добровольная подписка на сообщения об обновлениях через Telegram. Используем ID и выбранные специальности до отключения здесь или через /delete. Рекламы нет. Вакансии регулируются через /stop.",
                [
                    (
                        one("Отписаться", "opt:0")
                        if on
                        else one("Согласен получать новости", "opt:1")
                    )
                ],
            )
        if op in ("support", "ask"):
            if self.cfg("feedback") == "0" and p != "2":
                return show(
                    "Приём вопросов приостановлен. " + e(self.cfg("who")),
                    [one("Обращение владельцу", "ask:2")],
                )
            kinds = ["Ошибка", "Идея", "Вопрос"]
            if op == "support":
                return show(
                    "📨 Написать администрации\nНе присылай документы, пароли и данные карты. /privacy",
                    [one(x, "ask:" + str(i)) for i, x in enumerate(kinds)],
                )
            if val is None:
                return prompt(
                    cmd,
                    "Опиши вопрос одним сообщением до 1500 знаков. Текст увидит команда поддержки.",
                )
            if not val or len(val) > 1500 or p not in ("0", "1", "2"):
                return show("Нужен текст от 1 до 1500 символов. /support")
            if (
                self.scalar(
                    "select count(*) from tickets where chat=? and at>?", c, ts() - 3600
                )
                >= 4
            ):
                return show("Уже есть четыре обращения за час. Попробуй позже.")
            i = self.sql(
                "insert into tickets(chat,at,kind,msg) values(?,?,?,?)",
                (c, ts(), kinds[int(p)], val),
            ).lastrowid
            if owner() and owner() != c:
                try:
                    self.api(
                        "sendMessage",
                        chat_id=owner(),
                        text=f"📨 Обращение №{i}",
                        reply_markup={
                            "inline_keyboard": [one("Прочитать", f"read:{i}")]
                        },
                    )
                except k.TelegramError:
                    pass
            return show(f"Обращение №{i} принято.")
        if op == "main":
            live = self.scalar(
                "select count(*) from people where active>=?", ts() - DAY
            )
            r = self.metrics()
            get = lambda i: r[i][1]
            rows = [
                [
                    B("📊 Статистика", "stats"),
                    B("📨 Обращения · " + str(get(12)), "box"),
                ],
                [B("💼 Вакансии", "jobs"), B("Модерация", "jobs:mod")],
                [
                    B(
                        "🚩 Жалобы · "
                        + str(
                            self.scalar(
                                "select count(*) from cases31 where state in ('new','review','hidden')"
                            )
                        ),
                        "inbox:open:0",
                    ),
                    B("🛡 Безопасность", "safety"),
                ],
            ]
            if role >= 2:
                rows += [[B("👥 Пользователи", "users"), B("📢 Новости", "casts")]]
            if role == 3:
                rows += [
                    [B("🌐 Площадки", "sites"), B("⚙ Настройки", "config")],
                    [B("💾 Копии", "backup"), B("🖥 Система", "system")],
                    [B("👑 Роли", "staff"), B("📋 Журнал", "log")],
                    one("💚 Донаты", "fund32"),
                ]
            return show(
                f"<b>📡 РАДАР · Управление / {NAMES[role]}</b>\n\n"
                + ("🛠 Техработы" if self.meta("maintenance") else "🟢 В сети")
                + f"\nПрофилей {get(0)} · Новых сегодня {get(1)}\nАктивны за сутки {live} · Объявлений {get(7)}\nУведомлений {get(8)}"
                + (
                    ""
                    if self.cfg("who")
                    else "\n⚠ Заполни ФИО в настройках для открытия доступа."
                ),
                rows + [one("↻ Обновить", "main")],
            )
        if op in ("stats", "excel"):
            rows = self.metrics()
            if op == "excel":
                return self.api(
                    "sendDocument", chat_id=c, document=("Radar.xlsx", workbook(rows))
                )
            topics_end = 13 + len(k.TOPICS)
            top = sorted(rows[13:topics_end], key=lambda r: -r[1])[:5]
            graph = "\n".join(
                d
                + "  "
                + "▰" * round(10 * n / max(1, max(x[1] for x in rows[-7:])))
                + " "
                + str(n)
                for d, n in rows[-7:]
            )
            return show(
                "<b>Аудитория · Радар</b>\n"
                + "\n".join(
                    e(x) + "   " + str(n)
                    for x, n in rows[:13] + top + rows[topics_end:-7][:14]
                )
                + "\n\nНовые профили за неделю\n"
                + graph
                + "\n\nДаты и активность собираются с 3.0. В Excel — популярные последние запросы, уникальные просмотры и запросы ссылки.",
                [one("📊 Excel", "excel")],
            )
        if op == "box":
            i = max(0, int(p or 0))
            rows = [
                one(f"№{j} · {kind} · {when(t)}", f"read:{j}")
                for j, t, kind in self.sql(
                    "select id,at,kind from tickets where closed=0 order by id limit 9 offset ?",
                    (i,),
                )
            ]
            return show(
                "📨 Открытые обращения",
                rows[:8]
                + ([one("Ещё", f"box:{i+8}")] if len(rows) > 8 else [])
                + ([one("В начало", "box")] if i else []),
            )
        if op in ("read", "reply", "close"):
            r = self.sql(
                "select chat,kind,msg from tickets where id=? and closed=0", (int(p),)
            ).fetchone()
            if not r:
                return show("Обращение закрыто.")
            if op == "read":
                return show(
                    f"<b>№{p} · {r[1]}</b>\n" + e(r[2]),
                    [[B("Ответить", "reply:" + p), B("Закрыть", "close:" + p)]],
                )
            if op == "reply":
                if val is None:
                    return prompt(
                        cmd, "Введи ответ до 2000 знаков. Сообщение отправит бот."
                    )
                if not val or len(val) > 2000:
                    return show("Ответ не отправлен. Проверь длину.")
                try:
                    self.api(
                        "sendMessage",
                        chat_id=r[0],
                        text=f"Ответ Радара №{p}\n\n" + val,
                        link_preview_options={"is_disabled": True},
                    )
                except k.TelegramError as ex:
                    if ex.code == 403:
                        self.unreachable(r[0])
                    return show("Отправить не удалось. Обращение осталось открытым.")
            self.sql("update tickets set closed=1 where id=?", (p,))
            self.audit(c, op + " " + p)
            return show("Обращение закрыто.", [one("К обращениям", "box")])
        if op in ("users", "staff", "finduser"):
            if op == "finduser":
                if val is None:
                    return prompt(cmd, "Отправь Telegram ID или @username.")
                r = self.sql(
                    "select chat from people where cast(chat as text)=? or (username<>'' and lower(username)=?) order by active desc limit 1",
                    (val, val.lstrip("@").lower()),
                ).fetchone()
                if not r:
                    return show("Пользователь не найден.")
                op = "person"
                p = str(r[0])
            else:
                i = max(0, int(p or 0))
                rows = [one("🔍 Найти по ID или имени", "finduser")]
                data = self.sql(
                    "select chat,username from people "
                    + ("where role>0 " if op == "staff" else "")
                    + "order by active desc limit 9 offset ?",
                    (i,),
                ).fetchall()
                rows += [
                    one(f"{x}   @{u}" if u else str(x), "person:" + str(x))
                    for x, u in data[:8]
                ]
                if len(data) > 8:
                    rows += [one("Далее", op + ":" + str(i + 8))]
                if i:
                    rows += [one("Назад", op + ":" + str(max(0, i - 8)))]
                return show(
                    "Профили · для назначения роли открой карточку по ID.", rows
                )
        if op in ("person", "role", "ban", "wipe"):
            x, _, v = p.partition(":")
            u = int(x)
            level = self.lvl(u)
            r = self.sql(
                "select username,joined,active,ban,accepted from people where chat=?",
                (u,),
            ).fetchone()
            if not r:
                return show("Нет профиля.")
            if op != "person":
                if level >= role or role < 3 and level > 0:
                    return show("Действие недоступно.")
                if op == "role" and v not in ("0", "1", "2"):
                    return
                if op == "ban" and v not in ("0", "1", "7", "99999"):
                    return
                if not approved:
                    return confirm(
                        cmd,
                        {
                            "wipe": "Удалить профиль",
                            "role": "Изменить роль на "
                            + (NAMES[int(v)] if op == "role" else ""),
                            "ban": "Изменить ограничение · "
                            + (
                                "снять"
                                if v == "0"
                                else "бессрочно" if v == "99999" else v + " д."
                            ),
                        }[op]
                        + f" · ID {u}?",
                    )
                self.audit(c, op + " " + (p if op != "wipe" else "профиль"))
                if op == "wipe":
                    self.purge(u)
                    return show("Удалено из рабочей базы.")
                if op == "role":
                    if self.blocked(u):
                        return show("Сначала сними блокировку.")
                    self.sql("update people set role=? where chat=?", (int(v), u))
                    self.flow.pop(u, None)
                    self.drafts.pop(u, None)
                    if v != "2":
                        self.sql(
                            "update casts set status='cancel' where chat=? and status='ready'",
                            (u,),
                        )
                else:
                    self.sql(
                        "update people set ban=? where chat=?",
                        (ts() + DAY * int(v) if v != "0" else 0, u),
                    )
                    if v != "0":
                        self.sql("delete from queue where chat=?", (u,))
                return show("Изменения сохранены.", [one("Профиль", "person:" + x)])
            rows = []
            if level < role and (role == 3 or not level):
                rows += [
                    [
                        B(label, "ban:" + x + ":" + d)
                        for label, d in [
                            ("24 ч", "1"),
                            ("7 дней", "7"),
                            ("Блок", "99999"),
                            ("Снять", "0"),
                        ]
                    ]
                ]
                if role == 3:
                    rows += [
                        [B(NAMES[i], "role:" + x + ":" + str(i)) for i in range(3)],
                        one("Удалить профиль", "wipe:" + x),
                    ]
            n = self.scalar("select count(*) from subs where chat=?", u)
            return show(
                f"<b>{NAMES[level]} · {u}</b>  "
                + e(r[0])
                + "\nРегистрация "
                + when(r[1])
                + "\nАктивность "
                + when(r[2])
                + f"\nПодписки {n}\nСоглашение "
                + when(r[4])
                + "\nОграничение "
                + (
                    "бессрочно"
                    if r[3] > ts() + 365 * DAY
                    else when(r[3]) if self.blocked(u) else "нет"
                ),
                rows,
            )
        if op in ("jobs", "searchjob", "matchjob"):
            if op == "searchjob" and val is None:
                return prompt(cmd, "Пришли часть названия, ссылку или ID.")
            rows = [
                [B("＋ Добавить", "add"), B("Поиск", "searchjob")],
                [B("Стоп-слово", "word"), B("Дубликаты", "dupes")],
            ]
            if role == 3:
                rows += [one("Запросить обновление", "force")]
            if p.startswith("mod"):
                offset = int(p[3:] or 0)
                words = self.sql(
                    "select id,word from banned order by id desc limit 9 offset ?",
                    (offset,),
                ).fetchall()
                rows += [one("Снять × " + w, "unword:" + str(j)) for j, w in words[:8]]
                if len(words) > 8:
                    rows += [one("Ещё слова", "jobs:mod" + str(offset + 8))]
            else:
                i = int(p or 0)
                if op == "searchjob":
                    self.flowquery[c] = val[:200]
                    op = "matchjob"
                needle = (
                    self.flowquery.get(c, "").casefold() if op == "matchjob" else ""
                )
                from itertools import islice

                data = list(
                    islice(
                        (
                            (j, t)
                            for j, t, url in self.sql(
                                "select id,title,url from jobs order by id desc"
                            )
                            if not needle
                            or needle == str(j)
                            or needle in (t + " " + url).casefold()
                        ),
                        i,
                        i + 9,
                    )
                )
                rows += [one(f"{j} · " + t[:42], "job:" + str(j)) for j, t in data[:8]]
                if len(data) > 8:
                    rows += [one("Далее", op + ":" + str(i + 8))]
            return show("💼 Управление объявлениями", rows)
        if op in ("add", "publish"):
            if val is None:
                return prompt(
                    cmd,
                    "Три строки — название, HTTPS-ссылка на оригинал, описание. Проверь источник и условия. Без рекламных вставок.",
                )
            title, url, body = [s.strip() for s in val.split("\n", 2)]
            if not (link(url) and 2 <= len(title) <= 150 and 1 <= len(body) <= 1400):
                return show("Проверь ссылку и длину полей.")
            if not approved:
                return confirm(
                    "publish",
                    "Добавить в ленту и подборки подписчиков?\n" + e(val),
                    val,
                )
            row = (url, "Редакция", ts(), title, body)
            if (
                policy.excluded(row)
                or self.denyrow(row)
                or self.scalar("select 1 from jobs where url=?", url)
            ):
                return show("Ссылка уже есть или объявление заблокировано.")
            self.ingest("Редакция", [row], "OK")
            self.audit(c, "Добавление вакансии")
            return show("Опубликовано.")
        if op in ("job", "remove"):
            j = int(p)
            row = self.sql(
                "select title,body,url from jobs where id=?", (j,)
            ).fetchone()
            if not row:
                return show("Уже удалено.")
            if op == "job":
                return show(
                    e(row[0] + "\n" + row[1][:1100] + "\n" + row[2][:800]),
                    [one("Убрать и заблокировать ссылку", "remove:" + p)],
                )
            if not approved:
                return confirm(cmd, "Убрать из выдачи и избранного? " + e(row[0]))
            self.dropjob(j)
            self.audit(c, "Блокировка объявления " + p)
            return show("Ссылка заблокирована.")
        if op == "dupes":
            seen = set()
            ids = []
            for j, t, b in self.sql(
                "select id,title,body from jobs order by stamp desc,id desc"
            ):
                key = (k.norm(t), k.norm(b))
                if len(key[1]) < 40:
                    continue
                if key in seen:
                    ids.append(j)
                seen.add(key)
            if not ids:
                return show("Точных дублей нет.")
            if not approved:
                return confirm(
                    cmd,
                    f"Совпадают название и описание. Убрать {len(ids)} старых копий, включая избранное?",
                    ids,
                )
            for j in set(ids) & set(val):
                self.dropjob(j)
            self.audit(c, "Очистка повторов")
            return show("Повторы убраны.")
        if op in ("word", "unword"):
            if op == "word":
                if val is None:
                    return prompt(
                        cmd,
                        "Фраза от 3 до 60 символов. Проверяются название и описание по вхождению.",
                    )
                w = val.casefold()
                if not 3 <= len(w) <= 60:
                    return show("Проверь длину.")
                ids = [
                    j
                    for j, t, b in self.sql("select id,title,body from jobs")
                    if w in (t + " " + b).casefold()
                ]
                if not approved:
                    return confirm(
                        cmd,
                        "Фраза «"
                        + e(w)
                        + f"» уберёт {len(ids)} объявлений, включая избранное. Применить?",
                        w,
                    )
                self.sql("insert or ignore into banned(word) values(?)", (w,))
                for j in ids:
                    self.dropjob(j)
            else:
                self.sql("delete from banned where id=?", (int(p),))
            self.words = [w for w, in self.sql("select word from banned")]
            self.audit(c, op)
            return show(
                "Фильтр обновлён. Ранее удалённые ссылки остаются в блокировке."
            )
        if op in ("casts", "report", "cancel"):
            if op == "casts":
                rows = [one("＋ Подготовить сообщение", "compose")]
                rows += [
                    one(f"№{i} · {s} · {when(t)}", "report:" + str(i))
                    for i, s, t in self.sql(
                        "select id,status,due from casts order by id desc limit 12"
                    )
                ]
                return show(
                    "📢 Сервисные новости · только по отдельной подписке. Без рекламы. Время сервера "
                    + when(ts()),
                    rows,
                )
            i = int(p)
            if op == "cancel":
                self.sql(
                    "update casts set status='cancel' where id=? and status='ready'",
                    (i,),
                )
                self.audit(c, "Отмена " + p)
            r = self.sql(
                "select status,body,due from casts where id=?", (i,)
            ).fetchone()
            if not r:
                return show("Рассылка недоступна.")
            totals = dict(
                self.sql(
                    "select state,count(*) from targets where cid=? group by state",
                    (i,),
                )
            )
            return show(
                f"№{i} · {r[0]} · {when(r[2])}\n"
                + e(r[1])
                + "\n\n"
                + "\n".join(
                    label + " " + str(totals.get(code, 0))
                    for code, label in [
                        ("ok", "Принято Telegram"),
                        ("wait", "Не отправлено"),
                        ("skip", "Пропущено"),
                        ("error", "Ошибка"),
                        ("unknown", "Без подтверждения"),
                    ]
                ),
                ([one("Отменить остаток", "cancel:" + p)] if r[0] == "ready" else [])
                + [one("↻ Отчёт", "report:" + p)],
            )
        if op in (
            "compose",
            "aud",
            "pick",
            "button",
            "preview",
            "later",
            "send",
            "clearbutton",
        ):
            if op == "compose":
                if val is None:
                    return prompt(
                        cmd, "Пришли текст или фото с подписью до 800 символов."
                    )
                photo = m.get("photo")
                body = m.get("caption", "") if photo else val
                if policy.banned(body):
                    return show("Ссылка на исключённую площадку.")
                if not body.strip() or len(body) > 800:
                    return show("Нужен текст до 800 знаков.")
                self.drafts[c] = [
                    body,
                    photo[-1]["file_id"] if photo else "",
                    "",
                    "",
                    -1,
                ]
            d = self.drafts.get(c)
            if not d:
                return show("Нет черновика.")
            if op == "aud":
                i = int(p or 0)
                rows = [one("Все с подпиской на новости", "pick:-1")] + [
                    one(t, "pick:" + str(j))
                    for j, (t, q) in enumerate(k.TOPICS)
                    if i <= j < i + 10
                ]
                if i + 10 < len(k.TOPICS):
                    rows += [one("Ещё", "aud:" + str(i + 10))]
                return show("Выбери аудиторию", rows)
            if op == "pick" and -1 <= int(p) < len(k.TOPICS):
                d[4] = int(p)
            if op == "button":
                if val is None:
                    return prompt(
                        cmd, "Название кнопки и HTTPS-ссылка на разных строках."
                    )
                label, url = val.split("\n", 1)
                if not 0 < len(label) <= 45 or not link(url):
                    return show("Неверная кнопка.")
                d[2:4] = [label, url]
            if op == "clearbutton":
                d[2:4] = ["", ""]
            audience = self.audience(d[4])
            if op in ("later", "send"):
                if op == "later" and val is None:
                    return prompt(
                        cmd,
                        "Дата и время по серверу в формате ДД.ММ.ГГГГ ЧЧ:ММ. Сейчас "
                        + when(ts()),
                    )
                due = (
                    ts()
                    if op == "send"
                    else int(datetime.strptime(val, "%d.%m.%Y %H:%M").timestamp())
                )
                if due < ts() - 1 or due > ts() + DAY * 90:
                    return show("Выбери время в пределах 90 дней.")
                if not approved:
                    return confirm(
                        cmd,
                        f"Поставить в очередь {len(audience)} сообщений? {when(due)}",
                        val,
                    )
                i = self.sql(
                    "insert into casts(chat,body,photo,label,url,topic,due,status) values(?,?,?,?,?,?,?, 'ready')",
                    (c, *d, due),
                ).lastrowid
                self.db.executemany(
                    "insert into targets values(?,?,'wait',?)",
                    [(i, x, due) for x in audience],
                )
                self.drafts.pop(c)
                self.audit(c, "Новости №" + str(i))
                return show("Запланировано.", [one("Отчёт", "report:" + str(i))])
            self.letter(c, d)
            self.edit = None
            self.photo = False
            return show(
                "Предпросмотр · "
                + ("Все" if d[4] < 0 else e(k.TOPICS[d[4]][0]))
                + " · "
                + str(len(audience)),
                [
                    [
                        B("Аудитория", "aud"),
                        B("Кнопка", "button"),
                        B("Без кнопки", "clearbutton"),
                    ],
                    [B("Отправить", "send"), B("Отложить", "later")],
                ],
            )
        if op in ("config", "set", "toggle", "maint", "pause", "resetbanner"):
            if op == "set" and p in CONFIG:
                title, lo, hi = CONFIG[p]
                if val is None:
                    return prompt(
                        cmd,
                        title
                        + (
                            " · отправь как фото"
                            if p == "banner"
                            else (
                                " · ФИО, для связи /support или добавь email"
                                if p == "who"
                                else ""
                            )
                        ),
                    )
                if p == "banner":
                    if not m.get("photo"):
                        return show("Нужно фото.")
                    val = m["photo"][-1]["file_id"]
                    self.file_id = None
                elif p in ("who", "welcome"):
                    if not lo <= len(val) <= hi:
                        return show("Неверная длина.")
                    if p == "who" and not approved:
                        return confirm(
                            cmd,
                            "Показать всем и запросить повторное принятие условий?\n"
                            + e(val),
                            val,
                        )
                elif not re.fullmatch("[0-9]{1,5}", val) or not lo <= int(val) <= hi:
                    return show("Значение вне диапазона.")
                self.put(p, val)
                self.audit(c, "Настройки " + p)
                if p == "interval":
                    self.sql("delete from schedule")
            if op == "toggle" and p in SW:
                self.put(p, int(self.cfg(p, "0" if p == "tracking" else "1") == "0"))
                self.audit(c, "Переключатель " + p)
            if op == "resetbanner":
                self.put("banner", "")
                self.file_id = None
                self.audit(c, "Стандартный баннер")
            if op in ("maint", "pause"):
                key = "maintenance" if op == "maint" else "hold"
                if not approved:
                    return confirm(
                        cmd,
                        "Изменить режим "
                        + ("техработ" if op == "maint" else "уведомлений")
                        + "?",
                    )
                self.sql(
                    "replace into meta values(?,?)", (key, 1 - int(self.meta(key)))
                )
                self.audit(c, op)
            rows = [
                one(
                    label
                    + " · "
                    + (
                        self.cfg(
                            key,
                            {
                                "days": "7",
                                "size": "5",
                                "limit": "0",
                                "interval": "0",
                            }.get(key, "—"),
                        )[:15]
                        if key != "banner"
                        else "фото"
                    ),
                    "set:" + key,
                )
                for key, (label, _, _) in CONFIG.items()
            ]
            rows += [
                one(
                    (
                        "✅ "
                        if self.cfg(key, "0" if key == "tracking" else "1") != "0"
                        else "◻️ "
                    )
                    + label,
                    "toggle:" + key,
                )
                for key, label in SW.items()
            ]
            return show(
                "⚙ Настройки · интервалы не короче штатных для площадки.",
                rows
                + [
                    one("Вернуть стандартный баннер", "resetbanner"),
                    one(
                        (
                            "Снять паузу"
                            if self.meta("hold")
                            else "Остановить уведомления"
                        ),
                        "pause",
                    ),
                    one(
                        (
                            "Завершить техработы"
                            if self.meta("maintenance")
                            else "Начать техработы"
                        ),
                        "maint",
                    ),
                ],
            )
        if op in ("links35", "permit35"):
            if op == "permit35" and p in policy.LINKS:
                name, url = policy.LINKS[p]
                active = policy.link_on(self, p)
                if not active and not approved:
                    return confirm(
                        cmd,
                        f"Открыть пользователям {name}?\n{url}\n\nПодтверди, что проверены домен и адрес в РКН, оператор по перечню Минюста, доступность и условия ссылки.",
                        url,
                    )
                if not approved or (val == url and not active):
                    self.put("link35_" + p, "" if active else url)
                    self.audit(c, "Ссылка " + name)
            rows = [
                one(
                    ("✅ " if policy.link_on(self, id) else "⚪ ") + name,
                    "permit35:" + id,
                )
                for id, (name, url) in policy.LINKS.items()
            ]
            rows += [
                [
                    {"text": "РКН ↗", "url": policy.RKN},
                    {"text": "Минюст ↗", "url": policy.REGISTRY},
                ],
                one("‹ Площадки", "sites"),
            ]
            return show(
                "<b>Внешний поиск</b>\nКнопки ведут на сайты без передачи запроса или профиля. Белые выключены. Проверка реестров вручную. Нажми для включения или отключения.",
                rows,
            )
        if op in ("sites", "site", "site35", "force"):
            if op == "site35" and p in policy.CODES:
                s = policy.CODES[p]
                enable = self.off(s)
                if s == "FL.ru" and enable:
                    if not approved:
                        return confirm(
                            cmd,
                            "Включить RSS FL.ru и показ ранее загруженных заказов? Подтверди право на повторную публикацию и проверку ограничений.",
                        )
                    self.put("permit35_fl", 1)
                self.put("off" + s, int(not enable))
                if not enable:
                    self.sql(
                        "delete from queue where job in(select id from jobs where source=?)",
                        (s,),
                    )
                self.audit(c, "Источник " + s)
            if op == "force":
                if self.meta("forced") > ts() - 300:
                    return show("Ручное обновление доступно раз в 5 минут.")
                self.force.update(s for s in k.SOURCES if not self.off(s))
                self.sql("replace into meta values('forced',?)", (ts(),))
                self.audit(c, "Запрос обновления")
            rows = []
            lines = []
            for code, s in policy.CODES.items():
                t, status = self.sql(
                    "select lastgood,status from state where source=?", (s,)
                ).fetchone() or (0, "—")
                n = self.scalar("select n from received where source=?", s)
                rows.append(
                    one(
                        ("⚪ " if self.off(s) else "🟢 " if status == "OK" else "🟠 ")
                        + s,
                        "site35:" + code,
                    )
                )
                lines.append(f"{e(s)} · {n} · {when(t)} · {e(status)}")
            return show(
                "Последний пакет · успешное получение · статус\n"
                + "\n".join(lines)
                + "\nОтключение скрывает выдачу и останавливает сбор. Jobicy по расписанию. Через «Работу России» по очереди проверяем РЖД, Почту России и Сбер.",
                rows
                + [
                    one("🔗 Внешний поиск", "links35"),
                    one("Обновить источники", "force"),
                ],
            )
        if op in ("log", "faults"):
            q = (
                "select at,msg from faults"
                if op == "faults"
                else "select at,chat||' · '||event from audit"
            )
            return show(
                "Последние события\n"
                + "\n".join(
                    when(t) + " " + e(s[:90])
                    for t, s in self.sql(q + " order by rowid desc limit 25")
                )
            )
        if op == "system":
            a, b = self.cpu
            dt = time.monotonic() - a
            cpu = (time.process_time() - b) * 100 / max(dt, 0.01)
            self.cpu = (time.monotonic(), time.process_time())
            try:
                ram = (
                    str(
                        int(Path("/proc/self/statm").read_text().split()[1])
                        * os.sysconf("SC_PAGE_SIZE")
                        // 1048576
                    )
                    + " МБ"
                )
            except (OSError, AttributeError, ValueError):
                ram = "—"
            mb = (
                self.scalar("pragma page_count")
                * self.scalar("pragma page_size")
                / 1048576
            )
            return show(
                f"🖥 Радар 3.5 · {when(ts())}\nРабота {k.timedelta(seconds=ts()-self.started)}\nОЗУ процесса {ram} · CPU {cpu:.1f}% одного ядра\nБаза {mb:.2f} МБ · копия {self.backup_label}",
                [one("Ошибки", "faults"), one("Обновить", "system")],
            )
        if op in ("backup", "copy", "restore"):
            if op != "backup":
                if p not in ("manual", "daily"):
                    return
                if not approved:
                    return confirm(
                        cmd,
                        (
                            "Перезаписать ручную копию?"
                            if op == "copy"
                            else "Восстановить "
                            + ("ручную" if p == "manual" else "суточную")
                            + " копию? Изменения после неё будут потеряны. Очереди будут остановлены. Перед заменой сохраним текущую базу."
                        ),
                    )
                self.pending = op + ":" + p
                self.audit(c, "Запрос " + cmd + " " + op)
                return show("Запрос принят. Дождись результата.")
            rows = [one("Создать ручную копию", "copy:manual")]
            for key, label in [("manual", "Ручная"), ("daily", "Суточная")]:
                path = self.snapshot(key)
                if path.is_file():
                    rows.append(
                        one(
                            "Восстановить · "
                            + label
                            + " "
                            + when(path.stat().st_mtime),
                            "restore:" + key,
                        )
                    )
            return show(
                "💾 Копии в папке data на хостинге. При восстановлении вернутся данные из снимка. Доступы и отписки защищены отдельно.",
                rows,
            )

    def off(self, s):
        return (
            s not in k.SOURCES
            or (s == "FL.ru" and self.cfg("permit35_fl") != "1")
            or self.cfg("off" + s) == "1"
        )

    def unreachable(self, c):
        self.sql("update people set blocked=?,news=0 where chat=?", (ts(), c))
        self.sql("update users set enabled=0 where chat=?", (c,))
        self.sql("delete from queue where chat=?", (c,))

    def audience(self, topic):
        return [
            x
            for x, in self.sql(
                "select chat from people where news>0 and blocked=0 and ban<=? and terms=? and (?=-1 or chat in (select chat from subs where q=?))",
                (ts(), self.version(), topic, k.TOPICS[topic][1] if topic >= 0 else ""),
            )
        ]

    def letter(self, c, d):
        body, photo, label, url, topic = d
        keys = ([[{"text": label, "url": url}]] if url else []) + [
            one("Отключить новости", "opt:0")
        ]
        args = {"chat_id": c, "reply_markup": {"inline_keyboard": keys}}
        if photo:
            return self.api("sendPhoto", **args, photo=photo, caption=body)
        return self.api(
            "sendMessage", **args, text=body, link_preview_options={"is_disabled": True}
        )

    def pump(self):
        if (
            self.meta("maintenance")
            or self.cfg("letters") == "0"
            or not self.cfg("who")
        ):
            return False
        r = self.sql(
            "select id,chat,body,photo,label,url,topic from casts where status='ready' and due<=? and (not exists(select 1 from targets where cid=id and state='wait') or exists(select 1 from targets where cid=id and state='wait' and due<=?)) order by id limit 1",
            (ts(), ts()),
        ).fetchone()
        if not r:
            return False
        i, actor, *d = r
        u = self.scalar(
            "select chat from targets where cid=? and state='wait' and due<=? limit 1",
            i,
            ts(),
        )
        with self.db:
            if not u or self.lvl(actor) < 2 or self.blocked(actor):
                self.sql(
                    "update casts set status=? where id=?",
                    ("cancel" if u else "done", i),
                )
                return True
            wake = k.quiet_until(ts(), *self.options22(u)[:3])
            if wake:
                self.sql(
                    "update targets set due=? where cid=? and chat=?", (wake, i, u)
                )
                return True
            self.sql(
                "update targets set state='unknown' where cid=? and chat=?", (i, u)
            )
        with self.db:
            state = "skip"
            due = ts()
            if self.scalar(
                "select 1 from people where chat=? and news>0 and blocked=0 and ban<=? and terms=? and (?=-1 or chat in (select chat from subs where q=?))",
                u,
                ts(),
                self.version(),
                d[-1],
                k.TOPICS[d[-1]][1] if d[-1] >= 0 else "",
            ):
                try:
                    self.letter(u, d)
                    state = "ok"
                except k.TelegramError as ex:
                    state = "error"
                    if ex.code == 403:
                        self.unreachable(u)
                    if ex.code == 429:
                        state = "wait"
                        due += max(2, ex.delay)
                        self.sql("update casts set due=? where id=?", (due, i))
                    if not ex.code:
                        state = "unknown"
            self.sql(
                "update targets set state=?,due=? where cid=? and chat=?",
                (state, due, i, u),
            )
        return True

    def snapshot(self, key):
        return self.path.with_name(
            self.path.name.replace(
                "radar-", ("backup" if key == "daily" else key) + "-", 1
            )
            if self.path.name.startswith("radar-")
            else key + "-" + self.path.name
        )

    def savecopy(self, key):
        import shutil

        dest = self.snapshot(key)
        temp = dest.with_suffix(".building")
        temp.unlink(missing_ok=True)
        if (
            shutil.disk_usage(dest.parent).free
            < self.path.stat().st_size * 3 + 10000000
        ):
            raise OSError()
        with closing(sqlite3.connect(temp)) as cp:
            self.db.backup(cp)
            if cp.execute("pragma quick_check").fetchone() != ("ok",):
                raise ValueError()
        temp.chmod(0o600)
        temp.replace(dest)

    def restorecopy(self, key):
        from main import validate

        path = self.snapshot(key)
        if not path.is_file():
            raise ValueError()
        self.savecopy("before")
        bot = self.scalar("select bot from transfer_info")
        import tempfile

        with tempfile.TemporaryDirectory(dir=self.path.parent) as folder, closing(
            sqlite3.connect(Path(folder) / "stage.db")
        ) as tmp, closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as src:
            src.backup(tmp)
            if validate(tmp, bot) != owner():
                raise ValueError()
            tmp.executescript(safety.SCHEMA)
            tmp.executescript(donations.SCHEMA)
            tmp.executescript(geo.SCHEMA)
            # Preserve current controls. Reject pre-3.0 snapshots and partial migrations.
            names = {
                x
                for x, in self.sql(
                    "select name from sqlite_master where type='table' and name not like 'sqlite_%'"
                )
            }
            for t in names:
                if (
                    not re.fullmatch("[a-zA-Z0-9_]+", t)
                    or tmp.execute("pragma table_info(" + t + ")").fetchall()
                    != self.sql("pragma table_info(" + t + ")").fetchall()
                ):
                    raise ValueError()
            with tmp:
                current = dict(self.sql("select chat,tag from identity30"))
                stale = [
                    (u,)
                    for u, t in tmp.execute("select chat,tag from identity30")
                    if current.get(u) != t
                ]
                for table in (
                    "users",
                    "subs",
                    "prefs",
                    "seen22",
                    "options22",
                    "fav",
                    "muted",
                ):
                    tmp.executemany("delete from " + table + " where chat=?", stale)
                for t in (
                    *safety.TABLES,
                    "geo34",
                    "gifts32",
                    "invoices32",
                    "identity30",
                    "people",
                    "config",
                    "removed",
                    "banned",
                    "audit",
                    "tickets",
                    "meta",
                ):
                    tmp.execute("delete from " + t)
                    for row in self.sql("select * from " + t):
                        tmp.execute(
                            "insert into "
                            + t
                            + " values("
                            + ",".join("?" * len(row))
                            + ")",
                            row,
                        )
                for t in (
                    "casts",
                    "targets",
                    "queue",
                    "lists23",
                    "subs",
                    "prefs",
                    "users",
                    "fav",
                    "seen22",
                    "options22",
                    "muted",
                ):
                    if t in ("casts", "targets", "queue", "lists23"):
                        tmp.execute("delete from " + t)
                    else:
                        tmp.execute(
                            "delete from "
                            + t
                            + " where chat not in (select chat from people)"
                        )
                tmp.execute("insert or ignore into users(chat) select chat from people")
                tmp.execute("update users set enabled=0,mode=''")
                tmp.execute("update people set news=0")
                tmp.execute("replace into meta values('hold',1)")
                tmp.execute("delete from jobs where url in (select url from removed)")
                for j, t, b in tmp.execute("select id,title,body from jobs").fetchall():
                    if any(w in (t + " " + b).casefold() for w in self.words):
                        tmp.execute("delete from jobs where id=?", (j,))
                tmp.execute("delete from fav where job not in (select id from jobs)")
                policy.migrate(tmp)
            tmp.backup(self.db)
        self.proofs31.clear()
        self.flow.clear()
        self.drafts.clear()
        self.flowquery.clear()
        self.file_id = None

    def upkeep(self):
        if self.pending:
            action, key = self.pending.split(":")
            self.pending = ""
            try:
                if action == "copy":
                    self.savecopy("manual")
                    msg = "Ручная копия готова."
                else:
                    self.restorecopy(key)
                    msg = "База восстановлена. Все подписки на паузе. Возобнови уведомления в настройках, пользователи включают свои подписки сами."
            except Exception as ex:
                msg = "Операция с копией не выполнена · " + type(ex).__name__
            with self.db:
                self.audit(owner(), msg)
            try:
                self.api("sendMessage", chat_id=owner(), text=msg)
            except k.TelegramError:
                pass
        if self.lastclean < ts() - 3600:
            for u in list(self.flow):
                if self.flow[u][0] < ts():
                    self.flow.pop(u, None)
            for u in set(self.drafts) | set(self.flowquery):
                if (
                    self.scalar("select active from people where chat=?", u)
                    < ts() - DAY
                ):
                    self.drafts.pop(u, None)
                    self.flowquery.pop(u, None)
            self.lastclean = ts()
            with self.db:
                self.clean31()
                self.clear32()
                for t in ["tickets", "faults", "audit"]:
                    self.sql("delete from " + t + " where at<?", (ts() - 30 * DAY,))
                self.sql("delete from lists23 where created<?", (ts() - DAY,))
                self.sql(
                    'delete from casts where due<? and status!="ready"',
                    (ts() - 30 * DAY,),
                )
                self.sql("delete from targets where cid not in (select id from casts)")
                self.sql(
                    "delete from jobs where stamp<? and id not in (select job from fav)",
                    (ts() - int(self.cfg("days", 7)) * DAY,),
                )
                self.sql("delete from queue where job not in (select id from jobs)")
                self.sql("delete from seen22 where job not in (select id from jobs)")
