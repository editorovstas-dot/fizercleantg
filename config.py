import os

# Значения берутся из переменных окружения, чтобы не хранить ключи в коде.
# Пример настроек на хостинге:
# TG_API_ID=123456
# TG_API_HASH=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

api_id = int(os.environ.get("TG_API_ID", "0"))
api_hash = os.environ.get("TG_API_HASH", "")
