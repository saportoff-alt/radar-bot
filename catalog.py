"""Названия и условия поиска. Порядок первых семи сохранён для старых кнопок."""

from datetime import datetime
from urllib.parse import urlsplit
import json
import geo

EXTRA = {
    "Freelancer.com": "https://www.freelancer.com/rss.xml",
    "Djinni": "https://djinni.co/jobs/rss/",
    "Jobicy": "https://jobicy.com/api/v2/remote-jobs?count=50",
    "Arbeitnow": "https://www.arbeitnow.com/api/job-board-api",
}
INTERVAL = {"Jobicy": 3900, "Arbeitnow": 3600, "Djinni": 900, "FL.ru": 3600}
PROJECTS = {"Freelancehunt", "Freelancer.com", "FL.ru"}


def json_feed(name, raw, clean):
    origin = urlsplit(EXTRA[name]).hostname
    data = json.loads(raw)
    items = []
    for r in data["jobs" if name == "Jobicy" else "data"]:
        try:
            url = r["url"]
            u = urlsplit(url)
            if u.netloc != origin or u.scheme != "https" or len(url) > 900:
                continue
            if name == "Jobicy":
                stamp = int(datetime.fromisoformat(r["pubDate"]).timestamp())
                title = clean(r["jobTitle"])
                salary = ""
                if (
                    r.get("salaryMin")
                    and r.get("salaryMax")
                    and r.get("salaryCurrency")
                ):
                    period = {"yearly": "год", "monthly": "мес.", "hourly": "час"}.get(
                        r.get("salaryPeriod"), r.get("salaryPeriod") or ""
                    )
                    salary = (
                        f"{r['salaryMin']}–{r['salaryMax']} {r['salaryCurrency']}"
                        + (f" / {period}" if period else "")
                    )
                details = [r.get("companyName"), r.get("jobGeo"), salary]
                body = r.get("jobExcerpt") or r.get("jobDescription", "")
            else:
                stamp = int(r["created_at"])
                title = clean(r["title"])
                details = [
                    r.get("company_name"),
                    r.get("location"),
                    "Remote" if r.get("remote") else "",
                ]
                body = r.get("description", "")
            desc = (
                " · ".join(clean(x) for x in details if x) + "\n" + clean(body[:9000])
            )
            desc = geo.abroad(name, clean(details[1] or "")) + desc
            if title and 0 < stamp < 4102444800:
                items.append((url, name, stamp, title[:240], desc[:2000]))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    if not items:
        raise ValueError("JSON")
    return items


TOPICS = [
    (
        "Видеомонтаж",
        "видеомонтаж, монтаж видео, монтажёр, видеоредактор, reels, shorts, davinci, premiere pro, видеоролик, смонтировать, монтаж ролик, video edit, video production, монтаж шортс, рилс",
    ),
    (
        "Графический дизайн",
        "графический дизайн, графического дизайн, логотип, баннер, иллюстратор, photoshop, graphic design, grafikdesign, logo design, полиграф, отрисовать",
    ),
    (
        "Разработка ПО",
        "программист, разработчик, программирование, software engineer, software developer, developer, softwareentwickler, програмування",
    ),
    (
        "Фотография",
        "фотограф, фотосъем, ретуш, photographer, photography, photo edit, retouch",
    ),
    (
        "Копирайтинг",
        "копирайт, рерайт, редактор текст, написание статей, copywrit, content writ, text editor, написать стать",
    ),
    (
        "SMM",
        "smm, контент-менеджер, ведение соц, продвижение в соц, social media, контент для соц",
    ),
    (
        "Озвучка",
        "озвуч, диктор, закадровый голос, voice over, voiceover, voice actor, voice talent",
    ),
    (
        "Моушн-дизайн",
        "моушн, анимаци, motion design, animation, after effects, motion graphic, анимирован",
    ),
    (
        "Звук и музыка",
        "звукореж, сведение трек, аудиомонтаж, саунд-диз, sound design, audio edit, audio engineer, music produc, композитор",
    ),
    (
        "3D-графика",
        "3d модел, 3d-модел, 3d artist, 3d render, blender, 3ds max, визуализатор, 3d design",
    ),
    (
        "Видеосъёмка",
        "видеограф, видеосъем, видеооператор, videograph, camera operator, снять ролик, cinematograph",
    ),
    (
        "Веб-дизайн",
        "веб-дизайн, веб дизайн, дизайн сайта, дизайн лендинга, web design, webdesign, landing page design, tilda",
    ),
    (
        "UX / UI",
        "ux/ui, ui/ux, product designer, ux design, ui design, figma, дизайн интерфейс, продуктовый дизайнер",
    ),
    (
        "Иллюстрация",
        "иллюстрац, иллюстратор, illustrator, illustration, digital artist, character design, нарисовать персонаж",
    ),
    (
        "Презентации",
        "дизайн презентац, сделать презентац, презентацию, powerpoint, pitch deck, presentation design",
    ),
    (
        "Интерьеры",
        "дизайн интерьер, дизайнер интерьер, планировка квартир, interior design, innenarchitekt, интерьерн",
    ),
    (
        "Frontend",
        "frontend, front-end, front end, react.js, react developer, vue.js, angular developer, верстальщик, верстка сайт",
    ),
    (
        "Backend",
        "backend, back-end, back end, python developer, python-разработ, django, fastapi, php developer, java developer, golang, node.js",
    ),
    (
        "Мобильные приложения",
        "android developer, ios developer, ios-разработ, android-разработ, flutter, react native, mobile developer, мобильное приложение, mobile app",
    ),
    (
        "Тестирование",
        "тестировщик, тестирование по, qa engineer, quality assurance, software tester, manual qa, automation qa, qa automation",
    ),
    (
        "DevOps",
        "devops, site reliability engineer, platform engineer, инженер инфраструктуры, cloud engineer, системный администратор",
    ),
    (
        "Данные и ИИ",
        "аналитик данных, data analyst, data engineer, data scien, machine learning, ai engineer, нейросет, llm engineer, bi analyst",
    ),
    (
        "SEO",
        "seo, поисковая оптимизац, продвижение сайта, search engine optim, suchmaschinenoptimierung",
    ),
    (
        "Реклама",
        "таргетолог, таргетирован, контекстная реклама, директолог, google ads, ppc, media buyer, performance market, paid social, яндекс директ",
    ),
    (
        "Маркетплейсы",
        "маркетплейс, wildberries, ozon, карточки товар, карточек товар, marketplace manager, ecommerce manager, e-commerce manager",
    ),
    (
        "Переводы",
        "переводчик, перевести текст, перевод текст, translator, translation, локализаци, localization specialist, übersetzer",
    ),
    (
        "Продажи",
        "менеджер по продаж, менеджер продаж, sales manager, account executive, sales representative, business development manager, vertriebsmitarbeiter",
    ),
    (
        "Поддержка",
        "оператор чата, техподдержк, технической поддержки, customer support, support specialist, customer service, kundenservice, support engineer",
    ),
    (
        "Управление проектами",
        "руководитель проект, менеджер проект, проектный менеджер, project manager, projektmanager, product manager, продакт-менеджер, scrum master",
    ),
    (
        "HR и подбор",
        "рекрутер, подбор персонал, подбору персонал, hr manager, hr business partner, recruiter, talent acquisition, personalreferent",
    ),
    ("Бухгалтер", "бухгалтер, главбух, бухгалтерский учёт, accountant, bookkeeper"),
    ("Тракторист", "тракторист, водитель трактора, механизатор, tractor driver"),
    ("Юрист", "юрист, юрисконсульт, юридическая консультация, lawyer, legal counsel"),
]
GROUPS = [
    ("🎬 Видео и звук", [0, 10, 7, 6, 8, 3]),
    ("🎨 Дизайн", [1, 11, 12, 13, 9, 15]),
    ("💻 Разработка", [2, 16, 17, 18, 19, 20]),
    ("📣 Контент и реклама", [5, 4, 22, 23, 24, 14]),
    ("💼 Бизнес и услуги", [21, 26, 27, 28, 29, 25, 30, 32]),
    ("🚜 Сельское хозяйство", [31]),
]

RUSSIA = "Работа России"
EXTRA[RUSSIA] = "https://opendata.trudvsem.ru/api/v1/vacancies?offset=0&limit=100"
INTERVAL[RUSSIA] = 900


def russian_feed(raw, clean):
    items = []
    for obj in json.loads(raw)["results"]["vacancies"]:
        try:
            r = obj["vacancy"]
            url = r["vac_url"]
            if not url.startswith("https://trudvsem.ru/vacancy/") or len(url) > 900:
                continue
            stamp = int(datetime.fromisoformat(r["date_modify"]).timestamp())
            title = clean(r["job-name"])
            salary = clean(r.get("salary"))
            company = (r.get("company") or {}).get("name")
            location = (r.get("region") or {}).get("name")
            created = datetime.fromisoformat(r["creation-date"]).date()
            meta = " · ".join(
                clean(v)
                for v in [
                    location,
                    company,
                    salary + " " + r.get("currency", "") if salary else "",
                    r.get("schedule"),
                ]
                if v
            )
            place = geo.russian(location, r.get("addresses"), clean)
            body = (
                f"Создано {created:%d.%m.%Y} · {meta}\n"
                + place
                + clean(r.get("duty") or r.get("requirements"))
            )
            if title and 0 < stamp < 4102444800:
                items.append((url, RUSSIA, stamp, title[:240], body[:2000]))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    if not items:
        raise ValueError("JSON")
    return items
