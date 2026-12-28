"""Фильтр места работы. Храним только выбранные названия, без координат."""

import re
from functools import lru_cache
from hashlib import blake2s

SCHEMA = """CREATE TABLE IF NOT EXISTS geo34(
chat INTEGER PRIMARY KEY, active INTEGER, country TEXT, region TEXT, district TEXT, town TEXT);"""
LABELS = ("Страна", "Область, край, республика", "Район, округ", "Город, село, посёлок")
TOWN = r"город|г|село|с|пос[её]лок(?: городского типа)?|пос|пгт|п|деревня|дер|д|станица|хутор|аул|рабочий пос[её]лок|рп|ст-ца"
DIST = r"муниципальный район|район|р-н|муниципальный округ|городской округ|г\.о\."
REG = r"область|обл|край|республика|респ|автономный округ|автономная область|ао"
COUNTRIES = {}
for group in (
    "Россия|РФ|Russia|Russian Federation",
    "Беларусь|Belarus|Белоруссия",
    "Казахстан|Kazakhstan",
    "Германия|Germany|Deutschland",
    "США|USA|United States|US",
    "Великобритания|UK|United Kingdom",
    "Канада|Canada",
    "Украина|Ukraine",
    "Армения|Armenia",
    "Кыргызстан|Kyrgyzstan|Киргизия",
    "Узбекистан|Uzbekistan",
    "Грузия|Georgia",
    "Франция|France",
    "Польша|Poland",
    "Индия|India",
    "Испания|Spain",
    "Австралия|Australia",
):
    for alias in group.split("|"):
        COUNTRIES[alias.casefold()] = group.split("|")[0]


def trim(s, pattern):
    return re.sub(
        rf"^(?:{pattern})(?:\.\s*|\s+)|\s+(?:{pattern})\.?$", "", s, flags=re.I
    ).strip()


def name(i, s):
    s = " ".join(s.split()).strip(" .,")
    if i == 0:
        return COUNTRIES.get(s.casefold(), s)
    if i == 1:
        s = re.sub(r"\bобл\.?$", "область", s, flags=re.I)
        s = re.sub(r"^респ\.?\s+", "Республика ", s, flags=re.I)
    return trim(s, TOWN if i != 2 else DIST)


def key(i, s):
    s = name(i, s).casefold().replace("ё", "е")
    return trim(s, REG) if i == 1 else s


def valid(s):
    return (
        0 < len(s) <= 64
        and any(ch.isalpha() for ch in s)
        and all(ch.isalnum() or ch in " .-’'()–" for ch in s)
        and s.casefold()
        not in {
            "remote",
            "worldwide",
            "anywhere",
            "удаленно",
            "удалённо",
            "европа",
            "europe",
            "emea",
            "asia",
            "весь мир",
        }
    )


def address(raw, base=("", "", "", ""), country_list=False):
    """Один адрес за раз, чтобы не объединять район и город из разных адресов."""
    country, region, district, town = base
    for part in re.split("[,;]", raw):
        p = " ".join(part.split()).strip(" .")
        if not valid(p):
            continue
        if p.casefold() in COUNTRIES or country_list:
            country = name(0, p)
        elif re.match(
            r"^(?:ул|улица|проспект|пр-кт|пер|дом|корпус|шоссе|переулок|мкр|офис|территория|квартал|проезд|площадь|набережная)\b",
            p,
            re.I,
        ):
            break
        elif trim(p, DIST) != p:
            district = name(2, p)
        elif trim(p, REG) != p or (
            region
            and key(1, p) == key(1, region)
            and key(1, p) not in ("москва", "санкт-петербург", "севастополь")
        ):
            region = region or name(1, p)
        elif (
            not town
            and not p[0].isdigit()
            and not re.fullmatch(r"д\.?\s*\d.*", p, re.I)
        ):
            town = name(3, p)
    if key(1, region) in ("москва", "санкт-петербург", "севастополь") and not town:
        town = name(1, region)
    return country, region, district, town


def marker(places):
    tag_index = {"Страна": 0, "Регион": 1, "Район": 2, "Нас. пункт": 3}
    lines = []
    for place in places:
        line = "📍 " + " · ".join(
            f"{tag} {v}"
            for tag, v in zip(("Страна", "Регион", "Район", "Нас. пункт"), place)
            if valid(v) and key(tag_index[tag], v)
        )
        if line != "📍 " and line not in lines:
            lines.append(line)
    return "".join(x + "\n" for x in lines[:5])


def russian(region, addresses, clean):
    if isinstance(addresses, dict):
        addresses = addresses.get("address")
    if isinstance(addresses, (dict, str)):
        addresses = [addresses]
    base = ("Россия", name(1, clean(region or "")), "", "")
    places = []
    for a in (addresses if isinstance(addresses, list) else [])[:20]:
        raw = a.get("location") if isinstance(a, dict) else a
        if isinstance(raw, str):
            places.append(address(clean(raw), base))
    return marker(places or [address("", base)])


def abroad(site, loc):
    if not loc:
        return ""
    if site == "Jobicy":
        return marker(address(p, country_list=True) for p in re.split("[,;/]", loc))
    return marker([address(loc)])


@lru_cache(maxsize=6000)
def places(site, body):
    out = []
    for line in body.splitlines()[:7]:
        if line.startswith("📍 "):
            parts = line[2:].split(" · ")
            row = tuple(
                next((s[len(t) :] for s in parts if s.startswith(t)), "")
                for t in ("Страна ", "Регион ", "Район ", "Нас. пункт ")
            )
            if any(row):
                out.append(row)
    if out:
        return tuple(out)
    if site == "Работа России":
        chunks = body.split("\n")[0].split(" · ")
        r = chunks[1] if len(chunks) > 1 else ""
        known = trim(r, REG) != r or name(1, r).casefold() in (
            "москва",
            "санкт-петербург",
            "севастополь",
        )
        return (address("", ("Россия", name(1, r) if known else "", "", "")),)
    fields = [""] * 4
    for match in re.finditer(
        r"(?im)^(страна|регион|район|город|село|посёлок|деревня|место работы|локация|адрес|location)\s*:\s*([^\n;|]{1,140})(?=$|[;|])",
        body,
    ):
        label, v = match.groups()
        i = {
            "страна": 0,
            "регион": 1,
            "район": 2,
            "город": 3,
            "село": 3,
            "посёлок": 3,
            "деревня": 3,
        }.get(label.lower())
        if i is None:
            out.append(address(v))
        elif valid(v.strip()):
            fields[i] = name(i, v)
    if any(fields):
        out.append(tuple(fields))
    return tuple(out)


def allows(pref, row):
    if not pref[0]:
        return True
    return any(
        all(
            not wanted or key(i, wanted) == key(i, part[i])
            for i, wanted in enumerate(pref[1:])
        )
        for part in places(row[1], row[4])
    )


def get(bot, c):
    return bot.sql(
        "SELECT active,country,region,district,town FROM geo34 WHERE chat=?", (c,)
    ).fetchone() or (0, "", "", "", "")


def save(bot, c, on, values):
    bot.sql(
        "REPLACE INTO geo34 VALUES(?,?,?,?,?,?)", (c, int(on and any(values)), *values)
    )
    bot.sql("DELETE FROM lists23 WHERE chat=?", (c,))


def token(values):
    return blake2s(repr(values).encode(), digest_size=8).hexdigest()


def screen(bot, c, action, text, mode, btn, home, now):
    on, *values = get(bot, c)
    note = ""
    if mode.startswith("geo:") and not action:
        action = mode
    parts = action.split(":")
    op = parts[1] if len(parts) > 1 else ""
    back = [btn("‹ Местоположение", "geo")]
    if (
        op in ("list", "type", "input", "pick", "clear")
        and len(parts) >= 3
        and parts[2] in ("0", "1", "2", "3")
    ):
        i = int(parts[2])
        prefix = values[:i]
        selected = ""
        if op in ("type", "input"):
            if op == "input" and not text.startswith("/") and len(text) <= 80:
                selected = name(i, text)
            if not valid(selected) or not key(i, selected):
                bot.sql("UPDATE users SET mode=? WHERE chat=?", (f"geo:input:{i}", c))
                return bot.say(
                    c,
                    f"📍 <b>{LABELS[i]}</b>\n\nВведи одно название до 64 символов без улицы и номера дома. Например, <b>{('Россия','Свердловская область','Сысертский район','Кашино')[i]}</b>.",
                    [back, home],
                )
        elif op != "clear":
            options = {}
            since = now() - int(bot.cfg("days", 7)) * 86400
            for site, body in bot.sql(
                "SELECT source,body FROM visible31 WHERE stamp>=?", (since,)
            ):
                for loc in places(site, body):
                    v = loc[i]
                    if (
                        valid(v)
                        and key(i, v)
                        and all(
                            not x or key(j, x) == key(j, loc[j])
                            for j, x in enumerate(prefix)
                        )
                    ):
                        options[key(i, v)] = v
            choices = sorted(options.values(), key=str.casefold)
            if op == "pick":
                selected = next(
                    (v for v in choices if token((prefix, i, v)) == parts[-1]), ""
                )
            if not selected:
                page = (
                    int(parts[-1])
                    if len(parts) == 4 and parts[-1].isdigit() and len(parts[-1]) < 6
                    else 0
                )
                if page * 8 >= len(choices):
                    page = 0
                keys = [[btn("✍️ Ввести вручную", f"geo:type:{i}")]]
                if values[i]:
                    keys.append(
                        [btn("Снять выбор и очистить уровни ниже", f"geo:clear:{i}")]
                    )
                keys.extend(
                    [btn(v, f"geo:pick:{i}:" + token((prefix, i, v)))]
                    for v in choices[page * 8 : page * 8 + 8]
                )
                nav = [
                    btn(t, f"geo:list:{i}:{p}")
                    for t, p in (("‹ Назад", page - 1), ("Ещё ›", page + 1))
                    if 0 <= p * 8 < len(choices)
                ]
                if nav:
                    keys.append(nav)
                return bot.say(
                    c,
                    f"📍 <b>{LABELS[i]}</b>\n\nВариантов в объявлениях — {len(choices)}. Можно ввести своё название. Смена уровня сбросит выбор ниже.",
                    keys + [back, home],
                )
        if values[i] != selected:
            values[i:] = [selected] + [""] * (3 - i)
        save(bot, c, True, values)
    elif op == "toggle":
        if any(values):
            save(bot, c, not on, values)
        else:
            note = "Сначала выбери хотя бы одно место.\n\n"
    elif op == "reset":
        save(bot, c, False, [""] * 4)
    on, *values = get(bot, c)
    title = "✅ Только выбранное место" if on else "⬜ Только выбранное место"
    keys = [[btn(title, "geo:toggle")]]
    keys += [
        [btn(f"{label} · {values[i] or 'Любой вариант'}", f"geo:list:{i}")]
        for i, label in enumerate(LABELS)
    ]
    keys += [
        [btn(f"Показать вакансии · {len(bot.listing(c))}", "all:0")],
        [btn("Очистить место", "geo:reset"), btn("Фильтры", "filters")],
        home,
    ]
    status = "Фильтр включён" if on else "Все места"
    return bot.say(
        c,
        f"📍 <b>Местоположение · {status}</b>\n\n"
        + note
        + "Выбери один или несколько уровней. Выбор включит фильтр для ленты, поиска и уведомлений. Для одноимённых сёл укажи ещё регион и район.\n\nОбъявления без выбранных данных не попадут в подборку. Сними галочку, чтобы видеть все места и сохранить свой выбор.",
        keys,
    )


def strip_places(body):
    return re.sub(r"(?m)^📍 (?:Страна|Регион|Район|Нас\. пункт) [^\n]*\n?", "", body)


def display(site, body):
    clean = strip_places(body)
    if clean == body:
        return "", body
    labels = []
    for loc in places(site, body):
        label = ", ".join(dict.fromkeys(x for x in reversed(loc) if x))
        if label and label not in labels:
            labels.append(label)
    return "📍 " + " / ".join(labels), clean
