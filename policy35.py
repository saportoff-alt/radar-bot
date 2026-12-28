"""Политика источников 3.5. Это локальные правила, не API государственных реестров."""

import re
from urllib.parse import urlsplit

# Идентификаторы кнопок постоянны и не зависят от позиции в меню.
CODES = {"ru": "Работа России", "job": "Jobicy", "fl": "FL.ru"}
LINKS = {
    "hh": ("hh.ru", "https://hh.ru/search/vacancy"),
    "sj": ("SuperJob", "https://www.superjob.ru/vacancy/search/"),
    "rab": ("Работа.ру", "https://www.rabota.ru/vacancy/"),
    "habr": ("Хабр Карьера", "https://career.habr.com/vacancies"),
    "projects": ("Проекты FL.ru", "https://www.fl.ru/projects/"),
}
COMPANIES = {
    "РЖД": "7708503727",
    "Почта России": "7724490000",
    "Сбербанк": "7707083893",
}
RETIRED = ("Freelancehunt", "Djinni")
ARCHIVED = ("Хабр Карьера", "Freelancer.com", "Arbeitnow")
BLOCK = re.compile(
    r"(?<![a-z0-9-])(?:freelancehunt\.com|djinni\.co)(?![a-z0-9-])", re.I
)
HOSTS = {
    "Работа России": {"trudvsem.ru"},
    "Jobicy": {"jobicy.com"},
    "FL.ru": {"www.fl.ru", "fl.ru"},
}
REGISTRY = "https://minjust.gov.ru/ru/pages/perechen-inostrannyh-i-mezhdunarodnyh-organizacij-deyatelnost-kotoryh-priznana-nezhelatelnoj-na-territorii-rossijskoj-federacii/"
RKN = "https://blocklist.rkn.gov.ru/"


def banned(s):
    return bool(BLOCK.search(s or ""))


def excluded(row):
    url, source, _, title, body = row[:5]
    if source in RETIRED or any(banned(s) for s in (url, title, body)):
        return True
    try:
        u = urlsplit(url)
        if (
            u.scheme != "https"
            or not u.hostname
            or u.username is not None
            or re.search(r'[\s\\<>"]', url)
        ):
            return True
        if source == "Редакция":
            return False
        return u.netloc.lower() not in HOSTS.get(source, ())
    except ValueError:
        return True


def link_on(bot, code):
    return code in LINKS and bot.cfg("link35_" + code) == LINKS[code][1]


def migrate(db):
    # В одной транзакции с очисткой зависимых записей. Не затрагиваем дела модерации.
    db.create_function("banned35", 1, banned)
    db.execute("DROP VIEW IF EXISTS visible31")
    db.execute(
        """CREATE VIEW visible31 AS SELECT * FROM jobs j
        WHERE j.source NOT IN ('Freelancehunt','Djinni','Хабр Карьера','Freelancer.com','Arbeitnow')
        AND (j.source!='FL.ru' OR EXISTS(SELECT 1 FROM config WHERE name='permit35_fl' AND val='1'))
        AND j.url NOT IN (SELECT url FROM removed WHERE url IS NOT NULL)
        AND NOT EXISTS(SELECT 1 FROM config WHERE name='off'||j.source AND val='1')
        AND NOT EXISTS(SELECT 1 FROM cases31 c WHERE c.url=j.url AND c.state IN ('hidden','blocked'))"""
    )
    db.execute("""DELETE FROM jobs WHERE lower(source) IN ('freelancehunt','djinni')
        OR banned35(url)""")
    for t in ("fav", "seen22", "queue"):
        db.execute(f"DELETE FROM {t} WHERE job NOT IN (SELECT id FROM jobs)")
    db.execute(
        "INSERT OR IGNORE INTO removed SELECT url FROM jobs WHERE banned35(title) OR banned35(body)"
    )
    db.execute("DELETE FROM shown31 WHERE banned35(url)")
    db.execute("DELETE FROM queue WHERE job NOT IN (SELECT id FROM visible31)")
    db.execute(
        "UPDATE casts SET status='cancel' WHERE status='ready' AND (banned35(url) OR banned35(body))"
    )
    for site in RETIRED + ARCHIVED:
        for t in ("received", "state", "schedule"):
            db.execute(f"DELETE FROM {t} WHERE source=?", (site,))
        db.execute("DELETE FROM muted WHERE name=?", (site,))
    if not db.execute("SELECT 1 FROM config WHERE name='migrated35'").fetchone():
        db.execute("DELETE FROM lists23")
        db.execute("INSERT INTO config VALUES('migrated35','1')")
