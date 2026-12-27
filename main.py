"""Облачный запуск Радара без ввода токена в консоль."""

import os
import re
import shutil
import sqlite3
import time
import sys
from pathlib import Path
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import core
import owner


def log(*parts):
    print(*parts, flush=True)


def validate(db, bot_id):
    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise ValueError("Проверка SQLite не пройдена")
    row = db.execute("SELECT bot,admin FROM transfer_info").fetchone()
    if not row or row[0] != bot_id:
        raise ValueError("Файл для другого бота")
    for name in ("users", "jobs", "subs", "fav", "prefs", "queue", "meta"):
        db.execute("SELECT 1 FROM " + name + " LIMIT 1")
    return int(row[1])


def import_once(folder, bot_id):
    live = folder / f"radar-{bot_id}.sqlite3"
    src = folder / f"transfer-{bot_id}.sqlite3"
    lock = folder / f"imported-{bot_id}"
    if not live.exists():
        if lock.exists():
            raise ValueError(
                "Основная база отсутствует после переноса. Восстанови резервную копию."
            )
        if not src.is_file():
            return None
        tmp = folder / f"new-{bot_id}.tmp"
        tmp.unlink(missing_ok=True)
        with closing(
            sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)
        ) as source, closing(sqlite3.connect(tmp)) as out:
            source.backup(out)
            validate(out, bot_id)
        tmp.replace(live)
    with closing(sqlite3.connect(live)) as db:
        admin = validate(db, bot_id)
    lock.touch()
    return live, admin


def backups(bot, folder, bot_id):
    target = folder / f"backup-{bot_id}.sqlite3"
    temp = target.with_suffix(".tmp")
    retry = 0

    def maintain():
        nonlocal retry
        if time.time() < retry:
            return
        retry = time.time() + 1800
        try:
            if not target.exists() or time.time() - target.stat().st_mtime >= 86400:
                size = (
                    bot.sql("pragma page_count").fetchone()[0]
                    * bot.sql("pragma page_size").fetchone()[0]
                )
                if shutil.disk_usage(folder).free < size + 10_000_000:
                    raise OSError()
                temp.unlink(missing_ok=True)
                with closing(sqlite3.connect(temp)) as cp:
                    bot.db.backup(cp)
                    validate(cp, bot_id)
                temp.replace(target)
            bot.backup_label = time.strftime(
                "%d.%m %H:%M", time.localtime(target.stat().st_mtime)
            )
        except (OSError, sqlite3.Error, ValueError):
            bot.backup_label = "ошибка, проверь диск"
            with bot.db:
                bot.fault("Ошибка ежедневной копии")
            log("Не удалось сделать копию базы. Проверь место.")

    return maintain


def serve(api, bot_id, folder):
    with (folder / f"run-{bot_id}.lock").open("a") as f:
        if os.name == "posix":
            import fcntl

            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("Вторая копия уже запущена")
        log(
            "Ожидаю файл transfer-число.sqlite3 в data. До импорта обновления Telegram не читаю."
        )
        while True:
            try:
                pair = import_once(folder, bot_id)
                if pair:
                    break
            except (sqlite3.Error, ValueError) as e:
                log(
                    "Не удалось проверить снимок. Проверь имя, целостность и ID бота.",
                    type(e).__name__,
                )
            time.sleep(15)
        path, owner.admin_id = pair
        if owner.admin_id <= 0:
            raise ValueError("В базе переноса отсутствует ID владельца")
        try:
            path.chmod(0o600)
            folder.chmod(0o700)
        except OSError:
            log("Проверьте права доступа к data на хостинге")
        bot = core.Radar(path, api)
        profile = folder / "operator.txt"
        if not bot.cfg("who") and profile.is_file():
            who = profile.read_text(encoding="utf-8-sig").strip()
            if 6 <= len(who) <= 200:
                with bot.db:
                    bot.put("who", who)
        bot.maintenance = backups(bot, folder, bot_id)
        log(
            "База подключена. Подписок:",
            bot.sql("SELECT count(*) FROM subs").fetchone()[0],
        )
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                bot.run(pool)
        finally:
            bot.db.close()


def main():
    os.umask(0o077)
    os.environ.setdefault("TZ", "Asia/Yekaterinburg")
    if hasattr(time, "tzset"):
        time.tzset()
    token = (
        os.getenv("BOT_TOKEN")
        or os.getenv("TELEGRAM_BOT_TOKEN")
        or os.getenv("API_TOKEN")
        or ""
    ).strip()
    if not re.fullmatch(r"\d+:[\w-]{20,}", token):
        log("Нет токена. Заполни поле Bot Token на хостинге.")
        return 1
    folder = Path(os.getenv("DATA_DIR") or "/app/data")
    folder.mkdir(parents=True, exist_ok=True)
    api = core.client(token)
    while True:
        try:
            me = api("getMe")
            if api("getWebhookInfo").get("url"):
                log("Активен webhook. Нужен Long polling. Подключение не изменено.")
                return 1
            serve(api, me["id"], folder)
        except core.TelegramError as e:
            if e.code in (401, 409, 404):
                log("Проверь старую копию бота (409) или токен (401/404). Код", e.code)
                return 1
            log("Нет связи с Telegram. Повтор через", e.delay, "с.")
            time.sleep(max(e.delay, 10))
        except (KeyboardInterrupt, SystemExit):
            return 0
        except Exception as e:
            try:
                if owner.admin_id:
                    api(
                        "sendMessage",
                        chat_id=owner.admin_id,
                        text="Радар · перезапуск после ошибки " + type(e).__name__,
                    )
            except core.TelegramError:
                pass
            log("Ошибка процесса", type(e).__name__, "Повтор через минуту.")
            time.sleep(60)


if __name__ == "__main__":
    sys.exit(main())
