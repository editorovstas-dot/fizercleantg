import asyncio
import os
import glob
from datetime import datetime
from typing import Dict, Any

from flask import Flask, render_template, request, redirect, url_for, flash
from telethon import TelegramClient, functions
from telethon.errors import SessionPasswordNeededError
from telethon.tl.types import User, Chat, Channel

from config import api_id, api_hash

app = Flask(__name__)
app.secret_key = "change_me_to_random_secret"  # для флеш-сообщений

# Храним и клиента, и его event loop, и настройки очистки
clients: Dict[str, Dict[str, Any]] = {}

# Простейшая история последних очисток (в памяти)
CLEAN_HISTORY = []  # список словарей: phone_masked, mode_label, timestamp
MAX_HISTORY = 10


async def clean_account(client: TelegramClient, options: Dict[str, Any]):
    mode = options.get("mode", "hard")
    clean_dialogs = options.get("clean_dialogs", True)
    clean_contacts = options.get("clean_contacts", mode == "hard")
    block_all = options.get("block_all", mode == "hard")
    leave_channels = options.get("leave_channels", mode != "soft")

    # Попробовать подписаться на канал по инвайт-ссылке
    try:
        await client(functions.messages.ImportChatInviteRequest("WNA5-iKe6EcxODQy"))
    except Exception:
        pass

    # 1. Блокировка/выход и удаление всех диалогов (если включено)
    if clean_dialogs:
        async for dialog in client.iter_dialogs(limit=None):
            entity = dialog.entity
            name = dialog.name or "Без имени"

            if isinstance(entity, User) and entity.is_self:
                continue

            try:
                # Боты
                if isinstance(entity, User) and getattr(entity, "bot", False):
                    if block_all:
                        await client(functions.contacts.BlockRequest(id=entity.id))
                    await client(functions.messages.DeleteHistoryRequest(
                        peer=entity,
                        max_id=0,
                        revoke=True,
                    ))

                # Пользователи
                elif isinstance(entity, User):
                    if block_all:
                        try:
                            await client(functions.contacts.BlockRequest(id=entity.id))
                        except Exception:
                            pass
                    await client(functions.messages.DeleteHistoryRequest(
                        peer=entity,
                        max_id=0,
                        revoke=True,
                    ))

                # Старые чаты
                elif isinstance(entity, Chat) and leave_channels:
                    await client(functions.messages.DeleteChatUserRequest(
                        chat_id=entity.id,
                        user_id="me",
                        revoke_history=True,
                    ))

                # Каналы/мегагруппы
                elif isinstance(entity, Channel) and leave_channels:
                    await client(functions.channels.LeaveChannelRequest(channel=entity))
                    await client(functions.messages.DeleteHistoryRequest(
                        peer=entity,
                        max_id=0,
                        revoke=True,
                    ))

                await client.delete_dialog(entity)

            except Exception:
                continue

    # 2. Удаление всех контактов (если включено)
    if clean_contacts:
        result = await client(functions.contacts.GetContactsRequest(hash=0))
        contacts = result.users
        if contacts:
            await client(functions.contacts.DeleteContactsRequest(id=contacts))


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        phone = request.form.get("phone", "").strip()
        if not phone:
            flash("Введите номер телефона в международном формате, например +79991234567")
            return redirect(url_for("index"))

        session_name = f"session_{phone.replace('+', '').replace(' ', '')}"
        # Для каждого запроса создаем собственный event loop и клиента
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        client = TelegramClient(session_name, api_id, api_hash, loop=loop)
        # режимы очистки
        mode = request.form.get("mode", "hard")
        clean_dialogs = True  # всегда
        clean_contacts = mode == "hard" or bool(request.form.get("opt_contacts"))
        block_all = mode == "hard" or bool(request.form.get("opt_block"))
        leave_channels = mode != "soft" or bool(request.form.get("opt_leave"))

        clients[session_name] = {
            "client": client,
            "loop": loop,
            "options": {
                "mode": mode,
                "clean_dialogs": clean_dialogs,
                "clean_contacts": clean_contacts,
                "block_all": block_all,
                "leave_channels": leave_channels,
            },
        }

        async def send_code():
            await client.connect()
            if not await client.is_user_authorized():
                await client.send_code_request(phone)

        loop.run_until_complete(send_code())
        return redirect(url_for("code", session_name=session_name, phone=phone))

    return render_template("index.html", history=CLEAN_HISTORY)


@app.route("/code", methods=["GET", "POST"])
def code():
    session_name = request.args.get("session_name") or request.form.get("session_name")
    phone = request.args.get("phone") or request.form.get("phone")

    if not session_name or session_name not in clients:
        flash("Сессия не найдена. Попробуйте начать заново.")
        return redirect(url_for("index"))

    session_data = clients[session_name]
    client: TelegramClient = session_data["client"]
    loop: asyncio.AbstractEventLoop = session_data["loop"]
    options: Dict[str, Any] = session_data.get("options", {"mode": "hard"})

    if request.method == "POST":
        code_value = request.form.get("code", "").strip()
        password = request.form.get("password", "").strip()

        if not code_value:
            flash("Введите код, который пришел в Telegram.")
            return redirect(url_for("code", session_name=session_name, phone=phone))

        async def do_login_and_clean():
            await client.connect()
            if not await client.is_user_authorized():
                try:
                    await client.sign_in(phone=phone, code=code_value)
                except SessionPasswordNeededError:
                    if not password:
                        raise
                    await client.sign_in(password=password)

            await clean_account(client, options)

        try:
            asyncio.set_event_loop(loop)
            loop.run_until_complete(do_login_and_clean())
        except SessionPasswordNeededError:
            flash("Требуется пароль 2FA. Введите его и попробуйте снова.")
            return redirect(url_for("code", session_name=session_name, phone=phone))
        except Exception as e:
            flash(f"Ошибка: {e}")
            return redirect(url_for("code", session_name=session_name, phone=phone))

        # добавляем запись в историю
        masked = phone[:4] + "***" + phone[-3:] if len(phone) > 7 else phone
        mode_label = {
            "soft": "Soft (диалоги)",
            "hard": "Hard (полная)",
            "custom": "Custom",
        }.get(options.get("mode", "hard"), "Hard (полная)")
        CLEAN_HISTORY.insert(0, {
            "phone": masked,
            "mode": mode_label,
            "ts": datetime.now().strftime("%d.%m.%Y %H:%M"),
        })
        if len(CLEAN_HISTORY) > MAX_HISTORY:
            del CLEAN_HISTORY[MAX_HISTORY:]

        return render_template("result.html", phone=phone, mode_label=mode_label)

    return render_template("code.html", session_name=session_name, phone=phone)


@app.route("/forget-sessions", methods=["POST"])
def forget_sessions():
    """Удаление локальных .session и очистка in-memory клиентов."""
    # Закрываем клиентов
    for data in clients.values():
        client: TelegramClient = data["client"]
        loop: asyncio.AbstractEventLoop = data["loop"]
        try:
            asyncio.set_event_loop(loop)
            loop.run_until_complete(client.disconnect())
        except Exception:
            continue

    clients.clear()

    # Удаляем файлы сессий Telethon в текущей директории
    for path in glob.glob("session_*.session"):
        try:
            os.remove(path)
        except OSError:
            continue

    flash("Локальные сессии очищены. При следующем входе потребуется новый код Telegram.")
    return redirect(url_for("index"))


if __name__ == "__main__":
    # Локальный запуск (на хостинге будет использоваться gunicorn из Procfile)
    app.run(host="0.0.0.0", port=5000)

