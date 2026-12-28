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

import policy35 as policy

SOURCES = {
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
SOURCES = {s: SOURCES[s] for s in policy.CODES.values()}


from settings import accept, order, LANGS, KINDS, RATES, facts, rub
from owner import owner
from settings import CURRENCIES, amount

BANNER = Path(__file__).with_name("banner.png")


# Выгрузка Office без внешних пакетов. Все файлы создаются в памяти.
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED

OFFICE_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MIME23 = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
PER_FILE = 500
PAGE = 5


def xml23(v):
    return esc(
        re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", str(v))
    )


def brief(text, limit):
    t = " ".join(text.split())
    if len(t) <= limit:
        return t
    part = t[: limit - 1].rsplit(" ", 1)[0]
    return (part if len(part) > limit * 0.63 else t[: limit - 1]).rstrip(",. ") + "…"


def snippet23(r, n):
    location, body = geo.display(r[1], r[4])
    body = body.strip()
    if "\n" in body and r[1] != RUSSIA:
        head, body = body.split("\n", 1)
        body = body.strip() or head
    if r[1] == "FL.ru":
        body = re.sub(
            r"^(?:[^/\n]{1,45}\s*/\s*){2}(?:Видеомонтаж|Видеосъёмка|Дизайн|Копирайтинг)\s+",
            "",
            body,
            flags=re.I,
        )
    if location:
        body = location + " · " + body
    return brief(body, n) or "Подробности на площадке"


def meta23(r, zone):
    url, site, stamp, title, body, j = r
    when = time.strftime("%d.%m.%Y %H:%M", time.gmtime(stamp + zone * 60))
    pay, unit = amount(site, title, body)
    cash = (
        (rub(pay) if unit == "RUB" else f"{pay:,} {unit}".replace(",", " "))
        if pay
        else ""
    )
    kind = "Заказ" if site in PROJECTS else "Вакансия"
    return when, kind, pay, unit, cash


def rels23(records):
    body = []
    for rid, typ, target in records:
        mode = ' TargetMode="External"' if typ == "hyperlink" else ""
        body.append(
            f'<Relationship Id="rId{rid}" Type="{OFFICE_NS}/{typ}" Target="{xml23(target)}"{mode}/>'
        )
    return (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(body)
        + "</Relationships>"
    )


def package23(main, files, types):
    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_DEFLATED, compresslevel=3) as archive:
        overrides = "".join(
            f'<Override PartName="/{path}" ContentType="{mime}"/>'
            for path, mime in types.items()
        )
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
            + overrides
            + "</Types>",
        )
        archive.writestr("_rels/.rels", rels23([(1, "officeDocument", main)]))
        for path, data in files.items():
            archive.writestr(path, data)
    return out.getvalue()


def excel23(rows, zone, seen, heading, offset):
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    workbook = f'<workbook xmlns="{ns}" xmlns:r="{OFFICE_NS}"><sheets><sheet name="Радар" sheetId="1" r:id="rId1"/></sheets></workbook>'
    fonts = [
        ("1E3537", 11, False),
        ("FFFFFF", 12, True),
        ("B5FF72", 15, True),
        ("016A61", 11, True),
    ]
    fxml = "".join(
        f'<font>{"<b/>" if bold else ""}<sz val="{n}"/><color rgb="FF{color}"/><name val="Calibri"/></font>'
        for color, n, bold in fonts
    )
    fills = "".join(
        f'<fill><patternFill patternType="solid"><fgColor rgb="FF{color}"/><bgColor indexed="64"/></patternFill></fill>'
        for color in ["10282D", "11645B", "FFFFFF", "F0F7F5"]
    )
    formats = [(0, 0, 0), (2, 2, 0), (1, 3, 0)]
    for fill in (4, 5):
        formats.extend([(0, fill, 0), (3, fill, 0), (0, fill, 3), (0, fill, 164)])
    xf = "".join(
        f'<xf numFmtId="{fmt}" fontId="{font}" fillId="{fill}" borderId="0" xfId="0" applyAlignment="1" applyFont="1" applyFill="1" applyNumberFormat="1"><alignment vertical="center" wrapText="1"/></xf>'
        for font, fill, fmt in formats
    )
    styles = f'<styleSheet xmlns="{ns}"><numFmts count="1"><numFmt numFmtId="164" formatCode="dd.mm.yyyy hh:mm"/></numFmts><fonts count="4">{fxml}</fonts><fills count="6"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>{fills}</fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="{len(formats)}">{xf}</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'

    def cell(ref, val, sty):
        if isinstance(val, (int, float)):
            return f'<c r="{ref}" s="{sty}"><v>{val}</v></c>'
        return f'<c r="{ref}" s="{sty}" t="inlineStr"><is><t xml:space="preserve">{xml23(val or "")}</t></is></c>'

    cols = "".join(
        f'<col min="{k}" max="{k}" width="{w}" customWidth="1"/>'
        for k, w in enumerate((8, 44, 17, 15, 12, 23, 22, 66, 19), 1)
    )
    labels = [
        "№",
        "Название ↗",
        "Тип",
        "Сумма",
        "Валюта",
        "Площадка",
        "Дата и время",
        "Краткое описание",
        "Просмотрено",
    ]
    data = [
        '<row r="1" ht="35" customHeight="1">'
        + cell("A1", "   РАДАР     /     " + brief(heading, 95), 1)
        + "</row>",
        '<row r="2" ht="26" customHeight="1">'
        + "".join(cell(chr(65 + k) + "2", v, 2) for k, v in enumerate(labels))
        + "</row>",
    ]
    links = []
    refs = []
    for k, r in enumerate(rows):
        url, site, stamp, title, body, j = r
        _, kind, pay, unit, _ = meta23(r, zone)
        values = [
            offset + k + 1,
            title,
            kind,
            pay or "",
            unit or "",
            site,
            round((stamp + zone * 60) / 86400 + 25569, 9),
            snippet23(r, 270),
            "Да" if j in seen else "Нет",
        ]
        base = 3 + 4 * (k % 2)
        idx = k + 3
        cells = "".join(
            cell(chr(65 + m) + str(idx), v, base + {1: 1, 3: 2, 6: 3}.get(m, 0))
            for m, v in enumerate(values)
        )
        data.append(f'<row r="{idx}" ht="120" customHeight="1">{cells}</row>')
        links.append(
            f'<hyperlink ref="B{idx}" r:id="rId{k+1}" tooltip="Открыть на площадке"/>'
        )
        refs.append((k + 1, "hyperlink", url))
    last = len(rows) + 2
    sheet = f'<worksheet xmlns="{ns}" xmlns:r="{OFFICE_NS}"><dimension ref="A1:I{last}"/><sheetViews><sheetView workbookViewId="0" showGridLines="0"><pane xSplit="2" ySplit="2" topLeftCell="C3" activePane="bottomRight" state="frozen"/></sheetView></sheetViews><cols>{cols}</cols><sheetData>{"".join(data)}</sheetData><autoFilter ref="A2:I{last}"/><mergeCells count="1"><mergeCell ref="A1:I1"/></mergeCells><hyperlinks>{"".join(links)}</hyperlinks></worksheet>'
    root = "xl/workbook.xml"
    sheetpath = "xl/worksheets/sheet1.xml"
    prefix = "application/vnd.openxmlformats-officedocument.spreadsheetml."
    return package23(
        root,
        {
            root: workbook,
            "xl/_rels/workbook.xml.rels": rels23(
                [(1, "worksheet", "worksheets/sheet1.xml"), (2, "styles", "styles.xml")]
            ),
            "xl/styles.xml": styles,
            sheetpath: sheet,
            "xl/worksheets/_rels/sheet1.xml.rels": rels23(refs),
        },
        {
            root: MIME23["xlsx"] + ".main+xml",
            sheetpath: prefix + "worksheet+xml",
            "xl/styles.xml": prefix + "styles+xml",
        },
    )


def word23(rows, zone, seen, heading, offset):
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

    def para(text, size, color, bold=False, keep=False, link=0, before=0):
        run = f'<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>{"<w:b/>" if bold else ""}<w:color w:val="{color}"/><w:sz w:val="{size}"/></w:rPr><w:t xml:space="preserve">{xml23(text)}</w:t></w:r>'
        if link:
            run = f'<w:hyperlink r:id="rId{link}">{run}</w:hyperlink>'
        return f'<w:p><w:pPr>{"<w:keepNext/>" if keep else ""}<w:keepLines/><w:spacing w:before="{before}" w:after="65" w:line="265" w:lineRule="auto"/></w:pPr>{run}</w:p>'

    parts = [
        para("РАДАР    /    РАБОТА И ФРИЛАНС", 19, "007767", True, True),
        para(heading, 29, "152F37", True, True),
    ]
    refs = []
    for k, r in enumerate(rows, 1):
        url, site, stamp, title, body, j = r
        when, kind, _, _, cash = meta23(r, zone)
        line = "   ·   ".join(
            x for x in (kind, site, when, cash, "Просмотрено" if j in seen else "") if x
        )
        parts.extend(
            [
                para(line, 19, "47626D", False, True, before=190),
                para(f"{offset+k}.  {title}", 25, "132D36", True, True, link=k),
                para(snippet23(r, 380), 22, "253F47", False, True),
                para("Открыть на площадке  →", 20, "007263", True, link=k),
            ]
        )
        refs.append((k, "hyperlink", url))
    doc = f'<w:document xmlns:w="{ns}" xmlns:r="{OFFICE_NS}"><w:body>{"".join(parts)}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1100" w:bottom="1080" w:left="1200" w:right="1200" w:header="600" w:footer="600" w:gutter="0"/></w:sectPr></w:body></w:document>'
    main = "word/document.xml"
    return package23(
        main,
        {main: doc, "word/_rels/document.xml.rels": rels23(refs)},
        {main: MIME23["docx"] + ".main+xml"},
    )


def payload(args):
    if not isinstance(args.get("photo"), Path) and not isinstance(
        args.get("document"), tuple
    ):
        return json.dumps(args).encode(), "application/json"
    import secrets

    boundary = secrets.token_hex(16)
    data = bytearray()
    for k, v in args.items():
        data.extend(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"'.encode()
        )
        if k == "document":
            filename, content = v
            mime = MIME23[filename.split(".")[-1]]
            data.extend(
                f'; filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'.encode()
            )
            data.extend(content)
        elif k == "photo":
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
    if source not in SOURCES:
        raise ValueError("Источник отключён")
    if source == "Jobicy":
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
        loc = field("location") or field("city")
        prefix = geo.marker([geo.address(loc)]) if loc else ""
        desc = (prefix + details + "\n" + field("description")).strip()[:2000]
        if 0 < stamp < 4102444800:
            result.append((url, source, stamp, title, desc))
    if not result:
        raise ValueError("RSS")
    return result


def fetch_part(source, url, timeout):
    try:
        from urllib.request import build_opener

        if (
            source not in SOURCES
            or urlsplit(url).netloc != urlsplit(SOURCES[source]).netloc
            or urlsplit(url).scheme != "https"
        ):
            return [], "Недопустимый источник"
        with build_opener(SafeRedirect).open(url, timeout=timeout) as r:
            return parse(source, r.read(8_000_001)), "OK"
    except HTTPError as exc:
        if exc.code == 429 and source == "Jobicy":
            from email.utils import parsedate_to_datetime

            delay = exc.headers.get("Retry-After", "")
            try:
                retry = (
                    now() + int(delay)
                    if delay.isdigit()
                    else int(parsedate_to_datetime(delay).timestamp())
                )
                return [], "HTTP 429 до " + str(retry)
            except (TypeError, ValueError, OverflowError):
                pass
        return [], "HTTP " + str(exc.code)
    except Exception as exc:
        return [], type(exc).__name__


def fetch(source, company=None):
    if source != RUSSIA:
        return fetch_part(source, SOURCES[source], 15)
    from urllib.parse import urlencode

    # Публичные названия профессий, без пользовательских запросов и ID.
    rows, status = fetch_part(source, SOURCES[source], 40)
    combined = {row[0]: row for row in rows}
    for title in ("Бухгалтер", "Тракторист", "Юрист"):
        url = SOURCES[source] + "&" + urlencode({"text": title.lower()})
        extra, error = fetch_part(source, url, 15)
        if error != "OK":
            print(RUSSIA, title, error)
        for row in extra:
            if match(row, title):
                combined.setdefault(row[0], row)
    if company in policy.COMPANIES and status == "OK":
        url = (
            SOURCES[source].split("?")[0]
            + "/company/inn/"
            + policy.COMPANIES[company]
            + "?offset=0&limit=50"
        )
        extra, error = fetch_part(source, url, 15)
        print(RUSSIA, company, error, len(extra))
        for row in extra:
            combined.setdefault(row[0], row)
    return list(combined.values()), status


from functools import lru_cache
from datetime import datetime, timezone, timedelta

# Добавочные формулировки не меняют сохранённые строки старых подписок.
ALIASES = [
    "смонтировать ролик,склеить видео,нарезка видео,монтаж клипа,монтажер,видео монтаж,video cutting,capcut,монтаж рилс,видеомонтажер",
    "фирменный стиль,айдентика,брендбук,векторная графика,brand identity,graphic artist",
    "разработать приложение,написать скрипт,создать бота,разработка сайта,разработка бота,software development",
    "обработка фото,обработать фото,фотосессия,photo editing,lightroom",
    "написать текст,текст для сайта,контент автор,автор статей,copywriter,редактор статей",
    "вести соцсети,ведение канала,социальных сетей,social media manager",
    "озвучить,озвучивание,записать голос,voice actor,dubbing",
    "моушен,анимировать,2d анимация,motion designer",
    "монтаж звука,обработка голоса,аудиодизайн,саундтрек,sound engineer",
    "3д модел,трехмерная модель,3d моделирование,3d visualizer,3d modeling",
    "съемка видео,снять видео,оператор камер,cameraman",
    "сделать лендинг,макет сайта,вебдизайн,web designer",
    "ux designer,ui designer,дизайн приложения,дизайн мобильного приложения",
    "отрисовать персонажа,книжная графика,арт художник,нарисовать иллюстрацию",
    "подготовить презентацию,оформить слайды,keynote,слайды для презентации",
    "дизайн квартиры,дизайн помещения,дизайн проект квартиры",
    "верстка лендинга,фронтенд,фронт энд,reactjs,vuejs",
    "бэкенд,бекенд,бэк энд,серверная часть,разработка api,fastapi,django",
    "ios разработчик,android разработчик,разработчик мобильных приложений,swift developer",
    "тестировщик по,qa tester,qa специалист,тестирование сайта,тестирование приложения",
    "девопс,инженер devops,системное администрирование,настроить сервер",
    "аналитика данных,анализ данных,машинное обучение,искусственный интеллект,ml engineer",
    "сео,поисковое продвижение,семантическое ядро,аудит сайта",
    "контекстной рекламе,рекламная кампания,настройка рекламы,таргетированная реклама",
    "карточку товара,инфографика для товара,вайлдберриз,озон,вб",
    "перевести документ,перевод с английского,перевести с английского,перевод на русский,перевод на английский",
    "специалист по продажам,отдел продаж,торговый представитель,sales executive",
    "поддержка пользователей,поддержки клиентов,оператор поддержки,служба поддержки,helpdesk",
    "управление проектами,менеджер продукта,проджект,project lead",
    "подбор сотрудников,кадровик,поиск персонала,hr специалист,специалист по персоналу",
    "ведение бухгалтерии, бухучёт",
    "машинист трактора, tractor operator",
    "правовая консультация, юридические услуги, legal advisor",
]
PRESETS = {q: i for i, (_, q) in enumerate(TOPICS)}


def norm(s):
    return s.casefold().replace("ё", "е")


@lru_cache(maxsize=3500)
def fold(s):
    return " " + re.sub(r"[^\w+#]+", " ", norm(s).replace("_", " ")).strip() + " "


def pieces(q):
    return [s.strip() for s in q.split(",") if s.strip()]


# Уточняем формы слов, чтобы не путать тракториста с продажей тракторов.
PROFESSIONS = {
    "Бухгалтер": r"(?:бухгалтер|главбух)(?:а|у|ом|е|ы|ов|ам|ами|ах)?|бухгалтерск[а-я]* учет[а-я]*|бухучет[а-я]*|ведени[ея] бухгалтерии|accountants?|bookkeepers?",
    "Тракторист": r"тракторист(?:к[аиу]|а|у|ом|е|ы|ов|ам|ами|ах)?|(?:водител[ьяю]|машинист[ау]?) трактор[аов]*|механизатор(?:а|у|ом|е|ы|ов|ам|ами|ах)?|tractor (?:drivers?|operators?)",
    "Юрист": r"(?:юрист|юрисконсульт)(?:а|у|ом|е|ы|ов|ам|ами|ах|к[аиу])?|(?:правов[а-я]*|юридическ[а-я]*) (?:консультаци[а-я]*|услуг[а-я]*|помощ[а-яь]*|сопровождени[а-я]*)|lawyers?|legal (?:counsel|advis[oe]rs?)",
}
PROF_QUERIES = {
    norm(term): (idx, re.compile(r"(?<!\S)(?:" + PROFESSIONS[label] + r")(?!\S)"))
    for idx, (label, query) in enumerate(TOPICS)
    if label in PROFESSIONS
    for term in (label, query)
}
ROLE_REQUEST = re.compile(
    r"(?:нуж[а-я]*|ищ[а-я]*|требу[а-я]*|приглаша[а-я]*) (?:[а-я]+ ){0,3}$"
)


# Короткие слова требуют границ: java не должно срабатывать внутри javascript.
@lru_cache(maxsize=1024)
def pattern(query):
    profile = PROF_QUERIES.get(norm(query.strip()))
    if profile:
        return profile
    i = PRESETS.get(query)
    words = pieces(query)
    if i is not None:
        words += pieces(ALIASES[i])
    elif norm(query.strip()) in (
        "видеомонтаж",
        "видеомонтажер",
        "видеомонтажёр",
        "монтаж видео",
        "монтажер",
        "video editor",
    ):
        words += pieces(TOPICS[0][1]) + pieces(ALIASES[0])
        i = 0
    if i == 0:
        words = [
            w
            for w in words
            if norm(w) not in {"reels", "shorts", "рилс", "видеоролик", "смонтировать"}
        ]
    variants = []
    for w in words:
        tokens = fold(w).split()
        if not tokens:
            continue
        parts = []
        for t in tokens:
            if len(t) >= 5 and re.fullmatch("[а-я]+", t):
                root = re.sub(
                    r"(иями|ами|ями|ого|ему|ому|ыми|ими|ах|ях|ов|ев|ые|ий|ая|ую|ой|ам|ом|ем|ы|а|я|у|е|и)$",
                    "",
                    t,
                )
                if len(root) < 4:
                    root = t
                parts.append(root + "[а-я]*")
            elif (
                i is not None
                and len(t) >= 4
                and t.isascii()
                and t.isalpha()
                and t not in ("java", "node", "data", "react")
            ):
                parts.append(re.escape(t) + "[a-z]*")
            else:
                parts.append(re.escape(t))
        variants.append(" ".join(parts))
    exp = (
        r"(?<!\S)(?:" + "|".join(dict.fromkeys(variants)) + r")(?!\S)"
        if variants
        else r"(?!)"
    )
    return i, re.compile(exp)


VIDEO = re.compile(
    r"\b(?:видео\w*|клип\w*|ролик\w*|влог\w*|рилс\w*|шортс\w*|reels?|shorts?|youtube|ютуб\w*|подкаст\w*|фильм\w*|video|footage|тикток\w*)\b"
)
EDIT = re.compile(
    r"\b(?:смонтир\w*|монтаж\w*|нарез\w*|скле\w*|отмонтир\w*|редактир\w*|edit\w*)\b"
)
INDUSTRY = re.compile(
    r"\b(?:монтажник\w*|кабел\w*|электромонтаж\w*|трубопровод\w*|видеонаблюдени\w*|кондиционер\w*|металлоконструкц\w*|натяжных потолков|вентиляц\w*)\b"
)


def score(row, query):
    return text_score(row[3], row[4], query)


@lru_cache(maxsize=18000)
def text_score(raw_title, raw_desc, query):
    i, exp = pattern(query)
    title, desc = fold(raw_title), fold(raw_desc)
    h = exp.search(title)
    if i is not None and TOPICS[i][0] in PROFESSIONS:
        for value, points in ((title, 8), (desc, 4)):
            for found in exp.finditer(value):
                prefix = value[: found.start()]
                if found.group().startswith("механизатор") and not re.search(
                    r"\b(?:трактор|мтз|кировец|сельхоз|пахот|полев)[а-я0-9]*",
                    title + desc,
                ):
                    continue
                if re.search(
                    r"(?:для|курс[а-я]*|удостоверени[а-я]*|обучени[а-я]*|консультаци[а-я]* с|работа с|взаимодействие с) $",
                    prefix,
                ):
                    continue
                if points == 8 or ROLE_REQUEST.search(prefix) or not prefix.strip():
                    return points
        return 0
    if i == 0:
        if re.search(
            r"\b(?:рассылк[а-я]*|накрут[а-я]*|продвижени[а-я]*|раскрутк[а-я]*)\b", title
        ) and not EDIT.search(title):
            return 0
        if INDUSTRY.search(title) or (
            not h and INDUSTRY.search(desc) and not VIDEO.search(title)
        ):
            return 0
        if VIDEO.search(title) and EDIT.search(title):
            return 9
        if h:
            return 8
        if VIDEO.search(title) and EDIT.search(desc[:160]):
            return 6
        if re.search(
            r"\b(?:сделать|создать|собрать|создание|сделай|create|make)\b", title
        ) and re.search(
            r"\b(?:видеоролик[а-я]*|рилс[а-я]*|reels?|shorts?|видео)\b", title
        ):
            return 6
        if any(
            VIDEO.search(chunk) and EDIT.search(chunk)
            for chunk in (desc[j : j + 100] for j in range(0, len(desc), 70))
        ):
            return 5
        if exp.search(desc):
            return 3
        return 0
    if h:
        return 8
    body = exp.search(desc)
    if not body:
        return 0
    return 5 if body.start() < 110 else 2


def match(row, query):
    return score(row, query) > 0


def contains_exclusion(row, q):
    txt = fold(row[3] + " " + row[4])
    return any(fold(x) in txt for x in pieces(q) if fold(x).strip())


def matches_any(row, queries):
    return max((score(row, q) for q in queries), default=0)


def fresh(row, ts):
    if not 0 <= ts - row[2] < 86400:
        return False
    if row[1] == RUSSIA:
        # Дата обновления старой вакансии не равна дате её создания.
        return row[4].startswith(
            "Создано " + time.strftime("%d.%m.%Y", time.localtime(ts))
        )
    return True


def as_clock(n):
    return f"{n//60:02}:{n%60:02}"


def parse_clock(s):
    if not re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d", s):
        raise ValueError
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def quiet_until(ts, start, end, zone):
    if start == end:
        return 0
    minute = (ts // 60 + zone) % 1440
    if (minute - start) % 1440 >= (end - start) % 1440:
        return 0
    return (ts // 60 + (end - minute) % 1440) * 60


def utc_label(zone):
    return "UTC" + ("+" if zone >= 0 else "−") + as_clock(abs(zone))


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
    [btn("Лента", "all:0"), btn("🔥 За 24 ч", "fresh:0"), btn("🔎 Поиск", "search")],
    [btn(f"🎯 Специальности · {len(TOPICS)}", "topics")],
    [btn("Мои совпадения", "mine:0"), btn("⭐ Избранное", "fav:0")],
    [btn("📍 Местоположение", "geo")],
    [btn("Фильтры", "filters"), btn("Площадки", "status")],
    [btn("🔔 Подписки", "subs"), btn("Кабинет", "account")],
    [btn("🌙 Тихие часы", "quiet"), btn("📬 Новости", "z:news")],
    [btn("📨 Обратная связь", "z:support"), btn("📄 Условия", "z:rules")],
]
HOME = [btn("‹ В меню", "home")]


import geo
from desk import Desk


class Radar(Desk):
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
        CREATE TABLE IF NOT EXISTS lists23(id INTEGER PRIMARY KEY AUTOINCREMENT,chat INTEGER,created INTEGER,mode TEXT,title TEXT,query TEXT,ids TEXT);
        CREATE INDEX IF NOT EXISTS list_user23 ON lists23(chat,id);
        CREATE INDEX IF NOT EXISTS list_time23 ON lists23(created);
        CREATE TABLE IF NOT EXISTS options22(chat INTEGER PRIMARY KEY,start INTEGER DEFAULT 0,end INTEGER DEFAULT 0,zone INTEGER DEFAULT 300,excluded TEXT DEFAULT '',wake INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS seen22(chat INTEGER,job INTEGER,opened INTEGER,PRIMARY KEY(chat,job));
        CREATE INDEX IF NOT EXISTS queue_due ON queue(due,chat);
        CREATE TABLE IF NOT EXISTS prefs(chat INTEGER PRIMARY KEY, lang TEXT DEFAULT 'any',kind TEXT DEFAULT 'all',job INTEGER DEFAULT 0,task INTEGER DEFAULT 0,unknown INTEGER DEFAULT 0,priority INTEGER DEFAULT 1,rate INTEGER DEFAULT 0,sent INTEGER DEFAULT 0,opened INTEGER DEFAULT 0,searches INTEGER DEFAULT 0,currency TEXT DEFAULT 'RUB');
        CREATE TABLE IF NOT EXISTS muted(chat INTEGER,name TEXT,PRIMARY KEY(chat,name));
        CREATE TABLE IF NOT EXISTS schedule(source TEXT PRIMARY KEY,due INTEGER);
        CREATE INDEX IF NOT EXISTS recent ON jobs(stamp DESC,id DESC);
        """)
        self.initdesk(path)
        with self.db:
            policy.migrate(self.db)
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

    def options22(self, c):
        self.sql("INSERT OR IGNORE INTO options22(chat) VALUES(?)", (c,))
        return self.sql(
            "SELECT start,end,zone,excluded FROM options22 WHERE chat=?", (c,)
        ).fetchone()

    def quiet_screen(self, c):
        start, end, zone, _ = self.options22(c)
        enabled = start != end
        label = as_clock(start) + " – " + as_clock(end) if enabled else "Выключены"
        local = as_clock((now() // 60 + zone) % 1440)
        text = f"🌙 <b>Тихие часы</b>   ·   {label}\n\nТвоё время   <b>{local}</b>   ·   {utc_label(zone)}\n\nНочью бот продолжит искать. Оповещения, которые пришлись на паузу, соберутся в одну подборку к её окончанию. Поиск и меню работают всегда."
        buttons = [
            [
                btn("22:00 – 08:00", "sleep:1320:480"),
                btn("23:00 – 07:00", "sleep:1380:420"),
            ],
            [btn("Свой интервал", "sleepedit"), btn("Часовой пояс", "zoneedit")],
        ]
        if enabled:
            buttons.append([btn("Отключить тишину", "sleep:0:0")])
        self.say(c, text, buttons + [[btn("Частота", "rates")], HOME])

    def set_quiet(self, c, start, end, zone):
        self.options22(c)
        self.sql(
            "UPDATE options22 SET start=?,end=?,zone=?,wake=0 WHERE chat=?",
            (start, end, zone, c),
        )
        self.quiet_screen(c)

    def adjust(self, c, a, text, mode):
        start, end, zone, excluded = self.options22(c)
        if a == "quiet":
            return self.quiet_screen(c)
        if a in ("sleep:1320:480", "sleep:1380:420", "sleep:0:0"):
            _, s, e = a.split(":")
            return self.set_quiet(c, int(s), int(e), zone)
        if a == "sleepedit":
            self.sql("UPDATE users SET mode='sleepedit' WHERE chat=?", (c,))
            return self.say(
                c,
                "Напиши начало и конец паузы по своему времени, например <code>23:30-08:15</code>.",
                [[btn("Отмена", "quiet")]],
            )
        if a == "zoneedit":
            self.sql("UPDATE users SET mode='zoneedit' WHERE chat=?", (c,))
            return self.say(
                c,
                "Укажи сдвиг относительно UTC, например <code>+3</code>, <code>+5</code> или <code>+05:30</code>. При переходе на летнее время измени его вручную.",
                [
                    [btn("Москва · +3", "tz:180"), btn("Екатеринбург · +5", "tz:300")],
                    [btn("Назад", "quiet")],
                ],
            )
        if a in ("tz:180", "tz:300"):
            return self.set_quiet(c, start, end, int(a.split(":")[1]))
        if a == "exclude":
            self.sql("UPDATE users SET mode='exclude' WHERE chat=?", (c,))
            return self.say(
                c,
                "<b>Исключить из выдачи</b>\nСейчас   "
                + esc(excluded or "нет исключений")
                + "\n\nВведи слова или фразы через запятую. Например, <code>стажировка, без оплаты, казино</code>. Новый список заменит старый.",
                [[btn("Очистить", "noexclude"), btn("Назад", "filters")]],
            )
        if a == "noexclude" or mode == "exclude" and not a:
            val = "" if a else ", ".join(pieces(text))
            if len(val) > 200 or len(pieces(val)) > 16:
                self.sql("UPDATE users SET mode='exclude' WHERE chat=?", (c,))
                return self.say(
                    c,
                    "Максимум 16 фраз и 200 символов. Попробуй ещё раз.",
                    [[btn("Отмена", "filters")]],
                )
            self.sql("UPDATE options22 SET excluded=? WHERE chat=?", (val, c))
            return self.filters(c)
        try:
            v = (
                text.replace(" ", "")
                .replace("–", "-")
                .replace("—", "-")
                .replace("−", "-")
            )
            if mode == "sleepedit":
                s, e = map(parse_clock, v.split("-"))
                if s == e:
                    raise ValueError
                return self.set_quiet(c, s, e, zone)
            m = re.fullmatch(
                r"([+-]?)(\d{1,2})(?::([0-5]\d))?", v.upper().removeprefix("UTC")
            )
            if not m:
                raise ValueError
            z = (int(m[2]) * 60 + int(m[3] or 0)) * (-1 if m[1] == "-" else 1)
            if not -720 <= z <= 840:
                raise ValueError
            return self.set_quiet(c, start, end, z)
        except ValueError:
            self.sql("UPDATE users SET mode=? WHERE chat=?", (mode, c))
            example = "23:00-08:00" if mode == "sleepedit" else "+5"
            return self.say(
                c,
                "Проверь формат. Пример   <code>" + example + "</code>",
                [[btn("Отмена", "quiet")]],
            )

    def listing(self, c, query="", only_matches=False):
        muted = self.muted(c)
        location = geo.get(self, c)
        p = self.pref(c)
        subs = (
            [x[0] for x in self.sql("SELECT q FROM subs WHERE chat=?", (c,))]
            if only_matches
            else []
        )
        excluded = self.options22(c)[3]
        rows = []
        ts = now()
        queries = subs if only_matches else ([query] if query else [])
        for r in self.sql(
            "SELECT url,source,stamp,title,body,id FROM visible31 WHERE stamp>=? ORDER BY stamp DESC,id DESC",
            (ts - int(self.cfg("days", 7)) * 86400,),
        ):
            if (
                r[1] in muted
                or not geo.allows(location, r)
                or not accept(r, p)
                or (excluded and contains_exclusion(r, excluded))
            ):
                continue
            rank = matches_any(r, queries)
            if (only_matches or query) and not rank:
                continue
            priority = order(r)[:2] if p["priority"] else ()
            key = ((-rank, not fresh(r, ts)) if queries else ()) + priority + (-r[2],)
            rows.append((key, r))
        rows.sort(key=lambda item: item[0])
        return [r for _, r in rows]

    def home(self, c):
        count = len(self.listing(c))
        active = self.sql("SELECT COUNT(*) FROM subs WHERE chat=?", (c,)).fetchone()[0]
        title = f"В ленте   <b>{count}</b>    ·    Подписки   <b>{active}</b>"
        if not count:
            title = "Лента пуста. Проверь фильтры и состояние площадок."
        location = geo.get(self, c)
        if location[0]:
            title += "\n📍 " + esc(", ".join(filter(None, location[1:])))
        caption = (
            title + "\n\nВыбери профессию для уведомлений или напиши в чат, что ищешь."
        )
        keys = (
            MENU
            + self.tip_button()
            + ([[btn("🛠 Администратор", "admin")]] if self.lvl(c) else [])
        )
        if self.cfg("welcome"):
            caption = title + "\n\n" + esc(self.cfg("welcome"))
        caption += "\n\n<i>Проверяй заказчика. Не плати за отклик.</i>"
        if not self.photo and BANNER.exists():
            try:
                result = self.api(
                    "sendPhoto",
                    chat_id=c,
                    photo=self.cfg("banner") or self.file_id or BANNER,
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
            f"<b>Специальности</b>   ·   {n} из {len(TOPICS)}\n\nНажми на профессию для подписки. Повторное нажатие снимает галочку. Изменения сохраняются сразу."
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
            [btn(mark(geo.get(self, c)[0], "📍 Местоположение"), "geo")],
            [btn("Бюджет заказа • " + minimum("task"), "amount:task")],
            [
                btn(mark(p["currency"] == cur, cur), "currency:" + cur)
                for cur in CURRENCIES
            ],
            [btn("Зарплата • " + minimum("job"), "amount:job")],
            [btn(mark(p["unknown"], "Без суммы или в другой валюте"), "unknown")],
            [btn(mark(p["priority"], "Сначала российские площадки"), "priority")],
            [btn(f"Исключить слова · {len(pieces(self.options22(c)[3]))}", "exclude")],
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
            [options[j : j + 2] for j in range(0, len(options), 2)]
            + [
                [btn("🌙 Тихие часы", "quiet"), btn("📬 Новости", "z:news")],
                [btn("📨 Обратная связь", "z:support"), btn("📄 Условия", "z:rules")],
                HOME,
            ],
        )

    def muted(self, c):
        return {r[0] for r in self.sql("SELECT name FROM muted WHERE chat=?", (c,))}

    def ingest(self, source, rows, status):
        from contextlib import nullcontext

        if source != "Редакция" and (source not in SOURCES or self.off(source)):
            return
        rows = [r for r in rows if r[1] == source and not policy.excluded(r)]
        with nullcontext() if self.db.in_transaction else self.db:
            old = self.sql(
                "SELECT lastgood FROM state WHERE source=?", (source,)
            ).fetchone()
            prev = (old[0] if old else 0) or (1 if source == "Редакция" else 0)
            self.sql("replace into received values(?,?,?)", (source, now(), len(rows)))
            if status != "OK":
                self.fault(source + " · " + status)
            self.sql(
                "REPLACE INTO state VALUES(?,?,?)",
                (source, now() if rows else prev, status),
            )
            subs = self.sql(
                "SELECT chat,q FROM subs JOIN users USING(chat) WHERE enabled=1 AND chat NOT IN (SELECT chat FROM muted WHERE name=?)",
                (source,),
            ).fetchall()
            prefs = {c: self.pref(c) for c, _ in subs}
            places = {c: geo.get(self, c) for c in prefs}
            excluded = {c: self.options22(c)[3] for c in prefs}
            for row in rows:
                if row[2] < now() - int(self.cfg("days", 7)) * 86400 or self.denyrow(
                    row
                ):
                    continue
                cur = self.sql(
                    "INSERT OR IGNORE INTO jobs(url,source,stamp,title,body) VALUES(?,?,?,?,?)",
                    row,
                )
                if not cur.rowcount and "📍 " in row[4]:
                    self.sql(
                        "UPDATE jobs SET body=? WHERE url=? AND source=? AND instr(body,'📍 ')=0",
                        (row[4], row[0], source),
                    )
                if (
                    not cur.rowcount
                    or not prev
                    or row[2] < now() - 86400
                    or self.scalar(
                        "select 1 from cases31 where url=? and state in ('hidden','blocked')",
                        row[0],
                    )
                ):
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
                    if (
                        match(row, q)
                        and geo.allows(places[chat], row)
                        and accept(row, prefs[chat])
                        and not (
                            excluded[chat] and contains_exclusion(row, excluded[chat])
                        )
                    ):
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
                (now() - int(self.cfg("days", 7)) * 86400,),
            )

            self.sql("DELETE FROM lists23 WHERE created<?", (now() - 86400,))
            self.sql(
                "DELETE FROM seen22 WHERE NOT EXISTS(SELECT 1 FROM jobs WHERE jobs.id=seen22.job)"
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
        interactive = "Новое совпадение" not in heading
        seen = self.sql(
            "SELECT 1 FROM seen22 WHERE chat=? AND job=?", (c, j)
        ).fetchone()
        saved = self.sql("SELECT 1 FROM fav WHERE chat=? AND job=?", (c, j)).fetchone()
        action = ("un:" if saved else "save:") + str(j) + ("|" + back if back else "")
        keys = [
            [
                (
                    btn("Получить ссылку ↗", "go:" + str(j))
                    if self.cfg("tracking") == "1"
                    else {"text": "Открыть ↗", "url": url}
                ),
                btn("★ Убрать" if saved else "☆ Сохранить", action),
            ]
        ]
        zone = self.options22(c)[2]
        date = time.strftime("%d.%m · %H:%M", time.gmtime(stamp + zone * 60))
        badges = []
        if fresh(row, now()):
            badges.append("🔥 Свежее")
        if seen:
            badges.append("✓ Просмотрено")
        if badges:
            heading += "   ·   ".join(badges) + "\n"
        kind = "🟢 Заказ" if source in PROJECTS else "🔹 Вакансия"
        text = heading + f"{kind}  ·  <b>{esc(source)}</b>\n\n<b>{esc(title)}</b>"
        pay, unit = amount(source, title, body)
        if pay and not re.search(
            r"₽|руб\b|\b(?:usd|uah|eur|rub)\b|\d(?:usd|uah|eur|rub)", title, re.I
        ):
            text += (
                "\n<b>"
                + (rub(pay) if unit == "RUB" else f"{pay} {unit}")
                + "</b>  ·  сумма в объявлении"
            )
        location, body = geo.display(source, body)
        if location:
            text += "\n" + esc(brief(location, 140))
        if body:
            body = re.sub(
                r"^([^\n]{1,36} / [^\n]{1,36}) / (Видеомонтаж|Видеосъемка|Фотография|Дизайн)\s+",
                r"\1 / \2\n\n",
                body,
                flags=re.I,
            )
            excerpt = (
                body
                if len(body) <= 370
                else body[:370].rsplit(" ", 1)[0].rstrip(".,") + "…"
            )
            text += "\n\n" + esc(excerpt)
        verb = "Обновлено" if source == RUSSIA else "Опубликовано"
        keys.append(self.card31(c, url))
        self.say(c, text + f"\n\n<i>{verb} {date}</i>", keys + (extra or []) + [HOME])
        if interactive:
            self.sql("INSERT OR IGNORE INTO seen22 VALUES(?,?,?)", (c, j, now()))
            self.sql("UPDATE prefs SET opened=opened+1 WHERE chat=?", (c,))

    def results(self, c, mode, n):
        if mode == "fav":
            return self.classic(c, mode, n)
        q = (
            self.sql("SELECT query FROM users WHERE chat=?", (c,)).fetchone()[0]
            if mode == "find"
            else ""
        )
        rows = self.listing(c, q, mode in ("mine", "recentmine"))
        ts = now()
        if mode in ("fresh", "recentmine"):
            rows = [r for r in rows if fresh(r, ts)]
        pretty = {s: n for n, s in TOPICS}.get(q, q)
        label = {
            "fresh": "🔥 За 24 часа",
            "recentmine": "🎯 Мои за 24 часа",
            "mine": "Мои совпадения",
            "find": "🔎 " + brief(pretty, 80),
            "all": "Лента",
        }[mode]
        if not rows:
            note = "Пока совпадений нет. Попробуй изменить запрос или фильтры."
            extra = self.follow23(q) if q else []
            if mode == "recentmine":
                extra += [
                    [btn("Все свежие", "fresh:0"), btn("Специальности", "topics")]
                ]
            return self.say(c, f"<b>{esc(label)}</b>\n\n{note}", extra + MENU)
        if mode == "all" and n > 0:
            return self.classic(c, mode, n)
        # Фиксируем порядок по ID. Данные карточек остаются только в jobs.
        self.sql("DELETE FROM lists23 WHERE created<?", (ts - 86400,))
        self.sql(
            "DELETE FROM lists23 WHERE chat=? AND id NOT IN (SELECT id FROM lists23 WHERE chat=? ORDER BY id DESC LIMIT 5)",
            (c, c),
        )
        sid = self.sql(
            "INSERT INTO lists23(chat,created,mode,title,query,ids) VALUES(?,?,?,?,?,?)",
            (
                c,
                ts,
                mode,
                label,
                q,
                json.dumps([r[5] for r in rows], separators=(",", ":")),
            ),
        ).lastrowid
        return self.pages23(c, "pg", sid, 0)

    def follow23(self, q):
        return (
            [[btn("🔔 Подписаться на запрос", "follow:" + str(zlib.crc32(q.encode())))]]
            if q
            else []
        )

    def fetch23(self, ids, c=None):
        location = geo.get(self, c) if c is not None else (0,)
        byid = {}
        for start in range(0, len(ids), 400):
            chunk = ids[start : start + 400]
            refs = ",".join("?" for _ in chunk)
            for r in self.sql(
                f"SELECT url,source,stamp,title,body,id FROM visible31 WHERE id IN ({refs})",
                chunk,
            ):
                if geo.allows(location, r):
                    byid[r[5]] = r
        return [byid[j] for j in ids if j in byid]

    def pages23(self, c, action, sid, pos):
        snap = self.sql(
            "SELECT created,mode,title,query,ids FROM lists23 WHERE id=? AND chat=? AND created>=?",
            (sid, c, now() - 86400),
        ).fetchone()
        if not snap:
            return self.say(
                c, "Список устарел. Открой свежую подборку или повтори поиск.", MENU
            )
        created, mode, label, q, encoded = snap
        ids = json.loads(encoded)
        total = len(ids)
        if pos >= total:
            return self.say(c, "Страница недоступна. Обнови подборку.", MENU)
        if action == "refresh":
            if q:
                self.sql("UPDATE users SET query=? WHERE chat=?", (q, c))
            return self.results(c, mode, 0)
        zone = self.options22(c)[2]
        seen = {j for j, in self.sql("SELECT job FROM seen22 WHERE chat=?", (c,))}

        def cb(key, index):
            return f"{key}:{sid}:{index}"

        PAGE = int(self.cfg("size", 5))
        start = pos // PAGE * PAGE
        if action in MIME23:
            chunk = ids[pos : pos + PER_FILE]
            rows = self.fetch23(chunk, c)
            if len(rows) != len(chunk):
                return self.say(
                    c,
                    "Часть объявлений уже удалена из ленты. Обнови подборку.",
                    [[btn("Обновить", cb("refresh", 0))], HOME],
                )
            stamp = time.strftime("%d.%m.%Y %H:%M", time.gmtime(created + zone * 60))
            heading = f"{label}   ·   {stamp}   {utc_label(zone)}"
            end = pos + len(rows)
            filename = f"Radar_{time.strftime('%Y%m%d_%H%M',time.gmtime(created+zone*60))}_{pos+1}-{end}.{action}"
            data = (excel23 if action == "xlsx" else word23)(
                rows, zone, seen, heading, pos
            )
            args = dict(
                chat_id=c,
                document=(filename, data),
                caption=f"{label} · {pos+1}–{end} из {total}\nНажми на название, чтобы открыть объявление.",
            )
            if end < total:
                args["reply_markup"] = {
                    "inline_keyboard": [
                        [
                            btn(
                                f"Скачать следующие {min(total-end,PER_FILE)}",
                                cb(action, end),
                            )
                        ]
                    ]
                }
            try:
                self.api("sendDocument", **args)
            except TelegramError as e:
                if e.code in (401, 403, 409):
                    raise
                self.api(
                    "sendMessage",
                    chat_id=c,
                    text="Не удалось отправить файл. Попробуй ещё раз чуть позже.",
                )
            return
        if action == "view":
            rows = self.fetch23([ids[pos]], c)
            backbtn = [btn("‹ К списку", cb("pg", start))]
            if not rows:
                return self.say(c, "Объявление удалено из ленты.", [backbtn, HOME])
            nav = []
            if pos:
                nav.append(btn("‹ Назад", cb("view", pos - 1)))
            if pos + 1 < total:
                nav.append(btn("Далее ›", cb("view", pos + 1)))
            return self.card(
                c,
                rows[0],
                ([nav] if nav else []) + [backbtn],
                f"<b>{esc(label)}</b>   ·   {pos+1} из {total}\n\n",
                cb("view", pos),
            )
        stop = min(start + PAGE, total)
        rows = {r[5]: r for r in self.fetch23(ids[start:stop], c)}
        parts = [f"<b>{esc(label)}</b>   ·   {start+1}–{stop} из {total}"]
        detail = []
        for index in range(start, stop):
            r = rows.get(ids[index])
            if not r:
                parts.append(f"{index+1}. Объявление недоступно")
                continue
            url, site, stamp, title, body, j = r
            when, kind, _, _, cash = meta23(r, zone)
            if re.search(r"₽|руб\b|(?:usd|uah|eur|rub)\b", title, re.I):
                cash = ""
            flags = ("✓ " if j in seen else "") + (
                "🔥 " if mode not in ("fresh", "recentmine") and fresh(r, now()) else ""
            )
            info = "  ·  ".join(
                x for x in [site, when[0:5] + " " + when[-5:], cash] if x
            )
            parts.append(
                f'<b>{index+1}.</b> {flags}<a href="{esc(url)}"><b>{esc(brief(title,85))}</b></a>\n<i>{esc(info)}</i>\n{esc(snippet23(r,130))}'
            )
            detail.append(btn(str(index + 1), cb("view", index)))
        parts.append("<i>Название — на сайт. Номер — карточка в боте.</i>")
        keys = [detail] if detail else []
        nav = []
        if start:
            nav.append(btn("‹ Назад", cb("pg", start - PAGE)))
        if stop < total:
            nav.append(btn("Ещё вакансии ›", cb("pg", stop)))
        if nav:
            keys.append(nav)
        keys.append([btn("📊 Excel", cb("xlsx", 0)), btn("📄 Word", cb("docx", 0))])
        if mode == "fresh":
            keys.append([btn("Только мои за 24 ч", "recentmine:0")])
        if mode == "recentmine":
            keys.append([btn("Все за 24 ч", "fresh:0")])
        if mode == "mine":
            keys.append([btn("Только за 24 ч", "recentmine:0")])
        if (
            q
            and self.sql("SELECT query FROM users WHERE chat=?", (c,)).fetchone()[0]
            == q
        ):
            keys += self.follow23(q)
        keys.append([btn("↻ Обновить", cb("refresh", 0)), btn("‹ В меню", "home")])
        # Длинный список один раз открывается отдельным текстом без баннера.
        if self.photo:
            self.edit = None
        return self.say(c, "\n\n".join(parts), keys)

    def classic(self, c, mode, n):
        q = self.sql("SELECT query FROM users WHERE chat=?", (c,)).fetchone()[0]
        if mode == "fav":
            rows = self.sql(
                "SELECT url,source,stamp,title,body,id FROM visible31 JOIN fav ON job=id WHERE chat=? ORDER BY stamp DESC,id DESC",
                (c,),
            ).fetchall()
        else:
            rows = self.listing(c, q if mode == "find" else "", mode == "mine")
        if mode == "fresh":
            rows = [r for r in rows if fresh(r, now())]
        pretty = {s: n for n, s in TOPICS}.get(q, q)
        label = {
            "fav": "⭐ Избранное",
            "all": "Лента",
            "fresh": "🔥 За 24 часа",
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
        if "pre_checkout_query" in update:
            return self.checkout32(update["pre_checkout_query"])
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
        if not cb and ("successful_payment" in m or "refunded_payment" in m):
            return self.payment32(m)
        text = m.get("text", "").strip()
        a = cb.get("data") or {
            "/start": "home",
            "/account": "account",
            "/geo": "geo",
            "/filters": "filters",
            "/admin": "admin",
            "/id": "id",
            "/notifications": "rates",
            "/menu": "home",
            "/stop": "pause",
            "/delete": "delete",
            "/jobs": "all:0",
            "/fresh": "fresh:0",
            "/quiet": "quiet",
            "/exclude": "exclude",
            "/topics": "topics",
            "/sources": "status",
        }.get(text, "")
        self.edit = m.get("message_id") if cb else None
        self.photo = bool(cb and m.get("photo"))
        try:
            if self.before(
                c, a, text, m, cb.get("from", {}) if cb else m.get("from", {})
            ):
                return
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
        if op == "geo" or (
            mode.startswith("geo:") and not a and not text.startswith("/")
        ):
            return geo.screen(self, c, a, text, mode, btn, HOME, now)
        if op in ("pg", "view", "xlsx", "docx", "refresh"):
            if not re.fullmatch(r"\d{1,16}:\d{1,9}", value):
                return self.say(c, "Повтори поиск.", MENU)
            sid, pos = map(int, value.split(":"))
            return self.pages23(c, op, sid, pos)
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
        if a in (
            "quiet",
            "sleepedit",
            "zoneedit",
            "exclude",
            "noexclude",
            "sleep:1320:480",
            "sleep:1380:420",
            "sleep:0:0",
            "tz:180",
            "tz:300",
        ) or (
            not a
            and mode in ("sleepedit", "zoneedit", "exclude")
            and not text.startswith("/")
        ):
            return self.adjust(c, a, text, mode)
        if text == "/health" and not a:
            if c != owner():
                return self.say(c, "Проверка доступна владельцу.")
            lines = [
                f"<b>Радар 3.5 · облако</b>",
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
            return self.dispatch(c, "main", None, {}, None)
        if a == "account":
            return self.account(c)
        if a == "rates":
            return self.rates(c)
        if op == "rate" and i in RATES:
            self.sql("UPDATE prefs SET rate=? WHERE chat=?", (i, c))
            self.sql("UPDATE options22 SET wake=0 WHERE chat=?", (c,))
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
            geo.save(self, c, False, [""] * 4)
            self.sql(
                "UPDATE prefs SET lang='any',kind='all',priority=1,unknown=0,task=0,job=0,currency='RUB' WHERE chat=?",
                (c,),
            )
            self.sql("DELETE FROM muted WHERE chat=?", (c,))
            self.sql("UPDATE options22 SET excluded='' WHERE chat=?", (c,))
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
            for t in [
                "users",
                "queue",
                "fav",
                "subs",
                "muted",
                "prefs",
                "options22",
                "seen22",
                "lists23",
            ]:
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
        if op == "mute":
            a = "status"
        if op == "mute35" and value in policy.CODES:
            name = policy.CODES[value]
            muted = self.muted(c)
            if name in muted:
                self.sql("DELETE FROM muted WHERE chat=? AND name=?", (c, name))
            elif any(
                other != name and not self.off(other) and other not in muted
                for other in SOURCES
            ):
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
            for code, name in policy.CODES.items():
                if self.off(name):
                    continue
                t, k = state.get(name, (0, "загрузка…"))
                status = (
                    time.strftime("%d.%m %H:%M", time.localtime(t)) if k == "OK" else k
                )
                lines.append(("🟢 " if k == "OK" else "⚪ ") + name + " · " + status)
                keys.append(
                    btn(("○ " if name in muted else "✓ ") + name, "mute35:" + code)
                )
            external = [
                [{"text": title + " ↗", "url": url}]
                for id, (title, url) in policy.LINKS.items()
                if policy.link_on(self, id)
            ]
            hint = (
                "\n\n↗ Открыть сайт отдельно. Эти кнопки не создают подписок."
                if external
                else ""
            )
            return self.say(
                c,
                "🌐 <b>Площадки</b>\n<i>Последняя проверка · время компьютера</i>\n\n"
                + "\n".join(lines)
                + "\n\nНажми на площадку, чтобы включить или убрать её из поиска и уведомлений. Галочка означает, что источник выбран."
                + hint,
                [keys[j : j + 2] for j in range(0, len(keys), 2)] + external + [HOME],
            )
        if op in ("fav", "all", "find", "mine", "fresh", "recentmine"):
            return self.results(c, op, i)
        if op in ("save", "un"):
            if op == "save":
                self.sql(
                    "INSERT OR IGNORE INTO fav SELECT ?,id FROM visible31 WHERE id=?",
                    (c, i),
                )
            else:
                self.sql("DELETE FROM fav WHERE chat=? AND job=?", (c, i))
            if re.fullmatch(r"view:\d{1,16}:\d{1,9}", back):
                _, sid, pos = back.split(":")
                return self.pages23(c, "view", int(sid), int(pos))
            if re.fullmatch(r"(fav|all|find|mine|fresh):\d{1,8}", back):
                part, num = back.split(":")
                return self.results(c, part, int(num))
            row = self.sql(
                "SELECT url,source,stamp,title,body,id FROM visible31 WHERE id=?", (i,)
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
            self.sql("UPDATE options22 SET wake=0 WHERE chat=?", (c,))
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
        if self.meta("hold") or self.meta("maintenance"):
            return
        pending = self.sql(
            "SELECT q.chat,q.job FROM queue q LEFT JOIN options22 o USING(chat) WHERE due<=? AND coalesce(o.wake,0)<=? ORDER BY due,job LIMIT 1",
            (now(), now()),
        ).fetchone()
        if not pending:
            return
        c, j = pending
        with self.db:
            day = time.strftime("%Y%m%d")
            cap = int(self.cfg("limit", 0))
            if (
                self.blocked(c)
                or (not self.accepted(c) and c != owner())
                or (
                    cap
                    and self.scalar(
                        "select sent from people where chat=? and day=?", c, day
                    )
                    >= cap
                )
            ):
                self.sql("delete from queue where chat=?", (c,))
                return
            start, end, zone, excluded = self.options22(c)
            wake = quiet_until(now(), start, end, zone)
            if wake:
                self.sql("UPDATE options22 SET wake=? WHERE chat=?", (wake, c))
                return
            delayed = self.sql(
                "SELECT wake FROM options22 WHERE chat=?", (c,)
            ).fetchone()[0]
            p = self.pref(c)
            digest = bool(p["rate"] or delayed)
            muted = self.muted(c)
            subs = [
                s
                for s, in self.sql(
                    "SELECT q FROM subs JOIN users USING(chat) WHERE chat=? AND enabled=1",
                    (c,),
                )
            ]
            sql = "SELECT url,source,stamp,title,body,id FROM visible31 JOIN queue ON job=id WHERE chat=? AND due<=?"
            rows = self.sql(
                sql + (" ORDER BY stamp DESC" if digest else " AND id=?"),
                (c, now()) if digest else (c, now(), j),
            ).fetchall()
            viewed = {
                x[0] for x in self.sql("SELECT job FROM seen22 WHERE chat=?", (c,))
            }
            location = geo.get(self, c)
            valid = [
                r
                for r in rows
                if r[5] not in viewed
                and r[1] not in muted
                and geo.allows(location, r)
                and accept(r, p)
                and not (excluded and contains_exclusion(r, excluded))
                and matches_any(r, subs)
            ]
            valid.sort(
                key=lambda r: (
                    -matches_any(r, subs),
                    order(r) if p["priority"] else (-r[2],),
                )
            )
            if valid:
                try:
                    if digest:
                        lines = [f"<b>🔔 Новых совпадений · {len(valid)}</b>"]
                        if delayed:
                            lines.append("🌙 За тихие часы")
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
                    self.sql(
                        "update people set sent=case when day=? then sent+1 else 1 end,day=? where chat=?",
                        (day, day, c),
                    )
                    self.sql("UPDATE prefs SET sent=sent+1 WHERE chat=?", (c,))
                except TelegramError as e:
                    if e.code == 403:
                        self.unreachable(c)
                        self.sql("DELETE FROM queue WHERE chat=?", (c,))
                    elif e.code != 400:
                        self.sql(
                            "UPDATE queue SET due=? WHERE chat=? AND due<=?",
                            (now() + e.delay, c, now()),
                        )
                        return
            if delayed:
                self.sql("UPDATE options22 SET wake=0 WHERE chat=?", (c,))
            self.sql(
                "DELETE FROM queue WHERE chat=? AND job NOT IN (SELECT id FROM visible31)",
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
            self.upkeep()
            sending = self.notify31() or self.pump()
            for name in SOURCES:
                if self.off(name) or (name == "Jobicy" and time.gmtime().tm_min == 0):
                    continue
                if name not in tasks and (
                    (name in self.force and name != "Jobicy")
                    or self.scalar("select due from schedule where source=?", name)
                    <= now()
                ):
                    self.force.discard(name)
                    due = now() + max(
                        INTERVAL.get(name, 300), int(self.cfg("interval", 0)) * 60
                    )
                    next_check[name] = due
                    with self.db:
                        self.sql("REPLACE INTO schedule VALUES(?,?)", (name, due))
                    company = None
                    if name == RUSSIA:
                        index = self.meta("rotate35") or 0
                        company = list(policy.COMPANIES)[index % len(policy.COMPANIES)]
                        with self.db:
                            self.sql(
                                "replace into meta values('rotate35',?)", (index + 1,)
                            )
                    tasks[name] = pool.submit(fetch, name, company)
            for s, f in list(tasks.items()):
                if f.done():
                    rows, status = f.result()
                    if s == "Jobicy" and status.startswith("HTTP 429 до "):
                        retry = min(int(status.split()[-1]), 2**62)
                        with self.db:
                            self.sql(
                                "update schedule set due=max(due,?) where source=?",
                                (retry, s),
                            )
                    if not self.off(s):
                        self.ingest(s, rows, status)
                    print(s, status, len(rows))
                    del tasks[s]
            try:
                self.deliver()
                busy = (
                    tasks
                    or self.sql(
                        "SELECT 1 FROM queue LEFT JOIN options22 USING(chat) WHERE due<=? AND coalesce(wake,0)<=? LIMIT 1",
                        (now() + 3, now() + 3),
                    ).fetchone()
                )
                batch = self.api(
                    "getUpdates",
                    offset=offset,
                    timeout=0 if sending else 2 if busy else 12,
                    limit=20,
                    allowed_updates=["message", "callback_query", "pre_checkout_query"],
                )
                # Telegram imposes a short deadline on checkout replies.
                for u in batch:
                    if "pre_checkout_query" in u:
                        with self.db:
                            self.checkout32(u["pre_checkout_query"])
                for u in batch:
                    with self.db:
                        try:
                            self.sql("SAVEPOINT incoming")
                            if "pre_checkout_query" not in u:
                                self.handle(u)
                            self.sql("RELEASE incoming")
                        except TelegramError as e:
                            self.sql("RELEASE incoming")
                            if e.code not in (400, 403):
                                raise
                        except Exception as ex:
                            if self.db.in_transaction:
                                try:
                                    self.sql("ROLLBACK TO incoming")
                                    self.sql("RELEASE incoming")
                                except sqlite3.Error:
                                    self.db.rollback()
                            self.fault("Обработка сообщения · " + type(ex).__name__)
                        offset = u["update_id"] + 1
                        self.sql("REPLACE INTO meta VALUES('offset',?)", (offset,))
            except TelegramError as e:
                if e.code in (401, 409, 404):
                    raise
                with self.db:
                    self.fault("Telegram · " + str(e.code))
                print("Telegram временно недоступен. Повтор через", e.delay, "сек.")
                time.sleep(e.delay)
