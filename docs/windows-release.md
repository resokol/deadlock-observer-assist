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

В личном чате администратор отправляет `/token 15 dhm` для выдачи доступа к HUD на 15 дней. Ответ содержит получателя, срок с первой активации, крайний срок активации кода по Москве и ID лицензии. Чтобы указать получателя, добавьте `-- Иван Петров`. Диапазон срока от 1 до 3650 дней.

Команда `/revoke <ID лицензии или код>` отзывает лицензию. Клиент получает статус отзыва при следующем обращении к серверу. Подписанное подтверждение, сохранённое на офлайн-ПК, действует до срока своего окончания, максимум сутки с последнего подтверждения.

Для переноса на другой ПК откройте **«Программа» → «Отвязать лицензию от этого ПК»**. Сервер снимает привязку, а менеджер завершает работу. Введите исходный код на новом ПК в пределах исходного срока лицензии. Отвязка и активация требуют связи с сервером.

## Подписки на DHM, DPM и DSM

Перечисляйте приложения через пробел, например `/token 18 dhm dsm` или `/token 18 dhm dpm dsm`. Ранее выданные ключи и команды без указания приложения относятся к DHM. Синтаксис `--apps=dhm+dsm` по-прежнему работает и используется в локальной команде `activation_server issue`.

Срок подписки начинается с первой активации среди всех приложений в ключе. Каждый купленный менеджер можно активировать на одном ПК и перенести отдельно через меню **«Программа»**. Отзыв ID подписки в Telegram отключает доступ ко всем приложениям этого ключа.

Выпустите личный бессрочный мастер-токен локально на сервере активации после обновления сервиса. Программа сохраняет его в новый файл и печатает только ID для отзыва.

```powershell
python -m observer_assist.activation_server --db "$env:LOCALAPPDATA\DHM-Keys\licenses.sqlite3" --key "$env:LOCALAPPDATA\DHM-Keys\activation.key" issue-master --recipient "Владелец" --output "$env:LOCALAPPDATA\DHM-Keys\master-token.txt"
```

Мастер-токен активирует все три приложения на нескольких ПК. При необходимости ограничьте его одним ПК на приложение флагом `--single-device-per-app`. Бессрочная лицензия проверяется через сервис, а подписанный офлайн-доступ по-прежнему действует до 24 часов. Одновременно можно иметь один действующий мастер-токен.

Владелец может получить уже выпущенный мастер-токен командой `/token master` в личном чате. Для этого при запуске бота задаются Telegram ID владельца и источник действующего токена. Остальные администраторы продолжают выдавать подписки.

## Сборка и канал обновлений

Перед публикацией VPK или установщика выполните [правило совместимости трёх менеджеров](../AGENTS.md#compatibility-across-hud-manager-pov-manager-and-stat-manager-owner-decision-2026-12-10). Для изменений данных матча приложите к проверке выпуска результат одновременного приёма одного матча в POV Manager и Stat Manager, включая запуск через Deadlock Mod Manager в режиме «Только JSON» и смену матча.

Исходники хранятся в закрытом репозитории. Публичный репозиторий содержит файлы релизов, подписанный `channel.txt` и пользовательские инструкции. Открытые ключи активации и обновлений встраиваются в клиент во время сборки.

Каждый готовый установщик DHM, DPM и DSM публикуйте отдельным релизом. После загрузки сверяйте SHA‑256 установщика и публикуйте манифест в канале соответствующего приложения. [Репозиторий релизов](https://github.com/resokol/deadlock-hud-manager-releases/releases)

С HUD 0.4.11 используется отдельный канал `https://github.com/resokol/deadlock-hud-manager-releases/releases/download/dhm-channel/channel.txt`. Закрытый ключ подписи хранится на машине сборки в `%LOCALAPPDATA%\DeadlockReleaseKeys\dhm-update.key`, отдельно от временных каталогов; `dhm-update.pub` содержит открытый ключ. Старый ключ HUD не найден, поэтому для перехода с 0.4.10 и более ранних версий нужна однократная ручная установка 0.4.11 поверх существующей программы. Проверку подписи не отключать. Следующие обновления используют новый ключ и канал HUD независимо от релизов POV и STAT.

Пока проверка токена временно отключена, передавайте `-WithoutActivation` обоим скриптам сборки. Обычные имена установщиков, каталоги настроек и каналы сохраняются. Чтобы снова требовать активацию, соберите новые версии без этого параметра.

Менеджеры могут обновляться по одному. Сохраняйте поддерживаемые адреса API и значения существующих полей. Для несовместимых изменений вводите новую версию API и проверяйте работу с предыдущим релизом. POV Manager поддерживает прежний `/api/v1/stats`, если HUD передаёт в нём позиции портретов Panorama.

На Windows x64 установите Python 3.11+, Inno Setup 6 и распакованный дистрибутив Node.js 22+. Установите зависимости проекта командой `python -m pip install ".[dev]"`, а парсер командой `npm ci --prefix observer_assist/source_tv`. Подготовьте каталог ассетов с папками `Panorama`, `GameIcons` и `HUDs`. Имена обязательных файлов проверяет скрипт сборки.

```powershell
python hud-presets/pack.py battle-report C:\Build\assets\HUDs\battle-report.zip
.\build-windows.cmd -Python C:\Build\venv\Scripts\python.exe -Compiler "C:\Build\Inno Setup 6\ISCC.exe" -Node C:\Build\node\node.exe -Assets C:\Build\assets -LicensePublicKey ACTIVATION_PUBLIC_KEY -UpdatePublicKey UPDATE_PUBLIC_KEY -Activation https://activate.example.com -Channel https://github.com/resokol/deadlock-hud-manager-releases/releases/latest/download/channel.txt -OutDir C:\Build\release
```

Версия берётся из `pyproject.toml`. Установщик, приложение и ярлыки используют значок `observer_assist/assets/dhm.ico`. Пакеты Panorama устанавливаются рядом с приложением в каталог своей версии. При запуске менеджер также узнаёт пакеты, оставшиеся от прежних версий. Подпишите канал после окончательной сборки установщика, включая Authenticode, если он используется.

```powershell
python -m observer_assist.release_admin manifest "$env:LOCALAPPDATA\DHM-Keys\update.key" 0.4.0 C:\Build\release\Deadlock-HUD-Manager-Setup-0.4.0.exe https://github.com/resokol/deadlock-hud-manager-releases/releases/download/v0.4.0/Deadlock-HUD-Manager-Setup-0.4.0.exe C:\Build\release\channel.txt
```

Загрузите установщик HUD Manager и `channel.txt` в один релиз GitHub. Назначьте релиз последним после проверки подписанного манифеста. Пользователь подтверждает установку после проверки подписи и SHA‑256. Установку обновления выполняйте между матчами.

## Отдельные установщики POV Manager и Stat Manager

Для POV Manager используется исходный офлайн-архив **2.8.5** из ветки `pov-manager-offline-download-2.8.5`. Получите фактический ZIP через Git LFS. Скрипт проверяет его SHA‑256 перед сборкой. Для Stat Manager используется код в `stat_manager/` и его прежний CSV-шаблон.

На Windows x64 в том же окружении Python с Tkinter установите `python -m pip install ".[dev,sheets]"`. Соберите оба установщика.

```powershell
& .\release\windows\build-companions.ps1 -Python C:\Build\venv\Scripts\python.exe -Compiler "C:\Build\Inno Setup 6\ISCC.exe" -Node C:\Build\node\node.exe -PovArchive C:\Build\Deadlock-POV-Manager-2.8.5-Offline-Windows-x64.zip -PovUpdatePublicKey POV_UPDATE_PUBLIC_KEY -StatUpdatePublicKey STAT_UPDATE_PUBLIC_KEY -LicensePublicKey ACTIVATION_PUBLIC_KEY -Activation https://activate.example.com -PovChannel https://updates.example.com/dpm/channel.txt -StatChannel https://updates.example.com/dsm/channel.txt -OutDir C:\Build\release
```

DHM, DPM и DSM устанавливаются в разные каталоги, имеют отдельные ярлыки и версии. DPM сохраняет настройки существующего POV Manager. DSM сохраняет настройки в ранее использовавшемся каталоге `.deadlock-stat-manager`. Меню **«Программа»** проверяет канал текущего приложения.

Для DPM и DSM добавьте соответственно `--product dpm` и `--product dsm` к команде `release_admin manifest`. Опубликуйте каждый подписанный манифест по указанному для него HTTPS-адресу. Прежний формат манифеста HUD Manager по-прежнему поддерживается.
