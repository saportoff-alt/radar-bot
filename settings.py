"""Фильтры ленты, общие для поиска и уведомлений."""

import geo
import re
from functools import lru_cache
from catalog import PROJECTS, RUSSIA

RU_SITES = {RUSSIA, "FL.ru", "Хабр Карьера"}
LANGS = {"any": "Все языки", "ru": "Русский", "en": "Английский", "other": "Другие"}
KINDS = {"all": "Всё", "job": "Вакансии", "task": "Заказы"}
RATES = {0: "Сразу", 900: "15 минут", 3600: "1 час", 10800: "3 часа", 86400: "24 часа"}
MONEY = re.compile(
    r'(?<![\d.,])(?:(от|до)\s*)?(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d{1,9})\s*(тыс\.?|[кk])?\s*(?:[«"]?(?:₽|руб(?:лей|ля|ль)?\.?|rub)(?![a-zа-я]))',
    re.I,
)


def rub(n):
    return f"{n:,}".replace(",", " ") + " ₽"


@lru_cache(maxsize=5000)
def facts(source, title, body):
    sample = (title + " " + geo.strip_places(body)[:600]).lower()
    cyr = len(re.findall(r"[а-яё]", sample))
    latin = len(re.findall("[a-z]", sample))
    if cyr > latin * 0.6 and cyr >= 3:
        lang = "other" if re.search("[іїєґ]", sample) else "ru"
    elif latin >= 3:
        german = re.search(
            r"\b(und|für|deine|unser|wir|ein|eine|mit|auf|der|die|das|gesucht)\b|[äöüß]",
            sample,
        )
        lang = "other" if german else "en"
    else:
        lang = "other"
    if source == RUSSIA:
        lang = "ru"
    # Учитываем только явные суммы в рублях, без валютной конвертации.
    pay = None
    sample = re.sub(
        r"(?<![\d.,])(\d[\d ]{0,11})\s*(?:до|[-–—])\s*\d[\d ]{0,11}(?=\s*(?:₽|руб|rub))",
        r"\1",
        sample,
    )
    for m in MONEY.finditer(sample):
        before = sample[max(0, m.start() - 30) : m.start()]
        if m[1] == "до" or re.search(r"\d\s*[-–—]\s*$", before):
            continue
        if (
            m.start() > len(title)
            and source not in RU_SITES
            and not re.search(
                r"оплат|ставк|зарплат|бюджет|гонорар|цена|стоимост|платим|вознагражд",
                before,
            )
        ):
            continue
        pay = int("".join(m[2].split())) * (1000 if m[3] else 1)
        break
    return lang, pay


def accept(row, p):
    _, s, _, title, body = row[:5]
    kind = "task" if s in PROJECTS else "job"
    if p["kind"] not in ("all", kind):
        return False
    lang, pay = facts(s, title, body)
    if p["lang"] not in ("any", lang):
        return False
    floor = p[kind]
    if not floor:
        return True
    n, unit = amount(s, title, body)
    target = p["currency"] if kind == "task" else "RUB"
    if not n or target != unit:
        return bool(p["unknown"])
    return n >= floor


def order(row):
    return (row[1] not in RU_SITES, facts(row[1], row[3], row[4])[0] != "ru", -row[2])


CURRENCIES = ("RUB", "USD", "EUR", "UAH")


@lru_cache(maxsize=5000)
def amount(s, title, body):
    if s == "Freelancer.com":
        x = re.search(
            r"Budget:\s*[^\d]{0,8}([\d,.]+)(?:\s*[-–]\s*[^\d]{0,6}[\d,.]+)?\s*([A-Z]{3})\b",
            body,
        )
        if x:
            try:
                n = int(float(x[1].replace(",", "")))
                if n > 0:
                    return n, x[2]
            except (ValueError, OverflowError):
                pass
    if s == "Freelancehunt":
        x = re.search(r"[-–]\s*(\d{1,9})\s*(USD|EUR|UAH|RUB)\b", title, re.I)
        if x:
            return int(x[1]), x[2].upper()
    n = facts(s, title, body)[1]
    return (n, "RUB") if n else (None, None)
