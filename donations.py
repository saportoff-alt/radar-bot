"""Добровольная поддержка. Состояние платежей не используется поиском."""

import re, secrets, time
from html import escape
from urllib.parse import urlsplit

DAY = 86400
PUBLIC = {"donate", "stars32", "rub32", "gift32", "own32", "paysupport", "payterms"}
OWNER = {"fund32", "link32", "toggle32", "ledger32", "refund32"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices32(
 token TEXT PRIMARY KEY,chat INTEGER,amount INTEGER,created INTEGER,
 checkout TEXT DEFAULT '',done INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS invoice_user32 ON invoices32(chat,created);
CREATE TABLE IF NOT EXISTS gifts32(
 id INTEGER PRIMARY KEY AUTOINCREMENT,charge TEXT UNIQUE,chat INTEGER,
 amount INTEGER,at INTEGER,status TEXT,token TEXT);
"""
# Только ссылки на публичные страницы для добровольной поддержки.
PAGES = {
    "donationalerts.com": r"/(?:r|c)/[\w.-]+/?",
    "donatepay.ru": r"/don/[\w.-]+/?",
    "cloudtips.ru": r"/p/[\w-]+/?",
    "tbank.ru": r"/cf/[\w-]+/?",
    "tinkoff.ru": r"/cf/[\w-]+/?",
    "yoomoney.ru": r"/to/[0-9]{8,22}/?",
    "pay.cloudtips.ru": r"/p/[\w-]+/?",
    "boosty.to": r"/[\w.-]+/(?:donate|donations)/?",
}


def public_url(raw):
    if not raw or len(raw) > 400 or not raw.isascii() or re.search(r"[\s\\?#%]", raw):
        return ""
    try:
        u = urlsplit(raw)
    except ValueError:
        return ""
    host = u.netloc.lower()
    pattern = PAGES.get(host.removeprefix("www."))
    if (
        u.scheme != "https"
        or not pattern
        or not re.fullmatch(pattern, u.path)
        or any(x in (".", "..") for x in u.path.split("/"))
    ):
        return ""
    return "https://" + host + u.path


def b(name, cmd):
    return {"text": name, "callback_data": "z:" + cmd}


def row(name, cmd):
    return [b(name, cmd)]


def clock():
    return int(time.time())


def date(t):
    return time.strftime("%d.%m.%Y %H:%M", time.localtime(t))


class Donations:
    def stars_on(self):
        return self.cfg("stars32", "1") == "1"

    def rub_url(self):
        return public_url(self.cfg("rub32"))

    def tip_button(self):
        return (
            [row("💚 Поддержать Радар", "donate")]
            if self.stars_on() or self.rub_url()
            else []
        )

    def clear32(self):
        self.sql("delete from invoices32 where created<?", (clock() - DAY,))
        self.sql("delete from gifts32 where at<?", (clock() - 90 * DAY,))

    def erase32(self, c):
        self.sql("delete from invoices32 where chat=?", (c,))
        self.sql("delete from gifts32 where chat=?", (c,))

    def checkout32(self, q):
        import core

        t = clock()
        uid = q.get("from", {}).get("id")
        token = q.get("invoice_payload", "")
        r = self.sql(
            "select chat,amount,created,checkout,done from invoices32 where token=?",
            (token,),
        ).fetchone()
        valid = bool(
            r
            and r[0] == uid
            and r[1] == q.get("total_amount")
            and q.get("currency") == "XTR"
            and t - 900 <= r[2] <= t
            and r[3] in ("", q["id"])
            and not r[4]
            and self.stars_on()
            and not self.meta("maintenance")
            and not self.blocked(uid)
            and (uid == core.owner() or self.accepted(uid))
        )
        args = {"pre_checkout_query_id": q["id"], "ok": valid}
        if valid:
            self.sql("update invoices32 set checkout=? where token=?", (q["id"], token))
        else:
            args["error_message"] = (
                "Счёт устарел или недоступен. При желании создай новый через /donate."
            )
        try:
            self.api("answerPreCheckoutQuery", **args)
        except core.TelegramError as ex:
            self.sql(
                "insert into faults values(?,?)",
                (t, "Ответ Telegram при проверке счёта · " + str(ex.code)),
            )

    def payment32(self, m):
        import core

        refund = "refunded_payment" in m
        pay = m["refunded_payment" if refund else "successful_payment"]
        c = m["chat"]["id"]
        charge = pay.get("telegram_payment_charge_id")
        token = pay.get("invoice_payload", "")
        amount = pay.get("total_amount")
        if (
            pay.get("currency") != "XTR"
            or not charge
            or not isinstance(amount, int)
            or not token.startswith("radar32_")
        ):
            return
        prev = self.sql(
            "select id,status,chat,amount,token from gifts32 where charge=?", (charge,)
        ).fetchone()
        if prev:
            if prev[2:] != (c, amount, token):
                return
            if refund and prev[1] != "returned":
                self.sql(
                    "update gifts32 set status='returned' where charge=?", (charge,)
                )
            return
        inv = self.sql(
            "select chat,amount,done from invoices32 where token=?", (token,)
        ).fetchone()
        if not inv or inv[:2] != (c, amount):
            self.fault(
                "Операция Stars без соответствующего счёта. Проверь историю Telegram."
            )
            return
        state = "returned" if refund else "verify" if inv[2] else "paid"
        j = self.sql(
            "insert into gifts32(charge,chat,amount,at,status,token) values(?,?,?,?,?,?)",
            (charge, c, amount, clock(), state, token),
        ).lastrowid
        self.sql("update invoices32 set done=1 where token=?", (token,))
        if state == "verify":
            self.fault(f"Дополнительное списание Stars №{j}. Сверь историю Telegram.")
        if state == "paid":
            try:
                self.api(
                    "sendMessage",
                    chat_id=c,
                    text=f"💚 Спасибо за поддержку Радара!\n\nПолучено {amount} ⭐ · №{j}. Твой вклад помогает развивать проект. Все функции остаются бесплатными для каждого.\n\nВопросы — /paysupport",
                    reply_markup={"inline_keyboard": [core.HOME]},
                )
            except core.TelegramError:
                pass

    def donations32(self, c, op, p, val, approved, show, prompt, confirm):
        import core

        back = row("‹ К поддержке проекта", "donate")
        settings = row("‹ Донаты", "fund32")
        if op == "paysupport":
            history = [
                f"№{i} · {date(t)} · {a} ⭐"
                + (" · возврат" if state == "returned" else "")
                for i, t, a, state in self.sql(
                    "select id,at,amount,status from gifts32 where chat=? order by id desc limit 5",
                    (c,),
                )
            ]
            return show(
                "💬 <b>Помощь с донатом</b>\n\nДля вопроса или возврата Stars укажи номер операции, дату и сумму. Рублёвые переводы проходят на внешнем сайте. Проверь перевод там. Не присылай реквизиты, пароли или коды.\n\n"
                + "\n".join(history),
                [row("Написать администрации", "ask:2")],
            )
        if op == "payterms":
            return show(
                "<b>Добровольная поддержка</b>\n"
                + escape(self.cfg("who"))
                + "\n\nПеревод разовый. Услуги, доступ к вакансиям, приоритет и другие преимущества за него не предоставляются. Регулярных списаний нет. Прежде чем подтвердить, проверь сумму и получателя.\n\nСчёт Stars действует 15 минут. Для сверки и возврата бот хранит ID чата, сумму, время, статус и идентификаторы операции в рабочей базе до 90 дней или до удаления профиля. Данные счетов очищаются через сутки при почасовой очистке. История Telegram и резервные копии существуют отдельно. До удаления профиля сохрани квитанцию для обращения.\n\nРублёвый перевод оформляется вне бота по правилам внешней площадки. Бот не проверяет его статус. По вопросам и возвратам — /paysupport.",
                [back],
            )
        if op == "donate":
            rows = []
            if self.stars_on():
                rows.append(row("⭐ Telegram Stars", "stars32"))
            if self.rub_url():
                rows.append(row("₽ Поддержать в рублях ↗", "rub32"))
            return show(
                "<b>💚 Поддержать Радар</b>\n\nПоиск работы, уведомления и все остальные функции бесплатны для каждого.\n\nЕсли Радар тебе пригодился, можешь помочь с оплатой сервера и развитием проекта. Сумму выбираешь ты. Разовый донат, без подписки и привилегий."
                + ("" if rows else "\n\nПриём поддержки сейчас отключён."),
                rows + [[b("Условия", "payterms"), b("Помощь", "paysupport")]],
            )
        if op == "rub32":
            url = self.rub_url()
            if not url:
                return show("Рублёвая ссылка отключена.", [back])
            return show(
                "💚 <b>Поддержка в рублях</b>\n\nОткроется внешний сайт <b>"
                + escape(urlsplit(url).hostname)
                + "</b>. Выбери разовый перевод и проверь получателя, сумму и комиссию перед подтверждением.\n\nДанные карты в бот вводить не нужно. Статус перевода смотри на сайте.",
                [[{"text": "Открыть страницу донатов ↗", "url": url}], back],
            )
        if op in ("stars32", "gift32", "own32"):
            if not self.stars_on() or self.meta("maintenance"):
                return show("Приём Stars сейчас отключён.", [back])
            if op == "stars32":
                return show(
                    "<b>⭐ Выбери сумму</b>\n\nРазовая поддержка без подписки. Telegram покажет счёт и отдельно попросит подтвердить списание. Условия и хранение данных — /terms.",
                    [
                        [b(f"{v} ⭐", "gift32:" + str(v)) for v in a]
                        for a in ((10, 25, 50), (100, 250, 500))
                    ]
                    + [row("Своя сумма", "own32"), back],
                )
            if op == "own32" and val is None:
                return prompt(
                    "own32", "Сколько звёзд отправить? Введи целое число от 1 до 1000."
                )
            s = p if op == "gift32" else val
            if not re.fullmatch("[1-9][0-9]{0,3}", s or "") or int(s) > 1000:
                return prompt("own32", "Нужно число от 1 до 1000.")
            amount = int(s)
            if (
                self.scalar(
                    "select count(*) from invoices32 where chat=? and created>?",
                    c,
                    clock() - 60,
                )
                >= 5
            ):
                return show(
                    "Уже создано пять счетов за минуту. Подожди немного.", [back]
                )
            token = "radar32_" + secrets.token_urlsafe(18)
            self.sql(
                "insert into invoices32(token,chat,amount,created) values(?,?,?,?)",
                (token, c, amount, clock()),
            )
            try:
                self.api(
                    "sendInvoice",
                    chat_id=c,
                    title="Поддержать Радар",
                    description="Разовая добровольная поддержка проекта. Все функции бесплатны. Донат не даёт преимуществ. Помощь — /paysupport.",
                    payload=token,
                    provider_token="",
                    currency="XTR",
                    prices=[dict(label="Поддержка проекта", amount=amount)],
                    start_parameter="radar_support",
                )
            except core.TelegramError as ex:
                self.sql("delete from invoices32 where token=?", (token,))
                self.sql(
                    "insert into faults values(?,?)",
                    (clock(), "Счёт Stars · " + str(ex.code)),
                )
                return show(
                    "Не удалось подтвердить создание счёта. Если он появился, не оплачивай его. Попробуй позже.",
                    [back],
                )
            return
        if c != core.owner():
            return show("Нет доступа.")
        if op == "fund32":
            count, total = self.sql(
                "select count(*),coalesce(sum(amount),0) from gifts32 where status='paid'"
            ).fetchone()
            return show(
                f"<b>💚 Поддержка проекта</b>\n\nStars · "
                + ("включены" if self.stars_on() else "выключены")
                + f"\nПодтверждено в базе · {count} переводов на {total} ⭐\nОперации хранятся до 90 дней. Баланс проверяй в Telegram.\n\nРубли · "
                + escape(self.rub_url() or "ссылка не задана")
                + "\nПоступления в рублях смотри у платёжного сервиса.",
                [
                    row(
                        "Выключить Stars" if self.stars_on() else "Включить Stars",
                        "toggle32:" + ("0" if self.stars_on() else "1"),
                    ),
                    row("Операции и возвраты", "ledger32:0"),
                    row("Настроить ссылку ₽", "link32"),
                ]
                + ([row("Убрать ссылку ₽", "link32:off")] if self.rub_url() else []),
            )
        if op == "toggle32" and p in ("0", "1"):
            if not approved:
                return confirm(
                    "toggle32:" + p,
                    ("Включить" if p == "1" else "Отключить") + " приём Stars?",
                )
            self.put("stars32", p)
            if p == "0":
                self.sql(
                    "update invoices32 set created=created-901 where done=0 and created>?",
                    (clock() - 900,),
                )
            self.audit(c, "Приём Stars · " + p)
            return show("Настройка сохранена. Открой /menu.", [settings])
        if op == "link32":
            if p == "off":
                if not approved:
                    return confirm(
                        "link32:off",
                        "Убрать кнопку рублей? Уже отправленные внешние ссылки сохранятся.",
                    )
                url = ""
            else:
                if val is None:
                    return prompt(
                        "link32",
                        "Пришли только публичную HTTPS-ссылку на свою страницу разовых донатов. Поддерживаются DonationAlerts, DonatePay, CloudTips, Т-Банк /cf/ и ЮMoney /to/. Убери параметры после ?. Не присылай номер карты, секреты или ссылку на личный кабинет.",
                    )
                url = public_url(val)
                if not url:
                    return show(
                        "Ссылка не распознана. Проверь формат в START.txt. Текущая настройка сохранена.",
                        [settings],
                    )
                if not approved:
                    return confirm(
                        "link32",
                        "Проверь получателя и доступность разового перевода в рублях. Опубликовать эту ссылку в боте?\n<code>"
                        + escape(url)
                        + "</code>",
                        url,
                    )
            self.put("rub32", url)
            self.audit(c, "Ссылка ₽ обновлена")
            return show("Готово. Проверь через /donate.", [settings])
        if op == "ledger32":
            page = max(0, min(int(p or 0), 1000000))
            data = self.sql(
                "select id,at,amount,status from gifts32 order by id desc limit 9 offset ?",
                (page,),
            ).fetchall()
            names = {
                "paid": "получено",
                "returned": "возвращено",
                "verify": "сверить",
                "unknown": "сверить возврат",
            }
            rows = [
                row(
                    f"№{i} · {date(t)} · {amount} ⭐ · {names.get(state,state)}",
                    f"refund32:{i}",
                )
                for i, t, amount, state in data[:8]
            ]
            if page:
                rows.append(row("Назад", "ledger32:" + str(page - 8)))
            if len(data) > 8:
                rows.append(row("Далее", "ledger32:" + str(page + 8)))
            return show(
                (
                    "Выбери операцию для полного возврата. Сначала сверь её с историей Telegram."
                    if rows
                    else "Операций пока нет."
                ),
                rows + [settings],
            )
        if op == "refund32":
            i = int(p)
            r = self.sql(
                "select charge,chat,amount,status,at from gifts32 where id=?", (i,)
            ).fetchone()
            if not r or r[3] not in ("paid", "verify"):
                return show("Возврат недоступен. Проверь историю Telegram.", [settings])
            charge, uid, amount, state, t = r
            if not approved:
                return confirm(
                    "refund32:" + p,
                    f"Полностью вернуть {amount} ⭐ отправителю?\n№{i} · {date(t)}\nВозврат нельзя отменить.",
                    charge,
                )
            if val != charge:
                return show("Операция изменилась.", [settings])
            try:
                ok = self.api(
                    "refundStarPayment", user_id=uid, telegram_payment_charge_id=charge
                )
            except core.TelegramError as ex:
                if ex.code == 429:
                    return show("Лимит Telegram. Повтори позже.", [settings])
                ok = False
            self.sql(
                "update gifts32 set status=? where id=?",
                ("returned" if ok else "unknown", i),
            )
            self.audit(
                c, "Возврат Stars №" + p + (" выполнен" if ok else " требует сверки")
            )
            return show(
                (
                    "Telegram подтвердил возврат."
                    if ok
                    else "Нет подтверждения. Автоповтора не будет. Проверь операцию в Telegram."
                ),
                [settings],
            )
