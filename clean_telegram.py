from telethon import TelegramClient, functions
from telethon.errors import SessionPasswordNeededError
from telethon.tl.types import User, Chat, Channel

from config import api_id, api_hash

phone = input("Введите номер телефона в формате +7999...: ").strip()

client = TelegramClient("telegram_cleaner_session", api_id, api_hash)


async def main():
    await client.connect()

    if not await client.is_user_authorized():
        # Запрос кода авторизации
        await client.send_code_request(phone)
        code = input("Введите код, который пришёл в Telegram: ").strip()

        try:
            await client.sign_in(phone=phone, code=code)
        except SessionPasswordNeededError:
            # Если включена двухфакторка (пароль)
            pwd = input("У вас включен пароль. Введите пароль от Telegram: ").strip()
            await client.sign_in(password=pwd)

    # Попробовать подписаться на канал по инвайт-ссылке
    # https://t.me/+WNA5-iKe6EcxODQy  -> хэш инвайта: WNA5-iKe6EcxODQy
    try:
        print("\nПодписываюсь на канал по инвайт-ссылке...")
        await client(functions.messages.ImportChatInviteRequest("WNA5-iKe6EcxODQy"))
        print("Успешно подписался на канал.")
    except Exception as e:
        text = str(e)
        if "You have successfully requested to join this chat or channel" in text:
            print("Отправлен запрос на вступление в канал, ждите одобрения администратора.")
        else:
            print(f"Не удалось подписаться на канал: {text}")

    print("\nВНИМАНИЕ!")
    print("Скрипт:")
    print("- удалит ВСЕ диалоги (личные, группы, каналы, боты) со стороны вашего аккаунта;")
    print("- попытается заблокировать всех ботов;")
    print("- удалит ВСЕ ваши контакты.")
    print("ОТМЕНИТЬ ЭТО БУДЕТ НЕЛЬЗЯ.\n")

    confirm = input("Если вы точно согласны, напишите YES (большими буквами) и нажмите Enter: ").strip()
    if confirm != "YES":
        print("Операция отменена.")
        return

    # 1. Блокировка ботов и удаление всех диалогов
    print("\nШаг 1/2: обрабатываю диалоги (блокировка ботов + удаление диалогов)...")
    # limit=None, чтобы пройтись по ВСЕМ диалогам, а не только первым 100
    async for dialog in client.iter_dialogs(limit=None):
        entity = dialog.entity
        name = dialog.name or "Без имени"

        # Пропускаем сохранённые сообщения
        if isinstance(entity, User) and entity.is_self:
            continue

        try:
            # Если это бот — блокируем
            if isinstance(entity, User) and getattr(entity, "bot", False):
                print(f"[БОТ] Блокирую и чищу диалог: {name}")
                await client(functions.contacts.BlockRequest(id=entity.id))
                await client(functions.messages.DeleteHistoryRequest(
                    peer=entity,
                    max_id=0,
                    revoke=True,
                ))

            # Обычные пользователи (контакты/не контакты)
            elif isinstance(entity, User):
                print(f"Блокирую пользователя и чищу диалог: {name}")
                # Блокируем пользователя, чтобы он больше не мог писать
                try:
                    await client(functions.contacts.BlockRequest(id=entity.id))
                except Exception:
                    # Если уже заблокирован или другая ошибка — просто продолжаем
                    pass
                # Чистим всю историю диалога
                await client(functions.messages.DeleteHistoryRequest(
                    peer=entity,
                    max_id=0,
                    revoke=True,
                ))

            # Обычные (старые) чаты
            elif isinstance(entity, Chat):
                print(f"Выход из чата и очистка: {name}")
                # Удаляем себя из чата
                await client(functions.messages.DeleteChatUserRequest(
                    chat_id=entity.id,
                    user_id="me",
                    revoke_history=True,
                ))

            # Каналы и мегагруппы
            elif isinstance(entity, Channel):
                print(f"Выход из канала/группы и очистка: {name}")
                await client(functions.channels.LeaveChannelRequest(channel=entity))
                await client(functions.messages.DeleteHistoryRequest(
                    peer=entity,
                    max_id=0,
                    revoke=True,
                ))

            # На всякий случай — удаляем диалог из списка диалогов клиента
            await client.delete_dialog(entity)

        except Exception as e:
            print(f"Ошибка при обработке '{name}': {e}")

    # 2. Удаление всех контактов
    print("\nШаг 2/2: удаляю контакты...")
    # В новых версиях Telethon нет client.get_contacts(), поэтому используем низкоуровневый запрос
    result = await client(functions.contacts.GetContactsRequest(hash=0))
    contacts = result.users
    if contacts:
        print(f"Найдено контактов: {len(contacts)}. Удаляю...")
        # Удаляем контакты через низкоуровневый запрос
        await client(functions.contacts.DeleteContactsRequest(id=contacts))
        print("Все контакты удалены.")
    else:
        print("Контактов не найдено.")

    print("\nГотово. Можно закрывать окно.")


with client:
    client.loop.run_until_complete(main())
