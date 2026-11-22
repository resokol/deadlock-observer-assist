# Выпуск Deadlock HUD Manager для Windows

Установщик ставит программу для текущего пользователя. В комплект входят Python, Qt WebEngine, Node.js, парсер SourceTV, VPK Panorama, иконки и пресеты. При обновлении пользовательские настройки и HUD сохраняются.

## Сервер активации

Код `dhma1_…` можно активировать в течение семи дней. Срок лицензии начинается с первой активации. Сервер привязывает её к ключу установки, который Windows защищает через DPAPI. Менеджер продлевает доступ через сервер каждые два часа. После успешной проверки он может работать до 24 часов без связи, в пределах срока лицензии. Отзыв применяется при следующей связи с сервером.

На хосте нужен Python 3.11+ и `cryptography>=44,<48`. Создайте ключ активации на хосте и ключ обновлений на машине сборки. Команды печатают открытые ключи для установки. Закрытые ключи храните отдельно от репозиториев и установщика.

```powershell
python -m observer_assist.release_admin keygen "$env:LOCALAPPDATA\DHM-Keys\activation.key"
python -m observer_assist.release_admin keygen "$env:LOCALAPPDATA\DHM-Keys\update.key"
```

Сервер принимает HTTP только на `127.0.0.1:53891`. Для удалённых клиентов поставьте перед ним HTTPS-прокси с действительным сертификатом.

```powershell
python -m observer_assist.activation_server --db "$env:LOCALAPPDATA\DHM-Keys\licenses.sqlite3" --key "$env:LOCALAPPDATA\DHM-Keys\activation.key" serve
```

Публичный адрес активации текущего выпуска — `https://94.29.40.190:10443`. Сервер работает на DESKTOP-HARS5EJ (`192.168.1.12`). На роутере TCP `10443` направлен на сервер лицензий, TCP `80` — на `18080` для проверки Let’s Encrypt.

## Telegram

Запускайте бота на одной машине с сервером активации, чтобы они использовали одну SQLite-базу. Введите новый ключ Telegram-бота в скрытом приглашении или настройте защищённую переменную `DHM_TELEGRAM_BOT_TOKEN`. Передайте числовые ID администраторов через `--admins`. Без этого параметра бот отвечает на `/whoami`, чтобы администратор мог узнать свой ID для следующего запуска.

```powershell
python -m observer_assist.activation_server --db "$env:LOCALAPPDATA\DHM-Keys\licenses.sqlite3" --key "$env:LOCALAPPDATA\DHM-Keys\activation.key" bot --admins 123456789
```

В личном чате администратор отправляет `/token 30 Иван Петров` для выдачи кода на 30 дней. Ответ содержит получателя, срок с первой активации, крайний срок активации кода по Москве и ID лицензии. Имя получателя можно опустить. Диапазон срока от 1 до 3650 дней.

Команда `/revoke <ID лицензии или код>` отзывает лицензию. Клиент получает статус отзыва при следующем обращении к серверу. Подписанное подтверждение, сохранённое на офлайн-ПК, действует до срока своего окончания, максимум сутки с последнего подтверждения.

Для переноса на другой ПК откройте **«Программа» → «Отвязать лицензию от этого ПК»**. Сервер снимает привязку, а менеджер завершает работу. Введите исходный код на новом ПК в пределах исходного срока лицензии. Отвязка и активация требуют связи с сервером.

## Сборка и канал обновлений

Исходники хранятся в закрытом репозитории. Публичный репозиторий содержит файлы релизов, подписанный `channel.txt` и пользовательские инструкции. Открытые ключи активации и обновлений встраиваются в клиент во время сборки.

На Windows x64 установите Python 3.11+, Inno Setup 6 и распакованный дистрибутив Node.js 22+. Установите зависимости проекта командой `python -m pip install ".[dev]"`, а парсер командой `npm ci --prefix observer_assist/source_tv`. Подготовьте каталог ассетов с папками `Panorama`, `GameIcons` и `HUDs`. Имена обязательных файлов проверяет скрипт сборки.

```powershell
python hud-presets/pack.py battle-report C:\Build\assets\HUDs\battle-report.zip
.\build-windows.cmd -Python C:\Build\venv\Scripts\python.exe -Compiler "C:\Build\Inno Setup 6\ISCC.exe" -Node C:\Build\node\node.exe -Assets C:\Build\assets -LicensePublicKey ACTIVATION_PUBLIC_KEY -UpdatePublicKey UPDATE_PUBLIC_KEY -Activation https://activate.example.com -Channel https://github.com/resokol/deadlock-hud-manager-releases/releases/latest/download/channel.txt -OutDir C:\Build\release
```

Версия берётся из `pyproject.toml`. Установщик, приложение и ярлыки используют значок `observer_assist/assets/dhm.ico`. Пакеты Panorama устанавливаются рядом с приложением в каталог своей версии. При запуске менеджер также узнаёт пакеты, оставшиеся от прежних версий. Подпишите канал после окончательной сборки установщика, включая Authenticode, если он используется.

```powershell
python -m observer_assist.release_admin manifest "$env:LOCALAPPDATA\DHM-Keys\update.key" 0.4.0 C:\Build\release\Deadlock-HUD-Manager-Setup-0.4.0.exe https://github.com/resokol/deadlock-hud-manager-releases/releases/download/v0.4.0/Deadlock-HUD-Manager-Setup-0.4.0.exe C:\Build\release\channel.txt
```

Загрузите установщик и `channel.txt` в один релиз GitHub. Пользователь подтверждает установку после проверки подписи и SHA‑256. Установку обновления выполняйте между матчами.
