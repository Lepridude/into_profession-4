# Практическая работа №4 — Flask MVP + Loginom + GigaChat

**Студент:** Архангельский Данила Андреевич  
**Группа:** ИСТ-05  
**Основной удалённый репозиторий:** https://github.com/Lepridude/into_profession-4  
**Платформа контроля версий:** GitHub

**Приложение на Amvera:** https://into-profession-4-lepridude.mia0.amvera.tech/

[![Python tests](https://github.com/Lepridude/into_profession-4/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Lepridude/into_profession-4/actions/workflows/tests.yml)

## Что делает приложение

1. Принимает `user_id` из HTML-формы.
2. Проверяет пользователя через Loginom.
3. Получает до 10 наиболее часто покупаемых товаров.
4. Формирует контекст и передаёт его в GigaChat.
5. Показывает товары и рекомендацию в HTML, а результат также доступен через JSON API.

## Структура проекта

- `app.py` — Flask-приложение, сессия, HTML- и JSON-маршруты.
- `business-rules.py` — три обязательные функции: `get_user_history`, `build_products_text`, `ask_gigachat`.
- `templates/index.html` — пользовательский интерфейс.
- `demo_rest_api.ipynb` и `notebooks/demo_rest_api.ipynb` — проверка Loginom и GigaChat.
- `loginom/queries.sql` — SQL-запросы для `GetUserHistory` и `CheckUserId`.
- `loginom/LOGINOM_SETUP.md` — настройка и публикация сервисов в Loginom.
- `tests/` и `.github/workflows/tests.yml` — тесты и CI на GitHub Actions.
- `amvera.yml`, `Procfile`, `AMVERA_DEPLOY.md` — конфигурация облачного запуска и инструкция.

## Локальный запуск

Нужен Python 3.11 или новее.

**Windows.** Откройте PowerShell в папке проекта, например `C:\webapp`:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe app.py
```

Для тестов откройте второе окно PowerShell в папке проекта:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

**Linux и macOS.** Откройте терминал в папке проекта:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
[ -e .env ] || cp .env.example .env
python app.py
```

Для тестов в Linux и macOS:

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

После запуска откройте http://127.0.0.1:5000.

Для REST-ноутбука используйте то же окружение с зависимостями из `requirements-dev.txt`.

### Запуск без Loginom через SQLite

Для быстрой демонстрации из корня проекта укажите в `.env` путь к тестовой базе из репозитория и оставьте ключ пустым:

```dotenv
INSTACART_DB_PATH=loginom/native-demo/data/instacart_db1.sqlite
GIGA_KEY=
```

Запустите `python app.py`. Для `user_id=1` приложение покажет Demo Apple и Demo Bread и сформирует совет по истории покупок. Для `user_id=999999999` приложение сообщит, что клиент не найден.

Для работы с полным набором данных скачайте [учебную базу `instacart_db.sqlite`](https://cloud.mail.ru/public/CSk2/HHGMfHsyj) (2,2 ГБ) и укажите её полный путь в `INSTACART_DB_PATH`.

Flask проверяет клиента и получает историю напрямую из SQLite. При заданном `GIGA_KEY` совет генерирует GigaChat. Если ключа нет или сервис недоступен, приложение составляет совет по самым частым покупкам и помечает его как «Совет по истории покупок». Поле `recommendation_source` в JSON содержит `gigachat` или `local_rules`. Пустой `INSTACART_DB_PATH` включает интеграцию с Loginom.

Публичная демонстрация на Amvera использует учебный REST API. Для выполнения требования о двух опубликованных методах нужен отдельный пакет Loginom с `GetUserHistory` и `CheckUserId`.

## Переменные окружения

Заполните локальный `.env`:

```dotenv
LOGINOM_URL=https://edu.loginom.dev/lgi/rest/instacart_ws_teacher/GetUserHistory
LOGINOM_CHECK_URL=
LOGINOM_TIMEOUT=45
GIGA_KEY=ваш_ключ_GigaChat
GIGA_MODEL=GigaChat-2
SECRET_KEY=длинная_случайная_строка
COOKIE_SECURE=0
FLASK_DEBUG=0
```

Файл `.env` исключён через `.gitignore`. Не добавляйте в GitHub ключи GigaChat, пароли, токены или реальные секреты.

## Публичный API

Публичный учебный метод `GetUserHistory` использует URL:

`https://edu.loginom.dev/lgi/rest/instacart_ws_teacher/GetUserHistory`

Он принимает POST с JSON `{"Variables":{"user_id":1}}` и возвращает строки в `DataSet.Rows`. Проверка для существующего ID возвращала товары, для несуществующего — пустой список. Пример прямого вызова:

```bash
curl -sS 'https://edu.loginom.dev/lgi/rest/instacart_ws_teacher/GetUserHistory' \
  -H 'Content-Type: application/json' \
  --data '{"Variables":{"user_id":1}}'
```

JSON-ответ Flask с историей и советом доступен по `POST /api/history`. Сначала передайте учебный `user_id` в `POST /login`, затем используйте cookie сессии:

```bash
base='https://into-profession-4-lepridude.mia0.amvera.tech'
curl -fsS -c cookies.txt --data 'user_id=1' "$base/login" -o /dev/null
curl -fsS -b cookies.txt -X POST "$base/api/history"
```

## Проверка пользователя в Loginom

В публичном учебном пакете отдельный метод `CheckUserId` не опубликован. Поэтому приложение и ноутбук поддерживают два режима:

- если задан `LOGINOM_CHECK_URL`, сначала вызывается отдельный `CheckUserId`;
- если URL пуст, используется резервная проверка по наличию истории в `GetUserHistory`.

Резервный вариант подтверждает наличие заказов пользователя, но формально не заменяет отдельный метод `CheckUserId`. Для полного соответствия заданию опубликуйте `CheckUserId` в своём пакете Loginom и укажите выданный сервером URL в `.env`. Инструкция и SQL находятся в `loginom/`.

Обе подмодели Loginom проверены на демостенде с тестовой базой SQLite. Для публикации на учебном сервере подключается полная база Instacart из папки `datasets`. Результаты проверки и порядок публикации описаны в [инструкции Loginom](loginom/LOGINOM_SETUP.md).

## GitHub и автоматические тесты

GitHub — основной удалённый репозиторий этого проекта. Изменения сохраняются в `main`; workflow запускается при push и pull request. Последний проверенный запуск GitHub Actions завершился успешно. Тесты используют подменённые ответы API и сами по себе не доказывают доступность реального Loginom или GigaChat.

## Статус и оставшиеся внешние шаги

- [x] Flask MVP, HTML-интерфейс, сессии и JSON-маршрут.
- [x] Три требуемые функции бизнес-логики.
- [x] Публичный `GetUserHistory` проверен; резервная проверка user_id реализована.
- [x] SQL, инструкция Loginom, ноутбук, тесты и GitHub Actions подготовлены.
- [x] Обе подмодели выполнены в Loginom на тестовой базе SQLite.
- [x] Публичный запуск Amvera и маршрут `/health` проверены.
- [x] На Amvera проверены отказ для неизвестного ID, таблица покупок и ответ GigaChat для `user_id=1`.
- [ ] Опубликовать личные `GetUserHistory` и `CheckUserId` в Loginom и указать их URL в Amvera.

Деплой в Amvera описан в [AMVERA_DEPLOY.md](AMVERA_DEPLOY.md). Приложение должно быть доступно для проверки 17 декабря 2026 года; до этого его можно останавливать для экономии баланса.
