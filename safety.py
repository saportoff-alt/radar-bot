"""Жалобы и проверка объявлений. Без внешней отправки на площадки."""

import secrets, re, time
from html import escape as esc
from urllib.parse import urlsplit
from collections import Counter

DAY = 86400
REASONS = (
    "💸 Требуют предоплату",
    "🚫 Не оплатили работу",
    "🎭 Выдают себя за другого",
    "📄 Условия отличаются",
    "🔐 Запрашивают личные данные",
    "🔗 Подозрительные файлы или ссылки",
    "📢 Реклама вместо вакансии",
    "🗓 Уже неактуально",
    "✍️ Другая причина",
)
STATE = {
    "new": "Новая",
    "review": "На проверке",
    "hidden": "Временно скрыта",
    "blocked": "Заблокирована",
    "clear": "Отклонена / показ разрешён",
}
PUBLIC31 = {"flag", "reason", "evidence", "plain", "submit", "safetyinfo"}
MOD31 = {
    "safety",
    "inbox",
    "case",
    "proof",
    "take",
    "hide",
    "reject",
    "discard",
    "draft",
    "history",
    "entities",
}
ADMIN31 = {
    "block",
    "warn",
    "entity",
    "outcome",
    "sent31",
    "removed31",
    "no31",
    "restore31",
    "unlink31",
}
TABLES = ("cases31", "flags31", "warn31", "rate31", "shown31")
INFO = """<b>🛡 Безопасный поиск · 3.1</b>
Не переводи деньги за отклик и не сообщай коды. Жалоба направляется команде Радара. В ней сохраняются Telegram ID, ссылка, причина, время, необязательный текст и идентификатор фото в Telegram. Один аккаунт может сообщить об одной ссылке один раз за 30 дней. Для ограничения повторов учитывается число отправок.

Удали со скриншота имена, лица, контакты, реквизиты и другие личные данные. Не отправляй документы и чужую переписку целиком. Материалы доступны сотрудникам с правом проверки. В черновик для площадки входят публичная ссылка и категории причин без твоего имени, комментариев и фото. Решение принимает человек.

Кнопка связана с ID чата и ссылкой до семи дней с показа. Жалобы и привязки фото удаляются из рабочей базы через 30 дней при почасовой очистке или через /delete. Копии и переписка Telegram существуют отдельно. Сведения о проверке и публичном профиле на площадке хранятся до 90 дней с последнего действия. Блокировка ссылки может сохраняться дольше, пока её не снимут. При сохранении в избранное возможно разовое предупреждение об опасности. Вопросы и пересмотр — /support."""
SCHEMA = """
CREATE TABLE IF NOT EXISTS shown31(token TEXT PRIMARY KEY,chat INTEGER,url TEXT,at INTEGER);
CREATE TABLE IF NOT EXISTS cases31(
 id INTEGER PRIMARY KEY AUTOINCREMENT,url TEXT UNIQUE,site TEXT,title TEXT,
 state TEXT,updated INTEGER,assigned INTEGER DEFAULT 0,entity TEXT DEFAULT '',
 result TEXT DEFAULT '',sent INTEGER DEFAULT 0,confirmed INTEGER DEFAULT 0, warned INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS flags31(
 id INTEGER PRIMARY KEY AUTOINCREMENT,cid INTEGER,chat INTEGER,reason INTEGER,comment TEXT,photo TEXT,at INTEGER,active INTEGER DEFAULT 1,UNIQUE(cid,chat));
CREATE TABLE IF NOT EXISTS rate31(chat INTEGER,at INTEGER);
CREATE TABLE IF NOT EXISTS warn31(cid INTEGER,chat INTEGER,due INTEGER,status TEXT,PRIMARY KEY(cid,chat));
CREATE INDEX IF NOT EXISTS shownchat31 ON shown31(chat,url);
CREATE INDEX IF NOT EXISTS flagchat31 ON flags31(chat,at);
CREATE INDEX IF NOT EXISTS review31 ON cases31(state,updated);
CREATE INDEX IF NOT EXISTS entity31 ON cases31(site,entity);
CREATE INDEX IF NOT EXISTS next31 ON warn31(status,due);
CREATE VIEW IF NOT EXISTS visible31 AS SELECT * FROM jobs WHERE NOT EXISTS(
 SELECT 1 FROM cases31 c WHERE c.url=jobs.url AND c.state IN ('hidden','blocked'));
"""


def stamp(t):
    return time.strftime("%d.%m %H:%M", time.localtime(t))


def btn(label, action):
    return dict(text=label, callback_data="z:" + action)


def single(label, action):
    return [btn(label, action)]


def now():
    return int(time.time())


def reason(i):
    return REASONS[i].split(" ", 1)[1]


def normalize_entity(s):
    s = s.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{1,60}", s):
        return s
    u = urlsplit(s)
    if (
        u.scheme != "https"
        or not u.hostname
        or "." not in u.hostname
        or u.username
        or u.password
        or u.port
        or not u.path.strip("/")
        or len(s) > 250
        or re.search(r'[\s<>\\"]', s)
    ):
        raise ValueError()
    return "https://" + u.hostname + u.path.rstrip("/")


class Safety:
    def init31(self):
        self.db.executescript(SCHEMA)
        self.proofs31 = {}

    def card31(self, c, url):
        token = self.scalar(
            "select token from shown31 where chat=? and url=? and at>=?",
            c,
            url,
            now() - 6 * DAY,
        )
        if token:
            return single("🚩 Пожаловаться на вакансию", "flag:" + token)
        token = secrets.token_hex(8)
        self.sql("insert into shown31 values(?,?,?,?)", (token, c, url, now()))
        return single("🚩 Пожаловаться на вакансию", "flag:" + token)

    def forget31(self, c):
        self.proofs31.pop(c, None)
        for t in ("shown31", "flags31", "rate31", "warn31"):
            self.sql("delete from " + t + " where chat=?", (c,))
        self.sql("update cases31 set assigned=0 where assigned=?", (c,))

    def clean31(self):
        t = now()
        self.sql("delete from shown31 where at<?", (t - 7 * DAY,))
        self.sql("delete from rate31 where at<?", (t - DAY,))
        self.sql("delete from flags31 where at<?", (t - 30 * DAY,))
        self.sql("delete from warn31 where due<?", (t - 7 * DAY,))
        self.sql(
            "update cases31 set state='clear',updated=? where state in ('new','review','hidden') and not exists(select 1 from flags31 where cid=cases31.id and active=1)",
            (t,),
        )
        self.sql(
            "insert or ignore into removed select url from cases31 where state='blocked' and updated<?",
            (t - 90 * DAY,),
        )
        for (j,) in self.sql(
            "select jobs.id from jobs join cases31 using(url) where state='blocked' and updated<?",
            (t - 90 * DAY,),
        ).fetchall():
            self.dropjob(j)
        self.sql("delete from cases31 where updated<?", (t - 90 * DAY,))
        for c, v in list(self.proofs31.items()):
            if v[0] < t:
                self.proofs31.pop(c, None)

    def mute31(self, url):
        self.sql(
            "delete from queue where job in(select id from jobs where url=?)", (url,)
        )

    def total31(self, i):
        return self.scalar("select count(*) from flags31 where cid=? and active=1", i)

    def alert31(self, i, n, site, title, why, status):
        import core

        if not core.owner():
            return
        try:
            self.api(
                "sendMessage",
                chat_id=core.owner(),
                text=f"🚩 Проверка №{i} · {site}\n{title[:140]}\n{REASONS[why]}\nРазных аккаунтов · {n}\n{STATE[status]}",
                reply_markup={"inline_keyboard": [single("Проверить", f"case:{i}")]},
                link_preview_options={"is_disabled": True},
            )
        except core.TelegramError:
            pass

    def safety31(self, c, op, p, val, m, approved, show, prompt, confirm):
        import core

        t = now()
        if op == "safetyinfo":
            self.edit = None
            self.photo = False
            return show(INFO)
        if op in PUBLIC31:
            # The token is issued in an actual card and is tied to this chat.
            key, _, num = p.partition(":")
            if op == "submit":
                data = self.proofs31.pop(c, None)
                if not data or data[0] < t or data[1] != p:
                    return show("Предпросмотр устарел. Открой карточку заново.")
                _, _, key, why, comment, photo = data
            row = self.sql(
                "select j.url,j.source,j.title from shown31 s join visible31 j using(url) where s.token=? and s.chat=? and s.at>=?",
                (key, c, t - 7 * DAY),
            ).fetchone()
            if not row:
                return show(
                    "Карточка устарела или снята с показа. Открой вакансию заново. Для связи — /support."
                )
            url, site, title = row
            if self.scalar(
                "select 1 from flags31 f join cases31 x on f.cid=x.id where f.chat=? and x.url=?",
                c,
                url,
            ):
                return show(
                    "Мы уже получили твоё сообщение по этой ссылке. Дополнения — /support."
                )
            if (
                self.scalar(
                    "select count(*) from rate31 where chat=? and at>=?", c, t - DAY
                )
                >= 5
            ):
                return show("Лимит — пять жалоб за сутки. Срочные вопросы — /support.")
            if op == "flag":
                self.edit = None
                self.photo = False
                return show(
                    "🚩 <b>Что не так?</b>\n"
                    + esc(title[:120])
                    + "\n"
                    + esc(site)
                    + " · "
                    + esc(urlsplit(url).hostname or site),
                    [
                        single(label, f"reason:{key}:{i}")
                        for i, label in enumerate(REASONS)
                    ]
                    + [single("О данных и проверке", "safetyinfo")],
                )
            if op != "submit":
                why = int(num)
                if not 0 <= why < len(REASONS):
                    raise ValueError()
                if op == "reason":
                    self.flow[c] = (t + 600, "evidence:" + p)
                    return show(
                        REASONS[why]
                        + "\n\nПришли текст до 700 знаков или одно фото с подписью. Скрой имена, лица, контакты, реквизиты и коды. Не отправляй документы. У тебя 10 минут. Для отмены — /menu.",
                        (
                            [single("Без комментария и фото", "plain:" + p)]
                            if why != 8
                            else []
                        ),
                    )
                if op == "evidence" and val is None:
                    return show("Повтори выбор причины.")
                pics = m.get("photo") if op == "evidence" else None
                photo = pics[-1]["file_id"] if pics else ""
                comment = (m.get("caption", "") if pics else val or "").strip()
                if len(comment) > 700 or (
                    not comment and (why == 8 or not photo and op == "evidence")
                ):
                    return prompt(
                        "evidence:" + p,
                        "Нужен текст до 700 знаков или фото. Для «Другое» опиши причину.",
                    )
                ident = secrets.token_hex(8)
                self.proofs31[c] = (t + 600, ident, key, why, comment, photo)
                return show(
                    "<b>Проверить жалобу</b>\n"
                    + esc(title[:120])
                    + " · "
                    + esc(site)
                    + "\n"
                    + REASONS[why]
                    + "\n"
                    + esc(comment)
                    + ("\n📎 Одно фото" if photo else "")
                    + "\n\nПередай только обезличенные материалы. Команда Радара увидит жалобу. ID аккаунта, причина, комментарий и ссылка на фото в Telegram хранятся до 30 дней в рабочей базе. Площадке материалы автоматически не отправляются. /safety · /delete",
                    [
                        single("Отправить на проверку", "submit:" + ident),
                        [core.btn("Отменить", "home")],
                    ],
                )
            self.sql(
                "insert or ignore into cases31(url,site,title,state,updated) values(?,?,?,'new',?)",
                (url, site, title, t),
            )
            i, status = self.sql(
                "select id,state from cases31 where url=?", (url,)
            ).fetchone()
            self.sql(
                "insert into flags31(cid,chat,reason,comment,photo,at) values(?,?,?,?,?,?)",
                (i, c, why, comment, photo, t),
            )
            self.sql("insert into rate31 values(?,?)", (c, t))
            n = self.total31(i)
            if status == "clear":
                status = "new"
                self.sql(
                    "update cases31 set title=?,site=?,assigned=0 where id=?",
                    (title, site, i),
                )
            if n >= 3:
                status = "hidden"
                self.mute31(url)
            self.sql("update cases31 set state=?,updated=? where id=?", (status, t, i))
            self.alert31(i, n, site, title, why, status)
            return show(
                f"Спасибо! Проверка №{i}. Мы получили сообщение. До выяснения обстоятельств не переводи деньги и не сообщай коды."
            )
        if op == "safety":
            lines = [
                "<b>🛡 Безопасный поиск</b>",
                "Жалобы за 30 дней · "
                + str(self.scalar("select count(*) from flags31")),
            ]
            lines += [
                label
                + " · "
                + str(self.scalar("select count(*) from cases31 where state=?", status))
                for status, label in STATE.items()
            ]
            lines += [
                "Подтверждено сейчас · "
                + str(self.scalar("select count(*) from cases31 where confirmed>0")),
                "Передано площадкам · "
                + str(self.scalar("select count(*) from cases31 where sent>0")),
                "Удалено площадками · "
                + str(
                    self.scalar("select count(*) from cases31 where result='removed'")
                ),
                "\nСчётчики по проверкам в базе. Результат площадки отмечает администратор.",
            ]
            return show(
                "\n".join(lines),
                [
                    single("🔎 Очередь проверки", "inbox:open:0"),
                    single("Все проверки", "inbox:all:0"),
                    single("Повторные нарушения", "entities:0"),
                ],
            )
        if op in ("inbox", "entities", "history"):
            kind, _, page = p.partition(":")
            start = max(0, min(1000000, int(page or "0")))
            base = "inbox:" + kind
            q = "select id,title,state,(select count(*) from flags31 where cid=x.id and active=1) n from cases31 x"
            args = ()
            if op == "history":
                row = self.sql(
                    'select site,entity from cases31 where id=? and entity!=""',
                    (int(kind),),
                ).fetchone()
                if not row:
                    return show("Профиль не привязан.")
                q += " where site=? and entity=?"
                args = row
                base = "history:" + kind
            elif op == "entities":
                q = "select max(id),site||' · '||entity,'blocked',count(*) as n from cases31 where entity<>'' and confirmed>0 group by site,entity having count(*)>=2"
                base = "entities:list"
            elif kind == "open":
                q += " where state in ('new','review','hidden')"
            data = self.sql(
                q + " order by n desc,id desc limit 9 offset ?", (*args, start)
            ).fetchall()
            rows = [
                single(
                    f"№{j} · {n} · {title[:35]}",
                    ("history:" if op == "entities" else "case:") + str(j),
                )
                for j, title, state, n in data[:8]
            ]
            if start:
                rows.append(single("‹ Назад", base + ":" + str(start - 8)))
            if len(data) > 8:
                rows.append(single("Далее ›", base + ":" + str(start + 8)))
            return show(
                (
                    (
                        "Две и более подтверждённые вакансии одного профиля"
                        if op == "entities"
                        else "№ проверки · активных жалоб · название"
                    )
                    if rows
                    else "Список пуст."
                ),
                rows + [single("🛡 Безопасность", "safety")],
            )
        code, _, suffix = p.partition(":")
        i = int(code)
        r = self.sql(
            "select url,site,title,state,assigned,entity,result,sent,confirmed,warned,updated from cases31 where id=?",
            (i,),
        ).fetchone()
        if not r:
            return show("Проверка недоступна.")
        (
            url,
            site,
            title,
            status,
            assigned,
            entity,
            result,
            sent,
            confirmed,
            warned,
            updated,
        ) = r
        n = self.total31(i)
        revision = (r, n, self.scalar("select max(id) from flags31 where cid=?", i))
        if approved:
            if not isinstance(val, tuple) or val[0] != revision:
                return show(
                    "За время подтверждения проверка изменилась. Открой её ещё раз.",
                    [single("Обновить", f"case:{i}")],
                )
            val = val[1]
        back = single("‹ К проверке", f"case:{i}")
        if op == "case":
            rows = [
                [
                    btn("📎 Материалы", f"proof:{i}:0"),
                    {"text": "Оригинал ↗", "url": url},
                ]
            ]
            if status in ("new", "review", "hidden"):
                rows.append(
                    [
                        btn("Взять на проверку", f"take:{i}"),
                        btn("Отклонить все", f"reject:{i}"),
                    ]
                )
                if status != "hidden":
                    rows.append(single("Временно скрыть", f"hide:{i}"))
                if self.lvl(c) >= 2:
                    rows.append(single("Подтвердить и заблокировать", f"block:{i}"))
            if status == "blocked" and self.lvl(c) >= 2:
                rows.append(single("Пересмотреть и снять блокировку", f"restore31:{i}"))
            if self.lvl(c) >= 2:
                if status in ("blocked", "hidden") and not warned:
                    rows.append(single("Предупредить сохранивших", f"warn:{i}"))
                rows.append(
                    [
                        btn("Профиль работодателя", f"entity:{i}"),
                        btn("Итог площадки", f"outcome:{i}"),
                    ]
                )
                if entity:
                    rows.append(single("Отвязать профиль", f"unlink31:{i}"))
            if entity:
                rows.append(single("История профиля", f"history:{i}"))
            rows += [
                single("Подготовить обращение", f"draft:{i}"),
                single("🛡 Безопасность", "safety"),
            ]
            counts = Counter(
                reason(x)
                for x, in self.sql(
                    "select reason from flags31 where cid=? and active=1", (i,)
                )
            )
            lines = [
                f"<b>№{i} · {STATE[status]}</b>",
                esc(site) + " · " + esc(title[:150]),
                stamp(updated) + (" · Назначено" if assigned else ""),
                f"Разных аккаунтов с активной жалобой · {n}"
                + (" · приоритет" if n >= 2 else ""),
            ]
            lines += [f"{s} · {num}" for s, num in counts.items()]
            if entity:
                other = self.scalar(
                    "select count(*) from cases31 where site=? and entity=? and confirmed>0",
                    site,
                    entity,
                )
                lines.append(
                    "Профиль · "
                    + esc(entity)
                    + f"\nПодтверждено · {other}"
                    + (" · Проверь другие вакансии этого профиля" if other >= 2 else "")
                )
            if sent:
                lines.append("Передано · " + stamp(sent))
            if result:
                lines.append(
                    "Площадка · " + ("удалила" if result == "removed" else "отклонила")
                )
            if warned:
                lines.append(
                    "Предупреждения · "
                    + ", ".join(
                        f"{key} {v}"
                        for key, v in self.sql(
                            "select status,count(*) from warn31 where cid=? group by status",
                            (i,),
                        )
                    )
                )
            if self.scalar("select 1 from removed where url=?", url):
                lines.append("Есть отдельный запрет URL в общей модерации.")
            return show("\n".join(lines), rows)
        if op == "proof":
            page = max(0, int(suffix or "0"))
            rec = self.sql(
                "select id,reason,comment,photo,at,active from flags31 where cid=? order by id limit 2 offset ?",
                (i, page),
            ).fetchall()
            if not rec:
                return show("Материалы отсутствуют или истёк срок хранения.", [back])
            fid, why, comment, photo, at, active = rec[0]
            lines = [
                f"<b>Материал {page+1} · {stamp(at)}</b>",
                REASONS[why],
                esc(comment or "Без комментария"),
            ]
            if photo:
                try:
                    self.api(
                        "sendPhoto",
                        photo=photo,
                        chat_id=c,
                        protect_content=True,
                        caption=f"Проверка №{i} · материал {fid}",
                    )
                except core.TelegramError:
                    lines.append("Фото недоступно.")
            rows = []
            if active and status in ("new", "review", "hidden"):
                rows.append(single("Отклонить эту жалобу", f"discard:{i}:{fid}"))
            if not active:
                lines.append("Отклонена")
            if page:
                rows.append(single("‹ Назад", f"proof:{i}:{page-1}"))
            if len(rec) > 1:
                rows.append(single("Далее ›", f"proof:{i}:{page+1}"))
            self.edit = None
            self.photo = False
            return show("\n".join(lines), rows + [back])
        if op == "draft":
            counts = Counter(
                reason(x)
                for x, in self.sql(
                    "select reason from flags31 where cid=? and active=1", (i,)
                )
            )
            if not counts:
                return show("Активных жалоб нет. Пересмотри материалы.", [back])
            draft = (
                f"Здравствуйте!\n\nПросим проверить объявление на площадке {site}.\n{url}\n\nВ сервис «Радар» поступили сообщения пользователей по следующим причинам.\n"
                + "\n".join("• " + s for s in counts)
                + "\n\nЭти сведения требуют проверки. Просим проверить публикацию и при наличии нарушений принять меры. Будем благодарны за информацию о результате.\n\nАдминистрация «Радара»"
            )
            return show(
                "Черновик · проверь ссылку и текст перед копированием. Ничего не отправлено.\n\n<pre>"
                + esc(draft)
                + "</pre>",
                [back],
            )
        if op == "outcome":
            return show(
                "Отметь фактическое действие. Бот ничего не отправляет.",
                [
                    single("Я отправил обращение", f"sent31:{i}"),
                    single("Площадка удалила", f"removed31:{i}"),
                    single("Площадка отклонила", f"no31:{i}"),
                    back,
                ],
            )
        questions = {
            "hide": "Убрать из выдачи до окончания проверки?",
            "reject": "Отклонить все текущие жалобы и разрешить показ?",
            "discard": "Отклонить только эту жалобу?",
            "block": "Подтвердить нарушение и заблокировать ссылку?",
            "restore31": "Снять блокировку по жалобам и закрыть проверку?",
            "sent31": "Обращение уже отправлено вручную?",
            "removed31": "Площадка действительно удалила объявление? Ссылка будет скрыта.",
            "no31": "Площадка отклонила обращение?",
            "unlink31": "Отвязать профиль?",
        }
        if op == "entity":
            if val is None:
                return prompt(
                    "entity:" + code,
                    "Сверь оригинал. Введи только публичный ID или HTTPS-ссылку на профиль работодателя на этой площадке. Без ФИО, телефона и почты.",
                )
            entity = normalize_entity(val)
            questions[op] = "Связать с профилем на " + esc(site) + "?\n" + esc(entity)
        if op == "warn":
            if warned or status not in ("blocked", "hidden"):
                return show("Отправка недоступна или уже запущена.", [back])
            audience = self.sql(
                "select f.chat from fav f join jobs j on j.id=f.job join people u on u.chat=f.chat where j.url=? and u.blocked=0 and u.ban<=? and u.terms=?",
                (url, t, self.version()),
            ).fetchall()
            if not audience:
                return show("Подходящих получателей нет.", [back])
            if approved and val != sorted(audience):
                return show("Список получателей изменился. Подтверди заново.", [back])
            val = sorted(audience)
            questions[op] = (
                f"Отправить одно предупреждение сохранившим ({len(audience)})? Без ссылок и данных заявителей. Учитываются тихие часы."
            )
        if op in questions and not approved:
            return confirm(op + ":" + p, questions[op], (revision, val))
        if op in ("take", "hide", "reject", "discard", "block") and status not in (
            "new",
            "review",
            "hidden",
        ):
            return show("Проверка завершена. Обнови карточку.", [back])
        if op == "take" and status == "hidden" and assigned == c:
            return show("Проверка уже у тебя.", [back])
        if op == "take":
            if assigned and assigned != c and self.lvl(c) < 2 and self.lvl(assigned):
                return show("Проверка уже назначена.", [back])
            self.sql(
                "update cases31 set assigned=?,state=case when state='new' then 'review' else state end where id=?",
                (c, i),
            )
        elif op == "hide":
            self.sql("update cases31 set state='hidden' where id=?", (i,))
        elif op == "block":
            self.sql(
                "update cases31 set state='blocked',confirmed=? where id=?", (t, i)
            )
        elif op in ("reject", "restore31"):
            if op == "restore31" and status != "blocked":
                return show("Статус изменился.", [back])
            self.sql("update flags31 set active=0 where cid=?", (i,))
            self.sql(
                "update cases31 set state='clear',confirmed=0,assigned=0 where id=?",
                (i,),
            )
            self.sql(
                "update warn31 set status='отмена' where cid=? and status='в очереди'",
                (i,),
            )
        elif op == "discard":
            self.sql(
                "update flags31 set active=0 where cid=? and id=?", (i, int(suffix))
            )
            if not self.total31(i):
                self.sql("update cases31 set state='clear',assigned=0 where id=?", (i,))
        elif op in ("entity", "unlink31"):
            self.sql(
                "update cases31 set entity=? where id=?",
                (entity if op == "entity" else "", i),
            )
        elif op == "sent31":
            self.sql("update cases31 set sent=? where id=?", (t, i))
        elif op in ("no31", "removed31"):
            self.sql(
                "update cases31 set result=? where id=?",
                ("removed" if op == "removed31" else "no", i),
            )
            if op == "removed31":
                self.sql("update cases31 set state='blocked' where id=?", (i,))
        elif op == "warn":
            self.db.executemany(
                "insert or ignore into warn31 values(?,?,?,'в очереди')",
                [(i, x, t) for x, in audience],
            )
            self.sql("update cases31 set warned=? where id=?", (t, i))
        else:
            return show("Команда недоступна.")
        if op in ("block", "hide", "removed31"):
            self.mute31(url)
        self.sql("update cases31 set updated=? where id=?", (t, i))
        self.audit(c, f"Проверка №{i} · {op}")
        if (
            op in ("block", "entity")
            and entity
            and self.scalar(
                "select count(*) from cases31 where site=? and entity=? and confirmed>0",
                site,
                entity,
            )
            >= 2
        ):
            return show(
                "У этого профиля уже несколько подтверждённых нарушений. Проверь другие публикации.",
                [single("История", f"history:{i}"), back],
            )
        return show("Сохранено.", [back])

    def notify31(self):
        import core

        if self.meta("maintenance"):
            return False
        r = self.sql(
            "select w.cid,w.chat,x.url,x.title,x.site,x.state from warn31 w join cases31 x on w.cid=x.id where w.status='в очереди' and w.due<=? order by w.due limit 1",
            (now(),),
        ).fetchone()
        if not r:
            return False
        i, c, url, title, site, status = r

        def update(label, due=0):
            self.sql(
                "update warn31 set status=?,due=? where cid=? and chat=?",
                (label, due or now(), i, c),
            )

        with self.db:
            if (
                status not in ("hidden", "blocked")
                or not self.accepted(c)
                or self.blocked(c)
                or not self.scalar(
                    "select 1 from fav f join jobs j on j.id=f.job join people u using(chat) where j.url=? and f.chat=? and u.blocked=0",
                    url,
                    c,
                )
            ):
                update("отмена")
                return True
            wake = core.quiet_until(now(), *self.options22(c)[:3])
            if wake:
                update("в очереди", wake)
                return True
            update("без подтверждения")
        with self.db:
            try:
                self.api(
                    "sendMessage",
                    chat_id=c,
                    text=f"⚠️ Радар · Предупреждение безопасности\n\nОбъявление из избранного «{title[:110]}» ({site}) снято с показа. Не переводи деньги и не отправляй документы до выяснения обстоятельств. Для связи — /support.",
                    link_preview_options={"is_disabled": True},
                )
                update("отправлено")
            except core.TelegramError as ex:
                if ex.code == 429:
                    update("в очереди", now() + max(2, ex.delay))
                elif ex.code:
                    update("ошибка")
                    if ex.code == 403:
                        self.unreachable(c)
        return True
