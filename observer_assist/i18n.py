"""UI-only Russian/English translations. Protocol keys and user values stay intact."""

from functools import lru_cache
import re
from string import Formatter


_ROWS = '''Эфирный HUD	Live HUD
Тестовые данные	Test data
В кадре: {name}	On camera: {name}
Монитор HUD	HUD monitor
Исходный порядок	Original order
Выберите две позиции, чтобы поменять игроков местами.	Select two positions to swap players.
Deadlock Observer Assist — авторежиссёр (Panorama)	Deadlock Observer Assist — Auto director (Panorama)
Включить авторежиссёр	Enable auto director
Автокамера: жду подтверждённого наблюдаемого игрока и его слот.	Auto camera: waiting for confirmed observed player and camera slot.
Распознавание миникарты по изображению (старый эксперимент)	Image-based minimap recognition (legacy experiment)
Не требуется для авторежиссёра. Только дополнительная диагностика изображения.	Not required for auto director. Optional image diagnostic only.
Данные Panorama: ожидание	Panorama data: waiting
Данные Panorama: активный наблюдатель	Panorama data: active spectator
Данные Panorama: ожидание свежего кадра. Если игра запущена без нового сборщика, перезапустите её через менеджер.	Panorama data: waiting for a fresh frame. If the game was launched without the new sampler, restart it through the manager.
Работает непосредственно по данным Panorama, без скриншотов и калибровки миникарты. Main выбирает главный сюжет, Slave — свободный. Ручное переключение приостанавливает авто на 15 с. При потере Main резервный Slave берёт управление, остальные удерживают кадр.	Uses native Panorama data, without screenshots or minimap calibration. Main takes the primary story; Slave takes a free story. Manual cuts suspend auto for 15 s. If Main is lost, the standby takes over; others hold their views.
Observer Assist — авторежиссёр	Observer Assist — Auto director
Автоматически выбирать игрока	Automatically select player
Минимальная длительность кадра (с)	Minimum shot duration (s)
Panorama — основной источник. Main выбирает главный сюжет, Slave — свободный. Ручное переключение приостанавливает авто на 15 с. При потере Main резервный Slave берёт управление, остальные удерживают кадр.	Panorama first. Main takes the primary story, Slave takes a free story. Manual cuts suspend auto for 15 s. If Main is lost, the standby Slave takes over; others hold their shots.
Автокамера: жду свежие данные наблюдателя.	Auto camera: waiting for fresh spectator data.
Автокамера: сохраняю текущий ракурс.	Auto camera: holding current view.
Автокамера: удерживаю кадр.	Auto camera: holding shot.
Автокамера: ручное управление (15 с).	Auto camera: manual override (15 s).
Автокамера: игра не подтвердила переключение. Выключите и включите режим.	Auto camera: game did not confirm cut. Toggle the mode off and on.
Автокамера: жду подтверждение камеры.	Auto camera: waiting for cut confirmation.
Автокамера: найдено интересное событие.	Auto camera: interesting event detected.
Автокамера: жду координацию Main.	Auto camera: waiting for Main coordination.
Автокамера: событие уже снимает другой наблюдатель.	Auto camera: event already covered by another observer.
Автокамера: окно игры неактивно или занято управление.	Auto camera: game not focused or operator input active.
Автокамера выключена.	Auto camera off.
Резервный Main: автоуправление при потере связи.	Backup Main: automatic control during connection loss.
Резервный Slave: Main подключён.	Standby Slave: Main connected.
Файт	Fight
Командный файт	Team fight
Мидбосс	Mid Boss
Финальная фаза трона	Final Patron phase
Тихий ракурс	Quiet view
Настройки	Settings
Матч	Match
Игрок	Player
Игроки	Players
Герой	Hero
Герои	Heroes
Души	Souls
Ник	Nickname
Команда	Team
Урон	Damage
Объекты	Objectives
Лечение	Healing
Статистика	Statistics
Статистика матча	Match statistics
HUD и JSON	HUD and JSON
Только JSON	JSON only
Режим работы HUD Manager	HUD Manager mode
Светлая тема	Light theme
Тёмная тема	Dark theme
Выбор темы	Theme
Тема	Theme
Программа	Application
Запустить Deadlock	Launch Deadlock
Запуск игры	Game launch
Текущий матч	Current match
Серия матчей	Match series
Формат	Format
Победы слева	Left wins
Победы справа	Right wins
Модули	Modules
Источник данных	Data source
Данные Panorama	Panorama data
Данные SourceTV	SourceTV data
Оставлять только миникарту при запуске	Keep only the minimap on launch
Фильтр Panorama применяется после появления миникарты в режиме наблюдателя.	The Panorama filter applies when the minimap appears in spectator mode.
Клавиши игроков на миникарте	Player hotkeys on the minimap
Выкл.	Off
Поверх портретов	Over portraits
Вместо портретов	Replace portraits
Показывать локальные метки наблюдателю	Show local markers to the observer
Показывать метки в трансляции	Show markers in the broadcast
Показывать фон миникарты	Show minimap background
Контурная рамка миникарты	Contour minimap frame
Заменять штатную рамку миникарты контурным фоном	Replace the stock minimap frame with the contour background
Применяется при следующем запуске Deadlock через менеджер.	Applies the next time Deadlock is launched through the manager.
Миникарта	Minimap
Верхняя панель	Top bar
Здоровье	Health
Способности	Abilities
Предметы	Items
Лента событий	Event feed
Управление наблюдателя	Spectator controls
Объявления	Announcements
Чат	Chat
Показать	Show
Скрыть	Hide
По умолчанию	Default
Проверить обновления	Check for updates
Адрес канала обновлений…	Update channel URL…
Обновления	Updates
Канал обновлений	Update channel
HTTPS-адрес канала	HTTPS channel URL
Установлена актуальная версия.	The application is up to date.
Для обновления нужна установленная сборка с ключом выпуска.	Updates require an installed build with a release key.
Закройте Deadlock и запустите скачанный установщик:	Close Deadlock and run the downloaded installer:
Лицензия…	License…
Лицензия	License
Лицензия Deadlock HUD Manager	Deadlock HUD Manager license
Отвязать лицензию от этого ПК…	Unlink license from this PC…
Перенос лицензии	Transfer license
Лицензия отвязана	License unlinked
Активируйте исходный код из Telegram на другом ПК.	Activate the original Telegram code on the other PC.
Отвязать приложение от этого ПК? Для переноса понадобится исходный код.	Unlink this application from this PC? You will need the original activation code to transfer it.
HUD Manager закроется после отвязки. Для активации на другом ПК понадобится исходный код из Telegram. Дата окончания лицензии сохранится. Отвязать лицензию?	HUD Manager will close after unlinking. You will need the original Telegram code on the other PC. The license expiry will remain unchanged. Unlink the license?
Активация Deadlock POV Manager	Activate Deadlock POV Manager
Активация Deadlock Stat Manager	Activate Deadlock Stat Manager
Код активации	Activation code
Код dhma1_…	Code dhma1_…
Вставить код	Paste code
Код вставлен.	Code pasted.
Активировать	Activate
Продлить доступ через сервер	Renew access through the server
Продлить доступ	Renew access
Закрыть	Close
Связываемся с сервером активации…	Contacting the activation server…
Вставьте код от администратора @dhmtoken_bot. При активации код закрепится за этой установкой.	Paste the code from @dhmtoken_bot. Activation binds the code to this installation.
Лицензионный токен	License token
Вставьте токен dhm1…	Paste a dhm1… token
Для этой сборки нужен офлайн-токен, который начинается с dhm1.	This build requires an offline token starting with dhm1.
Код из Telegram требует сборку с серверной активацией. Здесь нужен офлайн-токен dhm1.	The Telegram code requires a server-activated build. This build needs an offline dhm1 token.
Лицензии и обновления используют разные ключи.	Licensing and updates use different keys.
Некорректная конфигурация выпуска.	Invalid release configuration.
Некорректный ключ выпуска.	Invalid release key.
Активный HUD	Active HUD
&Активный HUD	&Active HUD
Кастомные HUD	Custom HUDs
Живая телеметрия	Live telemetry
Открыть живую телеметрию	Open live telemetry
Интерактивное окно с актуальными данными. Оверлей игры остаётся прозрачным для мыши.	Interactive window with current data. The game overlay remains click-through.
Новая стандартная копия HUD	New standard HUD copy
Добавляет актуальную Боевую сводку со всеми вариантами, не изменяя существующий HUD.	Adds the latest Battle Report with all variants without changing your existing HUD.
Стандартная копия добавлена. Исходный HUD не изменён.	Standard copy added. Your original HUD is unchanged.
Боевая сводка (стандартная копия)	Battle Report (standard copy)
Актуальный стандартный HUD недоступен.	The current standard HUD is unavailable.
Штатный HUD Deadlock	Native Deadlock HUD
Вариант	Variant
Вариант HUD	HUD variant
Основной	Primary
Автоматически	Automatic
Оверлей на рабочем столе	Desktop overlay
Экран оверлея	Overlay display
&Экран оверлея	Overlay &display
Выбранный экран отключён	The selected display is disconnected
Непрозрачность HUD	HUD opacity
&Непрозрачность HUD	HUD &opacity
Показывает HUD поверх игры. В OBS выберите «Захват экрана» для этого монитора.	Shows the HUD over the game. In OBS, use Display Capture for this monitor.
Импорт ZIP…	Import ZIP…
Импорт HUD	Import HUD
Пакеты HUD (*.zip)	HUD packages (*.zip)
Экспорт шаблона…	Export template…
Экспорт шаблона HUD	Export HUD template
Редактировать HUD	Edit HUD
Открыть визуальный редактор	Open visual editor
Открыть исходники HTML, CSS и JavaScript	Open HTML, CSS and JavaScript source
Создать HUD	Create HUD
Цвет HUD	HUD color
Стоимость сборки	Build cost
Ссылка варианта	Variant URL
Удалить…	Delete…
Удалить HUD	Delete HUD
Настройки…	Settings…
Настройки HUD сохранены.	HUD settings saved.
Встроенный HUD можно экспортировать как шаблон и импортировать копию.	Export the built-in HUD as a template, then import a copy.
Эфирные ники…	Broadcast nicknames…
Эфирные ники игроков	Player broadcast nicknames
Ники игроков	Player nicknames
Ник в игре	In-game nickname
Ник в эфире	Broadcast nickname
Добавить игрока	Add player
Укажите ник для графики. Оставьте поле пустым, чтобы показывать игровой ник.	Enter a nickname for the graphic. Leave it empty to use the in-game nickname.
Эфирные ники сохранены.	Broadcast nicknames saved.
Сохранить	Save
Отмена	Cancel
ID матча или URL SourceTV	Match ID or SourceTV URL
Введите ID текущего матча или адрес трансляции.	Enter the current match ID or broadcast URL.
Введите числовой ID матча или HTTP(S) URL трансляции.	Enter a numeric match ID or an HTTP(S) broadcast URL.
Подключить	Connect
Переключить	Switch
Отключить	Disconnect
Переключаю источник SourceTV…	Switching SourceTV source…
Для модуля SourceTV нужен Node.js 22 или новее.	SourceTV requires Node.js 22 or newer.
Установите парсер по инструкции в README и повторите подключение.	Install the parser using the README instructions, then reconnect.
Подключаюсь к SourceTV…	Connecting to SourceTV…
Трансляция найдена, ждём данные игроков.	Broadcast found; waiting for player data.
Данные игроков не обновляются.	Player data is not updating.
SourceTV отключён.	SourceTV disconnected.
Поток SourceTV завершён.	SourceTV stream ended.
Чтение SourceTV прервано. Проверьте поток и повторите подключение.	SourceTV reading interrupted. Check the stream and reconnect.
Не удалось запустить Node.js.	Could not start Node.js.
Задержка по данным SourceTV	SourceTV reported delay
Отставание от последнего тика SourceTV	Delay since the latest SourceTV tick
Предпросмотр таблицы	Preview table
Предпросмотр героев	Preview heroes
Предпросмотр Fight Recap	Preview Fight Recap
Предпросмотр	Preview
Копировать URL таблицы	Copy table URL
Копировать URL героев	Copy heroes URL
Копировать URL Fight Recap	Copy Fight Recap URL
Копировать URL OBS	Copy OBS URL
Открыть HUD оверлей	Open HUD overlay
Закрыть HUD оверлей	Close HUD overlay
Размер захвата	Capture size
В OBS добавьте «Захват окна» → Deadlock HUD — OBS Capture. Выберите современный метод захвата Windows (WGC). Прозрачность встроена; фильтры не нужны. Не сворачивайте окно.	In OBS, add Window Capture → Deadlock HUD — OBS Capture. Select the modern Windows capture method (WGC). Transparency is built in; no filters needed. Keep the window open.
URL по сети	LAN URL
История игроков через Deadlock API	Player history via Deadlock API
Отправляет Steam Account ID и ID героев для запроса истории на выбранном герое.	Sends Steam Account IDs and hero IDs to request history for the selected heroes.
Доступ по локальной сети	Local network access
Сетевой адрес статистики	Statistics network address
Panorama: нет активного матча. Статистика передаётся из SourceTV.	Panorama: no active match. Statistics are being published from SourceTV.
Копировать URL для Stat Manager	Copy Stat Manager URL
Копировать URL JSON матча	Copy match JSON URL
Копировать URL JSON героев	Copy heroes JSON URL
Копировать URL для POV Manager	Copy POV Manager URL
JSON для vMix / CharacterWorks	JSON for vMix / CharacterWorks
Линии	Lanes
Способности и предметы	Abilities and items
Копировать XQuery для CharacterWorks	Copy CharacterWorks XQuery
Локальный IPv4-адрес не найден.	No local IPv4 address found.
Сетевой доступ недоступен. Проверьте выбранный интерфейс.	Network access is unavailable. Check the selected interface.
URL таблицы скопирован. Добавьте его в OBS как источник «Браузер».	Table URL copied. Add it to OBS as a Browser source.
Сетевой URL скопирован. На втором ПК добавьте его в OBS как источник «Браузер».	LAN URL copied. Add it to OBS on the other PC as a Browser source.
URL JSON скопирован. В нём уже есть ключ доступа.	JSON URL copied. It already includes the access key.
URL для Stat Manager скопирован.	Stat Manager URL copied.
URL для POV Manager скопирован.	POV Manager URL copied.
Сетевой URL для vMix и CharacterWorks скопирован.	LAN URL for vMix and CharacterWorks copied.
Локальный URL для vMix и CharacterWorks скопирован.	Local URL for vMix and CharacterWorks copied.
XQuery скопирован. Вставьте его в источник XML/JSON в CharacterWorks.	XQuery copied. Paste it into the CharacterWorks XML/JSON source.
Ссылка скопирована. Добавьте её в OBS как источник «Браузер».	URL copied. Add it to OBS as a Browser source.
Чтение данных установленного Deadlock доступно в Windows.	Reading data from an installed Deadlock is available on Windows.
Журнал Deadlock ещё не создан. Для запуска через Mod Manager включите -condebug.	No Deadlock console log yet. Enable -condebug when launching from Mod Manager.
Жду данные Panorama. Откройте матч наблюдателем. При внешнем запуске проверьте мод данных в активном профиле и -condebug.	Waiting for Panorama. Spectate a match. For an external launch, check the data mod in the active profile and -condebug.
Очки за победу в серии	Points for a series win
Очки за поражение в серии	Points for a series loss
Турниры, команды и составы редактируются в HUD Manager.	Tournaments, teams and rosters are managed in HUD Manager.
Восстановление записанных матчей из архива HUD Manager. Турниры и составы поступают из подключённого HUD Manager.	Restore recorded matches from a HUD Manager archive. The connected HUD Manager provides tournaments and rosters.
Жду данные Panorama. Откройте матч в режиме наблюдателя и выберите игрока.	Waiting for Panorama. Open a match in spectator mode and select a player.
Проверяю пакет Panorama для внешнего запуска…	Checking the Panorama package for external launch…
Panorama подготовлена для запуска через Steam или Mod Manager.	Panorama is ready for launch from Steam or Mod Manager.
Игра запущена. Пакет Panorama будет проверен после её закрытия.	The game is running. The Panorama package will be checked after it closes.
Внешний запуск · пакет Panorama не подготовлен: {error}	External launch · Panorama package not prepared: {error}
Panorama · игроков: {count}	Panorama · players: {count}
Ошибка Panorama: {error}	Panorama error: {error}
Panorama POV: ожидаю режим наблюдателя.	Panorama POV: waiting for spectator mode.
Panorama POV: матч завершён.	Panorama POV: match ended.
Panorama POV: ожидаю Match ID.	Panorama POV: waiting for Match ID.
Panorama POV: ожидаю верхнюю панель игроков.	Panorama POV: waiting for the player top bar.
Panorama POV: получено игроков {count}/12.	Panorama POV: received {count}/12 players.
Panorama POV: подтверждаю 12 позиций.	Panorama POV: confirming 12 positions.
Panorama POV: ошибка чтения игровых панелей.	Panorama POV: game panel read error.
Panorama POV: позиции обнаружены, ожидаю данные.	Panorama POV: positions found, awaiting data.
Запуск передан Steam. Фильтр Panorama ждёт миникарту в режиме наблюдателя.	Launch requested through Steam. The Panorama filter is waiting for the spectator minimap.
Команда обычного запуска отправлена в Steam.	Normal launch requested through Steam.
Язык	Language
Источник	Source
Входящие данные	Incoming data
LAN-выдача	LAN output
Выгрузка	Export
Экспорт	Export
Экспорты	Exports
История	History
База игроков	Player database
Подключение	Connection
Профиль	Profile
Профили	Profiles
Новый профиль	New profile
Добавить профиль	Add profile
Удалить профиль	Delete profile
Название профиля	Profile name
Переименовать	Rename
Выбрать…	Browse…
Колонки…	Columns…
Выбранные поля	Selected fields
Доступные показатели	Available metrics
Колонки таблицы	Table columns
Добавить →	Add →
← Убрать	← Remove
Выше	Move up
Ниже	Move down
Применить	Apply
Псевдоним	Alias
Название колонки	Column name
Поиск	Search
Сбросить	Reset
Все источники	All sources
Все игроки	All players
Все категории	All categories
Категория	Category
Показатель	Metric
Значение	Value
Путь JSON	JSON path
Данные ещё не получены	No data received yet
Без записи	No file output
Файл для записи	Output file
CSV-шаблон (необязательно)	CSV template (optional)
В одну строку	Single row
Одна строка на игрока	One row per player
Все игроки в одной строке	All players in one row
Раскладка	Layout
Копировать CSV	Copy CSV
Копировать JSON	Copy JSON
Копировать URL	Copy URL
Скопировано.	Copied.
Не удалось скопировать в буфер обмена Windows. Выделите ссылку и повторите.	Could not copy to the Windows clipboard. Select the URL and retry.
Ссылка доступна для выделения и копирования вручную.	The URL can be selected and copied manually.
Остановить	Stop
Остановка…	Stopping…
Сбор остановлен.	Collection stopped.
Ожидание данных	Waiting for data
Матч не получен	No match received
Открыть доступ	Enable access
Закрыть доступ	Disable access
Обновить список	Refresh list
Сетевой интерфейс	Network interface
Сетевой доступ отключён.	Network access disabled.
Сохранить JSON…	Save JSON…
Копировать общий JSON	Copy all JSON
Копировать URL показателя	Copy metric URL
Общий JSON	All data JSON
Таблица для vMix	vMix table
Все входящие данные — JSON	All incoming data — JSON
Выбранные поля — таблица для vMix	Selected fields — vMix table
Настраиваемый JSON	Custom JSON
Настраиваемый CSV	Custom CSV
Сезон	Season
Все сезоны	All seasons
Период	Period
С	From
По	To
За неделю	Last week
За весь сезон	Entire season
За всё время	All time
Обновить	Refresh
Включать незавершённые матчи	Include incomplete matches
Матчи	Matches
Победы	Wins
Винрейт	Win rate
Средний KDA	Average KDA
Средний урон	Average damage
Максимальный урон	Maximum damage
Среднее лечение	Average healing
Максимальное лечение	Maximum healing
Вероятность победы	Win probability
Оценка по душам (не калибрована)	Souls-based estimate (uncalibrated)
Недостаточно данных	Insufficient data
Нет данных	No data
Души в минуту	Souls per minute
Души / мин	Souls / min
Урон героям	Hero damage
Урон объектам	Objective damage
Отхил	Healing
Самолечение	Self healing
Убийства	Kills
Смерти	Deaths
Ассисты	Assists
ID героя	Hero ID
Время матча	Match time
Макс. здоровье	Max health
Стычки	Fights
Позиции HUD	HUD positions
Таблица	Table
Позиция	Position
Камера	Camera
Источники камер	Camera sources
Состав матча	Match roster
Источник состава	Roster source
Тип источника	Source type
Устройство захвата	Capture device
Камеры до матча	Pre-match cameras
Обновить камеры	Refresh cameras
Виртуальный вход	Virtual input
Оригинал	Original
Без вебки	No camera
Повторяется ник	Duplicate nickname
Проверяем подключение	Checking connection
Проверьте ники VDO	Check VDO nicknames
Нет ссылки просмотра	No viewing URL
Применить камеры	Apply cameras
Камеры VDO.Ninja	VDO.Ninja cameras
Копировать ссылку	Copy URL
Порт	Port
Хост	Host
Имя	Name
Ссылка	URL
Результат	Result
Задержка	Delay
Турнир	Tournament
Импорт	Import
Удалить	Delete
Добавить	Add
Камеры	Cameras
Заглушка	Placeholder
Проверить	Check
Ники	Nicknames'''

_HUD_ROWS = '''Локальные метки можно включать и выключать во время матча. Чтобы изменить видимость меток в трансляции, перезапустите Deadlock через менеджер. Чтобы отключить метки, которые рисует игра, выберите «Выкл.» перед перезапуском. В начале матча выберите каждого игрока один раз.	You can toggle local markers during a match. To change marker visibility in the broadcast, restart Deadlock through the manager. To disable the game's markers, select Off before restarting. Select each player once at the start of the match.
Windows не подтвердил исключение меток из захвата. Локальные метки скрыты.	Windows could not confirm that the markers are excluded from capture. Local markers are hidden.
Steam не найден. Установите или откройте Steam и повторите запуск.	Steam was not found. Install or open Steam and try launching again.
Установка Deadlock не найдена в библиотеках Steam.	Deadlock was not found in the Steam libraries.
Запуск Deadlock через менеджер доступен в Windows.	Launching Deadlock through the manager is available on Windows.
Не удалось проверить, запущен ли Deadlock.	Could not check whether Deadlock is running.
Deadlock уже запущен. Закройте игру перед новым запуском.	Deadlock is already running. Close the game before launching it again.
Мастер-лицензия · бессрочно	Master license · no expiry
Активация Deadlock HUD Manager	Activate Deadlock HUD Manager
Скопируйте один код активации.	Copy a single activation code.
Скопируйте код активации dhma1_… из сообщения бота.	Copy the dhma1_… activation code from the bot's message.
Неизвестное приложение.	Unknown application.
Ключ установки некорректен.	Invalid installation key.
Установка не подтвердила владение ключом.	The installation did not prove ownership of the key.
Лицензия относится к другой установке или повреждена.	The license belongs to another installation or is damaged.
Проверьте дату и время Windows.	Check the Windows date and time.
Срок доступа истёк. Подключитесь к серверу активации.	Access expired. Connect to the activation server.
Для активации укажите адрес HTTPS без пути и параметров.	Enter an HTTPS address without a path or parameters for activation.
Слишком большой ответ сервера активации.	The activation server response is too large.
Сервер отклонил активацию.	The server rejected activation.
Некорректный ответ сервера активации.	Invalid response from the activation server.
Введите код активации dhma1_…	Enter the dhma1_… activation code.
Некорректный ID лицензии.	Invalid license ID.
Некорректный запрос на подтверждение установки.	Invalid installation verification request.
Сервер вернул другую лицензию.	The server returned a different license.
Сервер не подтвердил отвязку лицензии.	The server did not confirm license unlinking.
Некорректный номер версии.	Invalid version number.
Для обновлений нужен HTTPS URL.	Updates require an HTTPS URL.
Некорректные данные установщика.	Invalid installer metadata.
Неизвестное приложение в канале обновлений.	Unknown application in the update channel.
Слишком большой ответ канала обновлений.	The update channel response is too large.
Канал предназначен для другого приложения.	This channel is for another application.
Размер загрузки отличается от подписанного размера.	The download size differs from the signed size.
Контрольная сумма установщика не совпала.	The installer checksum does not match.
Установка обновлений доступна в Windows.	Installing updates is available on Windows.
Некорректная кодировка подписи.	Invalid signature encoding.
Недопустимый размер подписанных данных.	Invalid signed data size.
Неизвестный формат подписанных данных.	Unknown signed data format.
Подпись не прошла проверку.	Signature verification failed.
Некорректные подписанные данные.	Invalid signed data.
Некорректные данные лицензии.	Invalid license data.
Лицензия ещё не действует. Проверьте дату и время Windows.	The license is not yet valid. Check the Windows date and time.
Срок лицензии истёк.	The license has expired.
&Да	&Yes
&Нет	&No
Да	Yes
Нет	No
Экспорт HUD	Export HUD
Пакет HUD (*.zip)	HUD package (*.zip)
Заменить файл?	Replace file?
Редактор HUD	HUD editor
Не удалось загрузить связь с редактором.	Could not connect to the editor.
Закрыть редактор?	Close the editor?
Закрыть редактор без сохранения изменений?	Close the editor without saving changes?
Сбросить неприменённые правки и закрыть редактор?	Discard unapplied edits and close the editor?
У пакета нет доступных исходников.	The package has no available source files.
Исходные файлы HUD	HUD source files
Наведите курсор на элемент HUD и нажмите, чтобы открыть код.	Hover over a HUD element and click to open its source code.
Стили CSS	CSS styles
Текст в JavaScript	JavaScript text
Изменения применяются автоматически.	Changes are applied automatically.
Открыть предпросмотр в браузере	Open preview in browser
Встроенный просмотр	Embedded preview
Не удалось открыть файл.	Could not open the file.
Этот файл сохранён в другой кодировке. Редактор поддерживает UTF-8.	This file uses another encoding. The editor supports UTF-8.
Не удалось прочитать файл из пакета HUD.	Could not read the file from the HUD package.
Поиск в исходнике	Search source
Найти в файле	Find in file
Результат поиска	Search result
Предыдущее совпадение	Previous match
Следующее совпадение	Next match
Закрыть поиск	Close search
Не найдено	No match found
С конца	Wrapped to end
С начала	Wrapped to start
Совпадение в исходниках не найдено.	No match found in the source.
Выберите элемент во встроенном просмотре.	Select an element in the embedded preview.
Для выбранного ID нет однозначной записи. Поставьте курсор на строку, которая меняет текст.	The selected ID has no unique assignment. Place the cursor on the line that changes the text.
Найдите ID элемента, поставьте курсор на строку записи текста в JavaScript или выберите элемент во встроенном просмотре.	Find the element ID, place the cursor on the JavaScript line that sets its text, or select the element in the embedded preview.
Есть изменения. Применяем…	Applying changes…
Изменения применены.	Changes applied.
Проверьте путь Panorama.	Check the Panorama path.
Добавьте не более 80 символов до и после значения Panorama.	Use up to 80 characters before and after the Panorama value.
Макет превышает допустимый размер.	The layout exceeds the size limit.
Неизвестная версия макета HUD.	Unknown HUD layout version.
Укажите название HUD длиной от 1 до 80 символов.	Enter a HUD name between 1 and 80 characters.
Добавьте не более 60 блоков.	Add up to 60 blocks.
Некорректный блок в макете HUD.	Invalid block in the HUD layout.
Неизвестный тип блока.	Unknown block type.
Повторяющийся или некорректный блок.	Duplicate or invalid block.
Проверьте цвет блока.	Check the block color.
Проверьте текст и выравнивание блока.	Check the block text and alignment.
Проверьте настройки изображения.	Check the image settings.
Проверьте цвет рамки блока.	Check the block border color.
Проверьте отображение длинных ников.	Check how long nicknames are displayed.
Проверьте выбор предметов.	Check the selected items.
Проверьте команду и расположение ников игроков.	Check the team and player nickname layout.
HTML и CSS должны содержать не более 32 000 символов каждый.	HTML and CSS can each contain up to 32,000 characters.
Размер одного изображения должен быть не более 4 МБ.	Each image must be 4 MB or smaller.
Загрузите PNG, JPEG или WebP размером до 4096 × 4096.	Upload a PNG, JPEG or WebP image up to 4096 × 4096.
Изображения в макете занимают больше 16 МБ.	The images in the layout exceed 16 MB.
Не удалось прочитать макет HUD.	Could not read the HUD layout.
В макете отсутствует изображение.	An image is missing from the layout.
Не удалось прочитать изображение.	Could not read the image.
Макет HUD отсутствует в библиотеке.	The HUD layout is missing from the library.
В пакете отсутствует изображение из макета.	The package is missing a layout image.
В panel.json укажите список fields, не более 16 полей.	Declare a fields list with up to 16 fields in panel.json.
Поле настроек должно быть объектом JSON.	A settings field must be a JSON object.
Положите hud.json и index.html в корень ZIP.	Place hud.json and index.html in the ZIP root.
Укажите уникальный id из латинских строчных букв, цифр и дефисов.	Enter a unique id using lowercase Latin letters, digits and hyphens.
В hud.json укажите "game": "deadlock".	Set "game": "deadlock" in hud.json.
В variants укажите уникальные имена вариантов HUD.	Use unique HUD variant names in variants.
ZIP превышает 100 МБ.	The ZIP archive exceeds 100 MB.
Слишком большой набор файлов HUD.	The HUD files exceed the total size limit.
Архив содержит повреждённый файл.	The archive contains a damaged file.
Не удалось прочитать ZIP-пакет HUD.	Could not read the HUD ZIP package.
Имя ZIP в библиотеке должно совпадать с id.	The ZIP filename in the library must match the id.
Пакет HUD изменился. Откройте актуальный макет или сохраните копию.	The HUD package changed. Open the current layout or save a copy.
Пакет HUD изменился. Откройте его заново.	The HUD package changed. Open it again.
Редактировать можно только существующие файлы HTML, CSS и JavaScript.	Only existing HTML, CSS and JavaScript files can be edited.
Один из исходных файлов превышает 48 МБ.	A source file exceeds 48 MB.
Состав пакета HUD изменился. Откройте его заново.	The contents of the HUD package changed. Open it again.
Копировать URL таблицы по сети	Copy LAN table URL
Копировать URL героев по сети	Copy LAN heroes URL
Копировать URL Fight Recap по сети	Copy LAN Fight Recap URL
Задержка по данным SourceTV · —	SourceTV reported delay · —
Отставание от последнего тика SourceTV · —	Delay since the latest SourceTV tick · —'''


_POV_ROWS = '''Разрешение камер	Camera resolution
Авто	Auto
Ограничение для всех камер VDO.Ninja. Превью обновится в текущей комнате. Для уже открытых входов vMix повторите применение.	Limit for all VDO.Ninja cameras. The preview updates in the current room. Apply again to update open vMix inputs.
Если ник в VDO отличается, откройте «Имена гостей…», выберите поток и укажите игровой ник.	If the VDO nickname differs, open Guest names…, select the stream and enter the in-game nickname.
По Match ID · SourceTV	Match ID · SourceTV
Подключиться	Connect
Обновить составы	Refresh rosters
IP компьютера с vMix	vMix computer IP address
Применить к vMix	Apply to vMix
Пометить выбранного игрока без вебки или вернуть автоматическое определение.	Mark the selected player as having no camera or restore automatic detection.
Копировать URL для Companion	Copy Companion URL
Настройки сети	Network settings
Этот ПК · 127.0.0.1	This PC · 127.0.0.1
Адрес для Companion	Companion address
Порт API	API port
URL JSON матча с ПК наблюдателя	Match JSON URL from the observer PC
Ссылка сохранена. Нажмите «Подключиться».	URL saved. Click Connect.
Введите числовой Match ID.	Enter a numeric match ID.
Порядок портретов Panorama слева направо.	Panorama portraits ordered left to right.
Порядок SourceTV рассчитан по командам и линиям. Внутри линии он может отличаться от HUD.	SourceTV order is based on teams and lanes. Within a lane, it may differ from the HUD.
Ожидание позиций 12 игроков.	Waiting for 12 player positions.
SourceTV ещё не передал 12 однозначных позиций по линиям. Для порядка портретов используйте Panorama.	SourceTV has yet to report 12 distinct lane positions. Use Panorama for portrait order.
Ожидаем Match ID	Waiting for match ID
Нажмите «Подключиться», чтобы загрузить состав по указанному адресу или Match ID.	Click Connect to load the roster from the entered address or match ID.
Обновите список входов vMix в «Источники камер».	Refresh the vMix input list in Camera sources.
Нажмите «Обновить список», чтобы загрузить входы vMix.	Click Refresh list to load the vMix inputs.
Укажите оригинал и виртуальный вход для каждой позиции.	Choose an original and a virtual input for each position.
Состав изменился. Нажмите «Применить к vMix».	The roster has changed. Click Apply to vMix.
Чтобы применить текущий состав, нажмите «Применить к vMix».	Click Apply to vMix to apply the current roster.
URL для HTTP GET скопирован.	HTTP GET URL copied.
Дождитесь завершения текущей записи в vMix.	Wait for the current vMix write to finish.
Подключите состав матча, чтобы назначить устройства захвата.	Connect to the match roster to assign capture devices.
Подключите комнату через «Источники камер».	Connect to the room in Camera sources.
Ждём свежий список гостей VDO.Ninja. При необходимости откройте «Показать вход VDO.Ninja».	Waiting for a fresh VDO.Ninja guest list. Open Show VDO.Ninja sign-in if needed.
У гостей с видео проверьте ссылки просмотра и уникальность имён в VDO.Ninja.	Check that guests with video have viewing URLs and unique names in VDO.Ninja.
Гости уже в комнате. VDO.Ninja ещё не подтвердил видео с их вебок.	Guests are in the room. VDO.Ninja has yet to confirm their camera video.
Ждём гостей VDO.Ninja с включённым видео.	Waiting for VDO.Ninja guests with video enabled.
В режиме выбора входов укажите 12 пар оригиналов и виртуальных копий vMix.	Select 12 pairs of original inputs and virtual copies in manual mode.
Добавить новые камеры на свободные позиции.	Add new cameras to free positions.
Заполнить первые позиции вебками из VDO.Ninja.	Fill the first positions with VDO.Ninja cameras.
Проверяем входы vMix	Checking vMix inputs
Без вебки · вручную	No camera · manual
Вебка подключена	Camera connected
Читаем турнирные ники…	Reading tournament nicknames…
Состав изменился. Примените новый состав.	The roster has changed. Apply the new roster.
Проверяем поля титров vMix…	Checking vMix title fields…
Пресет vMix изменился. Обновите список входов.	The vMix preset has changed. Refresh the input list.
Проверяем прерванную запись vMix…	Checking the interrupted vMix write…
Проверьте журнал восстановления vMix.	Check the vMix recovery log.
Применяем ники к выбранным входам…	Applying nicknames to the selected inputs…
Проверяем оригиналы 1–12 и готовим виртуальные копии 13–24…	Checking originals 1–12 and preparing virtual copies 13–24…
Пресет vMix изменился. Проверьте входы титров.	The vMix preset has changed. Check the title inputs.
Проверяем прерванную запись перед повторным применением…	Checking the interrupted write before reapplying…
Применяем ники и проверяем 24 входа vMix…	Applying nicknames and checking 24 vMix inputs…
vMix подтвердил 24/24 входа.	vMix verified 24/24 inputs.
vMix подтвердил 24/24 входа. Нет однозначных совпадений с камерами.	vMix verified 24/24 inputs. No unambiguous camera matches.
vMix подтвердил 24/24 входа. Дождитесь списка гостей VDO.Ninja.	vMix verified 24/24 inputs. Wait for the VDO.Ninja guest list.
vMix подтвердил 24/24 входа. Назначения изменились. Примените камеры повторно.	vMix verified 24/24 inputs. The assignments have changed. Apply cameras again.
Назначаем камеры и заглушки выбранным входам…	Assigning cameras and placeholders to selected inputs…
Записываем турнирные ники в титры…	Writing tournament nicknames to titles…
Выберите для каждого игрока вход устройства захвата, уже добавленный в vMix.	For each player, choose a capture device input already added to vMix.
Обновить список входов	Refresh input list
Назначение устройств захвата	Capture device assignments
Вход vMix	vMix input
Сначала подключите состав матча.	Connect to the match roster first.
Выберите входы для игроков.	Choose inputs for the players.
Устройства захвата в пресете vMix не найдены.	The vMix preset contains no capture devices.
Без камеры	No device
Сохранённый вход отсутствует	Saved input is missing
Проверяем назначения источников захвата в vMix…	Checking capture source assignments in vMix…
В режиме захвата видео поступает в уже назначенные входы vMix.	In capture mode, video comes from the assigned vMix inputs.
Состав матча уже загружен. Сначала нажмите «Применить к vMix».	The roster is loaded. Click Apply to vMix first.
Ждём свежий список гостей VDO.Ninja.	Waiting for a fresh VDO.Ninja guest list.
Нет новых камер для свободных позиций.	No new cameras for free positions.
Пресет vMix изменился.	The vMix preset has changed.
Позиции входов в vMix изменились.	Input positions in vMix have changed.
Названия оригиналов в vMix изменились.	Original input titles in vMix have changed.
Названия виртуальных входов в vMix изменились.	Virtual input titles in vMix have changed.
Вход используется в эфире или Web Controller не подтвердил состояние выходов.	The input is on air or Web Controller could not verify the output state.
Не удалось подтвердить, что вход ещё показывает заглушку.	Could not verify that the input still displays a placeholder.
Добавляем новые камеры на свободные позиции…	Adding new cameras to free positions…
Не удалось проверить входы vMix.	Could not verify the vMix inputs.
Стандартные входы 1–24	Standard inputs 1–24
Задать вручную	Set manually
Входы vMix	vMix inputs
Укажите адрес и нажмите «Обновить список».	Enter the address and click Refresh list.
Проверьте локальный IPv4-адрес vMix.	Check the local vMix IPv4 address.
Получаем входы из vMix…	Reading vMix inputs…
Web Controller вернул некорректный список входов.	Web Controller returned an invalid input list.
Выберите вход	Choose input
Пары выбраны. vMix скрывает часть связей. Проверьте соответствие копий перед применением.	Pairs selected. vMix hides some relationships. Verify the copies before applying.
Выбрано 12 пар. Связи подтверждены пресетом vMix.	12 pairs selected. The vMix preset verified the relationships.
Прочитаны стандартные входы vMix.	Standard vMix inputs loaded.
Дважды щёлкните по полю или начните печатать, чтобы найти ник.	Double-click the field or start typing to find a nickname.
Укажите путь к TXT или CSV, ссылку Google Таблиц или HTTP(S)-ссылку на CSV.	Enter a TXT or CSV path, a Google Sheets URL or an HTTP(S) CSV URL.
Ссылка Google Таблиц содержит некорректный ID листа.	The Google Sheets URL contains an invalid sheet ID.
Файл TXT превышает 2 МБ.	The TXT file is larger than 2 MB.
Не удалось прочитать список ников. Сохраните TXT в UTF-8.	Could not read the nickname list. Save the TXT file as UTF-8.
Не удалось разобрать строку с никами. Проверьте разделители и кавычки.	Could not parse the nickname row. Check the delimiters and quotes.
В TXT нет ников. Запишите их в столбик или в одну строку через запятую.	The TXT file contains no nicknames. Put one on each line or separate them with commas on one line.
CSV превышает 2 МБ.	The CSV is larger than 2 MB.
По ссылке пришла веб-страница. Проверьте права на выгрузку CSV.	The URL returned a web page. Check permission to export the CSV.
Не удалось прочитать турнирную таблицу как CSV в UTF-8.	Could not read the tournament sheet as UTF-8 CSV.
Турнирная таблица пуста.	The tournament sheet is empty.
В строках 2–7 столбцов A–H нет игроков.	Rows 2–7 in columns A–H contain no players.
Турнирные ники	Tournament nicknames
Из матча	From match
Из файла	From file
В режиме «Из матча» до загрузки состава используются имена гостей VDO.Ninja.	From match uses VDO.Ninja guest names until the roster loads.
Файл TXT, CSV или ссылка Google Таблиц	TXT, CSV or Google Sheets URL
TXT: по одному нику на строку или в одну строку через запятую, точку с запятой либо табуляцию.	TXT can have one nickname per line or a single line separated by commas, semicolons or tabs.
Выбрать файл…	Choose file…
12 разных номеров входов титров, от HUD-слота 1 до HUD-слота 12.	Enter 12 distinct title input numbers in HUD slot order.
Сопоставить игроков…	Map players…
Источник ников	Nickname source
Файл или ссылка	File or URL
Входы титров по порядку HUD	Title inputs in HUD order
Поле титра vMix	vMix title field
В окне «Турнирные ники» укажите файл или ссылку на список ников.	Enter a file or a nickname list URL in Tournament nicknames.
Списки ников (*.txt *.csv *.tsv)	Nickname lists (*.txt *.csv *.tsv)
Укажите 12 номеров входов титров через запятую.	Enter 12 title input numbers separated by commas.
Для каждого HUD-слота нужен отдельный вход титра.	Each HUD slot needs a separate title input.
Укажите точное имя текстового поля vMix.	Enter the exact name of the vMix text field.
Проверьте ссылку на таблицу.	Check the spreadsheet URL.
Не удалось открыть файл с турнирными никами.	Could not open the tournament nickname file.
Турнирная таблица не ответила.	The tournament sheet did not respond.
Подключите состав матча или гостей с вебками из VDO.Ninja.	Connect to a match roster or VDO.Ninja guests with cameras.
Состав или источник изменился. Откройте сопоставление ещё раз.	The roster or source has changed. Open the mapping again.
Сопоставление турнирных ников	Tournament nickname mapping
Авто по игровому нику	Auto by in-game nickname
Сопоставления сохранены.	Mappings saved.
Прозрачность	Transparency
Чёрный фон	Black background
Своя картинка	Custom image
Заглушка без вебки	No-camera placeholder
Картинка для входов без вебки	Image for inputs without a camera
Изображения (*.png *.jpg *.jpeg *.webp *.bmp)	Images (*.png *.jpg *.jpeg *.webp *.bmp)
Выберите доступное изображение до 40 Мп.	Choose an accessible image up to 40 MP.
Не удалось открыть изображение.	Could not open the image.
Выберите картинку для заглушки.	Choose a placeholder image.
Проверьте IPv4-адрес vMix.	Check the vMix IPv4 address.
В настройках сети выберите интерфейс, доступный компьютеру с vMix.	In Network settings, choose an interface that the vMix computer can reach.
На ПК наблюдателя в HUD Manager нажмите «Копировать URL для Pop Manager» и вставьте полную ссылку.	On the observer PC, click Copy POV Manager URL in HUD Manager and paste the full URL here.
Подключение к HUD Manager…	Connecting to HUD Manager…
HUD Manager отклонил доступ (HTTP 403). Скопируйте URL заново и проверьте выбранный сетевой интерфейс на ПК наблюдателя.	HUD Manager denied access (HTTP 403). Copy the URL again and check the network interface on the observer PC.
HUD Manager недоступен. Проверьте адрес и доступ по сети.	HUD Manager is unavailable. Check the address and network access.
HUD Manager вернул ответ без JSON матча. Проверьте ссылку с ПК наблюдателя.	HUD Manager responded without match JSON. Check the URL from the observer PC.
HUD Manager доступен. Свежих данных Panorama с ПК наблюдателя пока нет.	HUD Manager is reachable. Waiting for fresh Panorama data from the observer PC.
HUD Manager доступен. Panorama ещё не передала обе команды.	HUD Manager is reachable. Waiting for Panorama to report both teams.
HUD Manager доступен. Ожидание 12 портретов текущего матча из Panorama.	HUD Manager is reachable. Waiting for 12 current-match portraits from Panorama.
HUD Manager отключён.	HUD Manager disconnected.
SourceTV не передаёт состав.	SourceTV is not reporting a roster.
Чтение SourceTV прервано.	SourceTV reading interrupted.
Поток SourceTV закрыт.	SourceTV stream closed.
Нужен игровой ник	In-game nickname required
Камеры в порядке верхней полосы HUD	Cameras in HUD top bar order
Поз. / клавиша	Pos. / hotkey
Игрок в HUD	HUD player
Название в vMix	vMix title
Состояние	Status
Видео выбранного игрока	Selected player's video
Если вместо веб-камеры видна заглушка, выберите игрока и подтвердите отсутствие камеры.	If a placeholder is displayed, select the player and confirm they have no camera.
По данным комнаты	Use room data
Подтверждаю видео	Confirm video
Подтверждаю отсутствие камеры	Confirm no camera
Подготовка двенадцати входов vMix	Prepare 12 vMix inputs
Место	Slot
Гость комнаты	Room guest
Гость выбран дважды	Guest selected twice
Гость вышел	Guest left
Ожидание порядка	Waiting for player order
Ожидание комнаты	Waiting for the room
Номер входа занят дважды	Input number assigned twice
Сначала подключите комнату и дождитесь свежего списка гостей.	Connect to the room and wait for a fresh guest list.
В комнате нет гостей с уникальным игровым именем. Проверьте Label.	No guests have unique in-game names. Check the labels.
Исправьте повторяющихся гостей или номера входов.	Fix duplicate guests or input numbers.
Видео 12 гостей не подтверждено. Подготовка прочитает GUID оригиналов. Страницы сохранятся.	Video for 12 guests is unconfirmed. Preparation reads original input GUIDs and keeps their pages.
Нужен полный порядок 12 разных игроков. Проверьте данные матча и верхней полосы HUD.	An ordered list of 12 distinct players is required. Check the match and HUD top bar data.
Дождитесь свежего списка гостей VDO.Ninja.	Wait for a fresh VDO.Ninja guest list.
Нет совпадений. Сверьте Label гостей с никами игроков. Отправка заблокирована.	No matches. Compare guest labels with player nicknames before applying.
Проверьте строки с ошибками. Для отправки нужны однозначные назначения всех 12 входов.	Check the rows with errors. All 12 inputs need unique assignments before applying.
Видео гостей не подтверждено. Выберите игрока в таблице и укажите состояние его камеры.	Guest video is unconfirmed. Select a player in the table and set their camera status.
Видео подтверждено	Video confirmed
Видео не определено · пропуск	Video unknown · skipped
Без видео · прозрачно	No video · transparent
Нет камеры · прозрачно	No camera · transparent
Гости комнаты VDO.Ninja	VDO.Ninja room guests
Укажите игровой ник в имени гостя или в параметре &label= его ссылки. Для импорта нужны разные ники.	Use the in-game nickname as the guest name or in the URL's &label= parameter. Each guest needs a unique nickname.
Приватная ссылка Director или Co-Director	Private Director or Co-Director URL
Вставьте ссылку директора комнаты	Paste the room director URL
После успешного запуска ссылка сохраняется в настройках на этом ПК.	The URL is saved on this PC after a successful launch.
Открыть как режиссёр (включая гостей вне сцены)	Open as director (include off-stage guests)
Дополнительные настройки	Advanced settings
Интервал обновления списка гостей	Guest list refresh interval
 с	 s
Изменение применяется к открытой вкладке комнаты.	The change applies to the open room tab.
Передавать гостей в Live и Replay	Send guests to Live and Replay
Подключиться к комнате	Connect to room
Открыть вкладку	Open tab
Если вкладка закрылась, откройте её снова и оставьте открытой для импорта.	If the tab closes, reopen it and keep it open to import guests.
Способ назначения входов vMix	vMix input assignment mode
Вручную по гостям	Manually by guest
По позициям HUD	By HUD position
Гости комнаты и входы vMix	Room guests and vMix inputs
Имя гостя	Guest name
Пара камер	Camera pair
Копировать ссылку камеры	Copy camera URL
IPv4 компьютера с vMix	vMix computer IPv4 address
Порт Web Controller	Web Controller port
Выберите номера существующих входов Web Browser. За один раз можно применить до 12 камер.	Choose existing Web Browser input numbers. Apply up to 12 cameras at once.
Применить в vMix	Apply in vMix
Применить по позициям HUD в vMix	Apply HUD positions in vMix
Подготовить 12 входов в vMix	Prepare 12 inputs in vMix
Выберите 12 существующих входов Web Browser. Пустые места получат прозрачную страницу с именем «-».	Choose 12 existing Web Browser inputs. Empty positions get a transparent page named “-”.
Номер задаётся при подготовке 12 входов.	The number is set when preparing the 12 inputs.
Применить порядок в vMix	Apply order in vMix
Имена гостей…	Guest names…
Гость по исходному имени и Stream ID	Guest by original name and Stream ID
Игровой ник для этого потока	In-game nickname for this stream
Сохранить имя	Save name
Вернуть имя VDO	Restore VDO name
Гость и Stream ID	Guest and Stream ID
Имя в этой комнате	Name in this room
Имя обновлено.	Name updated.
Укажите уникальный игровой ник для выбранного потока.	Enter a unique in-game nickname for the selected stream.
Проверьте, что входы 1–12 являются оригинальными браузерами.	Check that inputs 1–12 are original browser inputs.
В очереди	Queued
Подготовьте 12 оригинальных входов vMix.	Prepare 12 original vMix inputs.
Для игроков матча не хватает свободных оригиналов. Проверьте гостей на шаге подготовки.	There are too few free original inputs for the players. Check the guests in the preparation step.
Ожидаем порядок 12 игроков матча.	Waiting for the order of 12 match players.
Если главный Director уже открыт, разрешите Co-Director в Room Settings и используйте приглашение второго режиссёра.	If the main Director is open, enable Co-Director in Room Settings and use the co-director invitation.
Режим сцены показывает подключённых к ней гостей. Главный Director может оставаться открытым. Приглашение Co-Director включает режим режиссёра автоматически.	Scene mode shows the guests connected to the scene. The main Director can stay open. A Co-Director invitation enables director mode automatically.
Открываем комнату в браузере…	Opening the room in the browser…
Ожидаем список гостей. Оставьте вкладку браузера открытой.	Waiting for the guest list. Keep the browser tab open.
Не удалось подключиться. Проверьте ссылку директора и повторите попытку.	Could not connect. Check the director URL and try again.
Список гостей обновлён.	Guest list updated.
Список гостей не обновляется. Нажмите «Открыть вкладку» и проверьте комнату в браузере.	The guest list is no longer updating. Click Open tab to check the room in the browser.
Повторяется Stream ID	Duplicate Stream ID
Без имени	Unnamed
Пропустить	Skip
Не назначена	Unassigned
Номер занят дважды	Number used twice
Лимит 12 камер	12-camera limit
Видео не определено · ручной вывод	Video unknown · manual output
Пропущен	Skipped
Укажите локальный IPv4 компьютера с vMix или 127.0.0.1.	Enter the local IPv4 address of the vMix computer or 127.0.0.1.
Применяем назначения в vMix…	Applying assignments in vMix…
Получен ответ vMix	vMix responded
Ответ vMix получен.	Response received from vMix.
Комната отключена.	Room disconnected.
Интервал фоновой проверки комнаты на этом компьютере.	Background room check interval on this computer.
Показать вход VDO.Ninja	Show VDO.Ninja sign-in
Скрыть вход VDO.Ninja	Hide VDO.Ninja sign-in
Открыть форму входа в текущую фоновую сессию.	Open sign-in for the current background session.
Не удалось запустить встроенный браузер. Проверьте установку Qt WebEngine.	Could not start the embedded browser. Check the Qt WebEngine installation.
Не удалось открыть локальную вкладку. Проверьте браузер по умолчанию.	Could not open the local tab. Check the default browser.
Подключение к комнате в фоне…	Connecting to the room in the background…
Связь с комнатой потеряна. Ожидаем переподключения VDO.Ninja.	Room connection lost. Waiting for VDO.Ninja to reconnect.
В списке повторяется Stream ID. Назначения камер сохранены.	The list contains a duplicate Stream ID. Camera assignments are preserved.
Ожидание гостей. При необходимости нажмите «Показать вход VDO.Ninja».	Waiting for guests. Click Show VDO.Ninja sign-in if needed.
Ожидание гостей. Проверьте вход в комнату во вкладке браузера.	Waiting for guests. Check room sign-in in the browser tab.
Фоновая сессия ожидает ответа VDO.Ninja. Последние назначения сохранены.	The background session is waiting for VDO.Ninja. The last assignments are preserved.
Разрешить	Allow
Отклонить	Deny
Вход в комнату VDO.Ninja	VDO.Ninja room sign-in
VDO.Ninja запрашивает подтверждение. Завершите вход ниже.	VDO.Ninja requires confirmation. Complete sign-in below.
Пустой или некорректный Stream ID гостя.	Missing or invalid guest Stream ID.
Вставьте HTTPS-ссылку режиссёра VDO.Ninja с параметром director и названием комнаты.	Paste the VDO.Ninja HTTPS director URL with the director parameter and room name.
Для автоматических ссылок укажите пароль комнаты в ссылке директора параметром password.	For automatic URLs, set the room password in the director URL's password parameter.
Для этой комнаты нужны отдельные права просмотра. Используйте готовые ссылки гостей в «Камеры до матча».	This room needs separate viewing permissions. Use the guests' viewing URLs in Pre-match cameras.
Не удалось подтвердить безопасное обновление входа.	Could not verify that the input can safely be updated.
Передать входы в VDO Ninja	Transfer inputs to VDO Ninja
Нужны 12 назначенных пар камер в порядке игровых позиций.	12 assigned camera pairs in match position order are required.
Укажите 24 различных GUID оригиналов и виртуальных копий.	Select 24 distinct original and virtual input GUIDs.
Названия входов повторяются. Проверьте ники гостей VDO.	Input names repeat. Check the VDO guest nicknames.
Проверьте ники подключённых гостей VDO.	Check the connected VDO guests' nicknames.
Повторяются ники игроков. Проверьте состав.	Player nicknames repeat. Check the roster.
Выбранный вход исчез из пресета vMix. Обновите список входов.	The selected input disappeared from the vMix preset. Refresh the input list.
Входы 1–12 должны содержать ровно 12 назначенных оригиналов.	Inputs 1–12 must contain exactly 12 assigned originals.
Входы 13–24 должны содержать ровно 12 назначенных виртуальных копий.	Inputs 13–24 must contain exactly 12 assigned virtual copies.
Синхронизация прервана. Сохранён журнал для восстановления входов.	Sync interrupted. The input recovery log was saved.
Проверьте локальный адрес и порт vMix.	Check the local vMix address and port.
Проверьте список камер.	Check the camera list.
Читаем входы vMix…	Reading the vMix preset…
Журнал нечитаем. Используйте копию рабочего пресета vMix.	The recovery log cannot be read. Use a copy of the working vMix preset.
Состав, назначение или управление изменились. Сверьте текущий план.	The roster, assignment or control changed. Check the current plan.
Банк vMix изменился. Выберите камеру по обновлённому списку.	The vMix input bank changed. Select a camera from the refreshed list.
Есть прерванная синхронизация. Сначала проверьте восстановление входов.	A sync was interrupted. Check input recovery first.
Пресет vMix изменился. Проверьте пары.	The vMix preset changed. Check the pairs.
Изменён порядок оригиналов. Повторите проверку пула камер.	The order of originals changed. Check the camera pool again.
Web Controller вернул некорректный XML.	Web Controller returned invalid XML.
Неверный список входов vMix.	The vMix input list is invalid.
Ожидаем восстановления названия после обновления страницы камеры.	Waiting for the title to recover after reloading the camera page.
Есть прерванная синхронизация. Проверьте журнал и восстановите входы.	A sync was interrupted. Check the log and recover the inputs.
Операция отменена.	Operation canceled.
Проверены выбранные оригиналы и виртуальные копии.	Selected originals and virtual copies verified.
Проверены входы 1–12 и виртуальные копии 13–24.	Inputs 1–12 and virtual copies 13–24 verified.
Номера посторонних входов изменились. Синхронизация остановлена.	Other input numbers changed. Sync stopped.
Номера выбранных входов изменились во время записи. Повторите применение.	Selected input numbers changed during the write. Apply again.
Обнаружено постороннее изменение входов. Синхронизация остановлена.	An unexpected change to inputs was detected. Sync stopped.
Порядок входов изменился. Повторите применение.	The input order changed. Apply again.
Перестановка входов не сходится. Сверьте порядок в vMix.	The input reorder did not match expectations. Verify the order in vMix.
Текущее состояние отличается от журнала. Проверьте Program, пресет и изменения других операторов.	The current state differs from the log. Check Program, the preset and other operators' changes.
vMix не подтвердил команду восстановления.	vMix did not confirm the recovery command.
Доступные параметры восстановлены. Сверьте скрытые значения или заголовки с копией пресета vMix.	Available settings restored. Check hidden values or titles against a copy of the vMix preset.
Предыдущие порядок, названия и изменённые доступные параметры восстановлены.	The previous order, names and changed settings were restored.
vMix не подтвердил перемещение или название входа в XML.	vMix did not verify the input move or title in XML.
GUID, порядок или заголовки изменились во время записи. Обновите план.	GUIDs, input order or titles changed during the write. Refresh the plan.
Список входов изменился во время синхронизации.	The input list changed during sync.
Повреждена запись о состоянии входов. Сверьте пресет перед восстановлением.	The input state record is damaged. Check the preset before recovery.
Не удалось сохранить журнал изменений на диск.	Could not save the change log to disk.
Номера входов пресета неоднозначны. Проверьте пресет в vMix.	The preset input numbers are ambiguous. Check the preset in vMix.
На входах 1–12 нужны оригиналы Web Browser.	Inputs 1–12 require original Web Browser inputs.
На входах 13–24 обнаружен посторонний вход. Проверьте банк виртуальных копий.	An unexpected input was found in slots 13–24. Check the virtual copy bank.
Копия оригинала находится за пределами банка 13–24.	A virtual copy is outside inputs 13–24.
Сохранённый оригинал или его копия находятся вне ожидаемого банка.	A saved original or copy is outside its expected input bank.
Сохранённые GUID пар расходятся с каталогом vMix.	Saved input pairs have GUIDs that differ from the vMix input list.
У копии другой оригинал или найдена повторная копия.	A virtual copy has a different source, or there is a duplicate copy.
Связь копии с оригиналом расходится с фиксированным порядком 1–12 и 13–24.	A virtual copy's source differs from the expected order in inputs 1–12 and 13–24.
Проверьте адрес vMix и порт Web Controller.	Check the vMix address and Web Controller port.
Операция остановлена. Проверьте текущий адрес и управление входами.	Operation stopped. Check the current address and input control.
Не удалось прочитать пресет vMix. После восстановления связи проверьте пул.	Could not read the vMix preset. Check the input pool after reconnecting.
Пресет vMix сменился. Операция остановлена.	The vMix preset changed. Operation stopped.
В пресете есть незавершённая запись vMix.	The preset has an unfinished vMix write.
Во время настройки изменился Program. Проверьте выходы и повторите проверку пула.	Program changed during setup. Check the outputs and verify the pool again.
Список входов изменился во время проверки. Повторите настройку.	The input list changed during verification. Repeat setup.
Не удалось проверить пул в текущем пресете vMix.	Could not check the input pool in the current vMix preset.
Проверены 12 оригиналов и 12 нативных копий. Сохраните пресет в vMix.	12 originals and 12 native copies verified. Save the preset in vMix.
Проверьте сохранённое состояние настройки пула.	Check the saved input pool setup state.
Состав исходного банка изменился. Проверьте оригиналы и копии в vMix.	The original input bank changed. Check originals and copies in vMix.
vMix не подтвердил создание копии. Повторяем проверку каталога.	vMix did not confirm the new copy. Checking the input list again.
Во время создания изменилось несколько входов. Сверьте каталог vMix.	Several inputs changed while the copy was being created. Check the vMix input list.
Не удалось подтвердить новую виртуальную копию. Проверьте входы в vMix.	Could not verify the new virtual copy. Check the vMix inputs.
Новая копия связана с другим GUID. Проверьте исходный вход.	The new copy is linked to another GUID. Check the source input.'''


_STAT_ROWS = '''Синхронизация турнира доступна только через HUD Manager.	Tournament sync is only available through HUD Manager.
Проверяем файл Gold…	Checking Gold file…
Сохраняем Gold…	Saving Gold…
Конфликт Gold · открыть обзор	Gold sync issue · open overview
Обзор	Overview
Аналитика	Analytics
Импорт Gold	Import Gold
Текущая сессия	Current session
Настроить подключение	Connection settings
Синхронизация турнира	Tournament sync
Автоматически импортировать Gold из HUD Manager	Automatically import Gold from HUD Manager
Ожидание подключения к HUD Manager.	Waiting for HUD Manager connection.
Автоматическая синхронизация отключена.	Automatic sync disabled.
Новые подтверждённые матчи сохраняются без дубликатов. Изменения настройки действуют при следующем подключении.	New confirmed matches are saved once. This setting takes effect on the next connection.
Эфирные данные	Broadcast data
Настроить экспорт	Export settings
Источник: {name} · Игроков: {count}	Source: {name} · Players: {count}
Профиль: {name} · {status}	Profile: {name} · {status}
Конфликты синхронизации: {details}	Sync conflicts: {details}
Gold сохранён · новые матчи: {new} · существующие: {existing}	Gold saved · new matches: {new} · existing: {existing}
Импорт архива HUD Manager (.json или .csv). Проверка не изменяет историю. Совпадающие матчи не дублируются, конфликты не перезаписываются.	Import a HUD Manager archive (.json or .csv). Preview does not change history. Duplicate matches are skipped; conflicts are not overwritten.
Выберите файл Gold для предварительной проверки.	Choose a Gold file to preview.
Файл Gold	Gold file
Новые матчи	New matches
Уже сохранены	Already saved
Конфликты импорта	Import conflicts
Проверить файл	Preview file
Импортировать	Import
История недоступна. Импорт отключён.	History unavailable. Import disabled.
Не удалось проверить файл: {error}	Could not preview file: {error}
Не удалось импортировать: {error}	Could not import: {error}
Обнаружены конфликты. Изменения не внесены.	Conflicts found. No changes made.
Импорт завершён. История обновлена.	Import complete. History updated.
Проверка завершена. Для сохранения нажмите «Импортировать».	Preview complete. Select Import to save.
HUD не поддерживает синхронизацию турнира. Обновите HUD Manager.	HUD does not support tournament sync. Update HUD Manager.
HUD отклонил синхронизацию турнира. Проверьте URL и ключ.	HUD rejected tournament sync. Check the URL and token.
Синхронизация турнира временно недоступна.	Tournament sync temporarily unavailable.
Некорректный пакет синхронизации турнира.	Invalid tournament sync package.
Турнир HUD подключён.	HUD tournament connected.
На HUD не выбран турнир.	No tournament selected in HUD.
Для синхронизации турнира используйте локальный URL HUD Manager.	Use a local HUD Manager URL for tournament sync.
CSV профиля	Profile CSV
JSON профиля	Profile JSON
Все источники · JSON	All sources · JSON
Стандартные поля игроков · JSON	Default player fields · JSON
Выбранные поля · JSON	Selected fields · JSON
Выбранные поля · CSV	Selected fields · CSV
Полный JSON с вложенными данными всех источников.	Complete JSON with nested data from every source.
Фиксированная таблица игроков для vMix.	Fixed player table for vMix.
Таблица JSON с колонками, псевдонимами и раскладкой профиля.	JSON table with the profile’s columns, aliases and layout.
Таблица CSV с колонками, псевдонимами и раскладкой профиля.	CSV table with the profile’s columns, aliases and layout.
DSM не смог запустить выдачу JSON. Обновите список и выберите другой интерфейс.	DSM could not start JSON sharing. Refresh the list and select another interface.
LAN-доступ открыт.	LAN access enabled.
URL JSON из HUD Manager	JSON URL from HUD Manager
Вкладка	Sheet tab
Выберите интерфейс, доступный со второго ПК, и нажмите «Открыть доступ».	Select the interface reachable from the other PC and click Enable access.
Выберите сетевой интерфейс и повторите.	Select a network interface and try again.
Выбрать файл	Choose file
Данные получены.	Data received.
Для другого ПК выберите интерфейс локальной сети. Для этого ПК подойдёт Loopback.	For another PC, choose a LAN interface. Use loopback on this PC.
Запись данных	File and spreadsheet output
Заполните настройки выбранной выгрузки.	Complete the settings for the selected output.
Локальная история	Local history
На ПК наблюдателя включите LAN-доступ в HUD Manager и скопируйте URL JSON матча.	On the observer PC, enable LAN access in HUD Manager and copy the match JSON URL.
Наблюдаемые матчи с Match ID сохраняются автоматически.	Observed matches with a Match ID are saved automatically.
Турнир по умолчанию: {name} · точный контекст HUD имеет приоритет	Default tournament: {name} · exact HUD context takes priority
Наблюдаемые матчи с Match ID сохраняются автоматически. При параллельном сборе выбранный турнир — резервный для новых матчей без точного контекста HUD.	Observed matches with Match ID are saved automatically. For parallel collection the selected tournament is the fallback for new games without exact HUD context.
Название сезона (необязательно)	Season name (optional)
Название, ключ, путь JSON или игрок	Name, key, JSON path or player
Не удалось прочитать сетевые интерфейсы.	Could not read the network interfaces.
Не удалось сохранить настройки. Проверьте права на папку настроек DSM.	Could not save settings. Check permissions for the DSM settings folder.
Общий JSON содержит все источники. vMix JSON использует стандартные колонки игроков.	Complete JSON includes every source. vMix JSON uses the default player columns.
Ожидание сигнала · последние полученные данные	Waiting for the feed · showing the last received data
Открываем сетевой доступ…	Enabling network access…
Оценка победы	Win estimate
Оценка победы недоступна	Win estimate unavailable
Подключение напрямую к трансляции SourceTV. Задержка зависит от ретрансляции.	Connect directly to a SourceTV broadcast. Delay depends on the relay.
Поиск трансляции SourceTV…	Looking for the SourceTV broadcast…
Порт DSM 53559 занят. Закройте другую копию Stat Manager и снова откройте доступ.	DSM port 53559 is in use. Close the other Stat Manager instance and enable access again.
Порядок и названия колонок общие для предпросмотра, CSV и ссылок профиля.	Preview, CSV and profile links all use the same column order and headings.
Проверяем сетевые интерфейсы…	Checking network interfaces…
Профиль выгрузки	Export profile
Сбор прерван. Проверьте настройки источника и доступ к файлам выгрузки.	Collection stopped. Check the source settings and access to the export files.
Сервисный аккаунт	Service account
Сетевых IPv4-адресов нет. Loopback работает на этом ПК.	No network IPv4 addresses were found. Loopback works on this PC.
Сохранить CSV…	Save CSV…
Финальные снимки HUD…	Final HUD snapshots…
Автоматически сохранённые финальные данные игры. Не изменяют результаты турнира.	Automatically saved final game data. Does not change tournament results.
Ссылка Google Sheets	Google Sheets URL
Ссылки JSON и CSV используют выбранный профиль. Токен доступа включён в URL.	The JSON and CSV links use the selected profile. The URL includes an access token.
Укажите источник и нажмите «Подключить».	Choose a source and click Connect.
Файл сохранён.	File saved.
Шаблон RIO · профиль применяется только к ссылкам профиля.	RIO template · the profile applies to the profile links only.
Шаблон RIO заменяет раскладку профиля в предпросмотре и записываемом файле.	The RIO template overrides the profile layout in the preview and output file.
Этот ПК (Loopback)	This PC (loopback)
данные источника	upstream data
окончательный результат	final result
оценка по душам, без калибровки	souls-based estimate, uncalibrated
таймер недоступен	clock unavailable
ID аккаунта Steam или ник	Steam account ID or nickname
Match ID · лечение	Match ID · healing
Match ID · урон	Match ID · damage
Аккаунт Steam	Steam account
Ассисты в среднем	Average assists
Включить незавершённые	Include incomplete matches
ГГГГ-ММ-ДД	YYYY-MM-DD
Дата матча	Match date
Длительность, с	Duration, s
Завершён	Final
История сохранена.	History saved.
Локальная история наблюдений. История героев из API доступна во входящих данных.	This is locally observed history. API hero history is in Incoming data.
Любой ID героя	Any hero ID
Любой сезон	Any season
Макс. лечение	Max healing
Макс. урон героям	Max hero damage
Матчи по этим фильтрам не найдены. Для записи нужен Match ID.	No matches found for these filters. A Match ID is required for recording.
Не удалось открыть локальную историю.	Could not open local history.
Незавершён	Incomplete
По дату	To date
Победитель	Winner
Процент побед	Win rate
С даты	From date
Сводка по игрокам	Player summary
Смерти в среднем	Average deaths
Сохранить историю	Save history
Средние души в минуту	Average souls per minute
Средний урон героям	Average hero damage
Средний урон объектам	Average objective damage
Убийства в среднем	Average kills
Фильтры истории	History filters
Panorama по LAN	Panorama over LAN
SourceTV по Match ID	SourceTV by Match ID
Некорректные данные активации Stat Manager.	The Stat Manager activation data is invalid.
Выберите хотя бы одну колонку.	Select at least one column.
Выбранные колонки	Selected columns
Добавить путь JSON	Add JSON path
Доступные колонки	Available columns
Заголовок выбранной колонки в экспорте	Heading for this column in the export
Колонки профиля	Profile columns
Название, ключ или путь JSON	Name, key or JSON path
Общие данные	Global fields
Одна строка на матч	One row per match
Основные	Basics
Строка на игрока	One row per player
Укажите путь вида /sources/источник/показатель.	Enter a pointer like /sources/source/metric.
SourceTV · задержка	SourceTV · delay
Задержка SourceTV, с	SourceTV delay, s
Задержка сегмента, с	Segment delay, s
Метод	Method
Статус	Status
Нужен CSV в формате RIODEADLOCK2 - MVP.	A RIODEADLOCK2 - MVP CSV template is required.
Укажите ссылку Google Sheets.	Enter a Google Sheets URL.
Вставьте URL JSON из HUD Manager.	Paste the JSON URL from HUD Manager.
Нельзя выбрать локальный путь файла.	Could not select the local file path.
Укажите числовой Match ID для SourceTV.	Enter a numeric Match ID for SourceTV.
Для SourceTV нужны Node.js 22+ и установленный парсер.	SourceTV requires Node.js 22+ and the installed parser.
Трансляция SourceTV завершена.	The SourceTV broadcast has ended.
Введите название профиля экспорта.	Enter a name for the export profile.
Неизвестный формат таблицы профиля.	Unknown export profile layout.
Недопустимые или повторяющиеся ключи колонок.	Invalid or duplicate column keys.
Названия колонок профиля должны быть уникальными.	Export column headings must be unique.
Псевдонимы колонок должны быть непустыми строками.	Column aliases must be non-empty text.
Выберите локальный IPv4-адрес.	Select a local IPv4 address.
Для шаблона, архива и CSV укажите разные файлы.	Use separate paths for the template, archive and CSV.
Для Google Sheets укажите вкладку и файл сервисного аккаунта.	Enter a sheet tab and a service account file for Google Sheets.
DSM не вернул ожидаемый JSON. Закройте доступ и откройте его снова.	DSM did not return the expected JSON. Disable access and enable it again.
Не удалось проверить JSON на этом интерфейсе. Выберите другой интерфейс и повторите.	Could not verify JSON on this interface. Choose another interface and try again.
Включите LAN-доступ в HUD Manager и скопируйте URL JSON матча.	Enable LAN access in HUD Manager and copy the match JSON URL.
Скопируйте свежий URL JSON матча из HUD Manager. Проверьте ключ и локальную сеть.	Copy a fresh match JSON URL from HUD Manager. Check the token and local network.
нет ответа	no response
MVP матча	Match MVP
MVP (предварительно)	Provisional MVP
Введите даты в формате ГГГГ-ММ-ДД.	Enter dates in YYYY-MM-DD format.
Начальная дата должна быть не позже конечной.	The start date must be on or before the end date.
Даты выходят за поддерживаемый диапазон.	The dates are outside the supported range.
Источник результата	Result source
Оператор	Operator
Трансляция	Broadcast
Победа Amber	Amber won
Победа Sapphire	Sapphire won
Завершён, победитель неизвестен	Finished, winner unknown
Результат матча…	Match result…
Выберите результат	Choose an outcome
Чтобы выбрать матч в таблице, откройте вкладку «Матчи» и включите незавершённые.	To select a match from the table, open the Matches tab and include incomplete matches.
Не удалось сохранить результат матча.	Could not save the match result.
История героев ещё не получена. Её передаёт HUD Manager.	Waiting for hero history from HUD Manager.
История героев отключена. Включите «История игроков через Deadlock API» в HUD Manager.	Hero history is disabled. Enable “Player history via Deadlock API” in HUD Manager.
История героев появится, когда HUD Manager определит аккаунты Steam и героев игроков.	Waiting for HUD Manager to identify the players’ Steam accounts and heroes.
HUD Manager загружает историю героев из Deadlock API…	HUD Manager is fetching hero history from the Deadlock API…
Deadlock API не вернул историю героев. HUD Manager повторит запрос.	Hero history is unavailable from the Deadlock API. HUD Manager will retry.
История героев получена. Пустые поля означают, что API не предоставил эти показатели.	Hero history received. Blank fields mean the API did not supply those metrics.
Матч с таким ID отсутствует в локальной истории.	No match with that ID is in local history.'''


_TOURNAMENT_ROWS = '''Настройка турниров\tTournament setup
Турнир\tTournament
Турнир для новых матчей\tTournament for new matches
Название турнира\tTournament name
Название команды\tTeam name
Новый турнир\tNew tournament
Новая команда\tNew team
Сохранить турнир\tSave tournament
Сохранить команду\tSave team
Состав\tRoster
Steam Account ID или SteamID64, по одному на строку\tSteam Account ID or SteamID64, one per line
Турнир для матчей…\tAssign matches to tournament…
Match ID через пробел или запятую\tMatch IDs separated by spaces or commas
Обычные матчи\tRegular matches
По составам\tDetect from rosters
Для матчей со сменой сторон оставьте обе команды на автоопределении или настройте игры по одной.\tFor matches with side swaps, use roster detection or assign sides one match at a time.
Не удалось сохранить изменения в истории.\tCould not save changes to match history.
Введите название турнира.\tEnter a tournament name.
Турнир не найден.\tTournament not found.
Турнир с таким названием уже существует.\tA tournament with this name already exists.
Введите название команды.\tEnter a team name.
Укажите корректные Steam Account ID или SteamID64.\tEnter valid Steam Account IDs or SteamID64 values.
В этом турнире аккаунт Steam уже зарегистрирован в другой команде.\tA Steam account is already registered with another team in this tournament.
Команда не найдена в этом турнире.\tTeam not found in this tournament.
Команда с таким названием уже существует.\tA team with this name already exists.
Укажите хотя бы один Match ID.\tEnter at least one Match ID.
В локальной истории нет одного или нескольких матчей.\tOne or more matches are missing from local history.
Выберите две разные команды этого турнира.\tSelect two different teams from this tournament.
Укажите числовой Match ID для SourceTV.\tEnter a numeric SourceTV match ID.
Все турниры и обычные матчи\tAll tournaments and regular matches
Соперник\tOpponent
Все команды\tAll teams
Все соперники\tAll opponents
Команды\tTeams
Команда Amber\tAmber team
Команда Sapphire\tSapphire team
Поражения\tLosses
URL турнира · JSON\tTournament URL · JSON
URL турнира · CSV\tTournament URL · CSV
Откройте LAN-доступ в разделе «Экспорт», чтобы скопировать ссылку.\tEnable LAN access in Export to copy the URL.'''

_OBSERVER_ROWS = """. Esc — отмена.	. Esc cancels.
. Передайте код Slave.	. Share the code with the secondary computer.
. Скачать и установить её?	. Download and install it?
; действует запасное сочетание	; fallback shortcut active
ID матча	Match ID
IPv4 компьютера Main	Primary computer IPv4
Main вернул неверное подтверждение. Результат сохранён для повтора.	The primary computer returned an invalid acknowledgement. The result was kept for retry.
Main должен быть запущен.	Start the primary computer first.
Main ещё не готов передавать данные.	The primary computer is not ready to send data yet.
Main не принял данные.	The primary computer rejected the data.
Main не смог сохранить результат. Повторите попытку.	The primary computer could not save the result. Try again.
Main недоступен. Повторите попытку с тем же результатом.	Primary computer unavailable. Retry with the same result.
Main недоступен; повторное подключение…	Primary computer unavailable; reconnecting…
Main отклонил код записи или не разрешил результаты DSM.	The primary computer rejected the write code or disabled DSM result submission.
Main отклонил код подключения.	The primary computer rejected the connection code.
Main работает:	Primary running:
Main — ведущий	Main — primary
Main: выберите турнир, команды и активный матч.	Primary: select a tournament, both teams and the active match.
Main: не удалось обновить данные. Передаётся последний корректный снимок.	Primary: update failed. Sending the last valid snapshot.
Slave подключён к Main · версия данных	Connected to primary · data version
Slave — ведомый	Slave — secondary
Slave: Main недоступен. Сохранены последние данные; переподключение…	Secondary: primary unavailable. Retrying with the last known data.
Slave: Main отклонил код. Проверьте код подключения.	Secondary: code rejected. Check the connection code.
Slave: отклонены некорректные или несовместимые данные Main.	Secondary: invalid or incompatible primary data rejected.
Slave: подключение к Main…	Secondary: connecting to primary…
Slave: слишком большой ответ Main.	Secondary: primary response too large.
Steam Account ID должен быть числом.	Steam Account ID must be numeric.
URL живого предпросмотра скопирован.	Live preview URL copied.
» из библиотеки менеджера?	” from the manager library?
Автономно	Standalone
Активация	Activation
Активный турнир	Active tournament
В игре откройте консоль (F7) и выполните запрос, чтобы записать исходную скорость. Команда скорости действует и в текущем матче. Deadlock сохраняет значение. Для восстановления введите ту же команду с исходным числом. По умолчанию — 600.	Open the in-game console (F7) and run the query to note your original speed. The speed command also works during a match. Deadlock saves the value. To restore it, run the command again with the original number. The default is 600.
Введите действительный код подключения Main.	Enter a valid primary connection code.
Введите код подключения с компьютера Main.	Enter the connection code from the primary computer.
Введите порт и код записи результата Main.	Enter the primary result port and write code.
Версия	Version
Восстановлены стандартные сочетания.	Default shortcuts restored.
Выберите две разные команды и победителя.	Select two different teams and the winner.
Выберите команду	Select a team
Выберите команду турнира.	Select a tournament team.
Выберите команды, победителя и дождитесь данных матча.	Select both teams and the winner, then wait for match data.
Выберите локальный адрес…	Select a local address…
Выберите победителя	Select the winner
Выберите турнир.	Select a tournament.
Глобальные горячие клавиши	Global hotkeys
Глобальные горячие клавиши выключены.	Global hotkeys are off.
Горячая клавиша занята; используйте кнопку.	Shortcut in use; use the button.
Горячая клавиша сохранена.	Hotkey saved.
Горячие клавиши недоступны.	Hotkeys unavailable.
Графика для эфира	Broadcast graphics
Графика наблюдателя	Observer graphics
Графика недоступна.	Graphics unavailable.
Данные матча	Match data
Действует до	Valid until
Добавить команду	Add team
Достигнут лимит матчей турнира.	Tournament match limit reached.
Доступна версия	Version available
Закройте игру и проверьте файл Panorama перед заменой.	Close the game and check the Panorama file before replacing it.
Заменить пакет «	Replace package “
Записать результат	Record result
Запуск Deadlock	Launch Deadlock
Запуск отменён.	Launch canceled.
Запускаем установщик…	Starting installer…
Запустить	Start
Запустить с текущим пакетом	Launch with current package
Здоровье и выносливость над способностями	Health and stamina above abilities
Игровой ник	In-game name
Игровой пакет отличается от установленных пакетов HUD Manager.	The installed game package differs from the HUD Manager packages.
Игрок уже есть в команде или достигнут лимит игроков.	Player already on the team or player limit reached.
Изм.	Edit
Инструкция по настройке на новом ПК	New PC setup guide
Инструкция по первому запуску HUD Manager	HUD Manager first-launch guide
Используйте букву, цифру или F1–F24. Esc — отмена.	Use a letter, digit or F1–F24. Esc cancels.
Исходники HUD ·	HUD source ·
Ищу трансляцию матча	Looking for the match broadcast
Карточка выбранного игрока	Selected player card
Код DSM	DSM code
Код подключения	Connection code
Код подключения с компьютера Main	Connection code from primary computer
Команда запуска передана Steam.	Launch command sent to Steam.
Команда с таким названием уже есть или достигнут лимит команд.	A team with this name exists or the team limit was reached.
Команды и составы	Teams and rosters
Конфигурация выпуска недоступна.	Release configuration unavailable.
Копировать URL	Copy URL
Локальный IPv4	Local IPv4
Можно сохранить копию и применить выбранный режим HUD или запустить игру с текущим пакетом.	Back up the existing package and apply the selected HUD mode, or launch the game with the existing package.
На втором ПК откройте скопированный URL ·	Open the copied URL on the second PC ·
Нажмите и введите новое сочетание клавиш	Click and press a new keyboard shortcut
Нажмите сочетание клавиш с Ctrl, Alt, Shift или Win. Esc — отмена.	Press a shortcut with Ctrl, Alt, Shift or Win. Esc cancels.
Название нового турнира	New tournament name
Назначено	Assigned
Назначить горячую клавишу	Assign hotkey
Назначить горячую клавишу:	Assign hotkey:
Настройки ·	Settings ·
Начать передачу	Start sharing
Не удалось восстановить сочетания.	Could not restore shortcuts.
Не удалось запустить синхронизацию. Проверьте адрес, порт и код Main.	Could not start sync. Check the primary address, port and code.
Не удалось импортировать HUD.	Could not import HUD.
Не удалось назначить клавишу.	Could not assign hotkey.
Не удалось открыть локальные метки миникарты.	Could not show local minimap markers.
Не удалось открыть оверлей.	Could not open overlay.
Не удалось открыть предпросмотр. Скопируйте URL.	Could not open the preview. Copy its URL.
Не удалось открыть редактор.	Could not open editor.
Не удалось подготовить данные синхронизации.	Could not prepare synchronization data.
Не удалось применить изменения.	Could not apply changes.
Не удалось сохранить шаблон.	Could not save template.
Не удалось удалить HUD.	Could not remove HUD.
Неверное подтверждение записи результата.	Invalid result acknowledgement.
Неверный формат данных синхронизации.	Invalid sync data format.
Недопустимое значение данных синхронизации.	Invalid sync value.
Недопустимые данные синхронизации.	Invalid sync data.
Недопустимый ключ данных синхронизации.	Invalid sync key.
Недопустимый объём данных синхронизации.	Invalid sync data size.
Неизвестная графика.	Unknown graphic.
Неизвестное действие.	Unknown action.
Некорректная база турнира.	Invalid tournament database.
Некорректная длительность матча.	Invalid match duration.
Некорректная дата сохранения матча.	Invalid match save date.
Некорректная статистика игрока.	Invalid player stats.
Некорректная статистика матча.	Invalid match stats.
Некорректная сторона матча.	Invalid match side.
Некорректное время матча.	Invalid match time.
Некорректное название команды Main.	Invalid team name from primary.
Некорректное название турнира Main.	Invalid tournament name from primary.
Некорректные команды Main.	Invalid teams from primary.
Некорректные составы или матчи турнира.	Invalid tournament rosters or matches.
Некорректный ID игрока.	Invalid player ID.
Некорректный ID команды.	Invalid team ID.
Некорректный ID турнира, команды или записи.	Invalid tournament, team or record ID.
Некорректный Steam Account ID.	Invalid Steam Account ID.
Некорректный игрок матча.	Invalid match player.
Некорректный ответ Main.	Invalid primary response.
Некорректный показатель матча.	Invalid match metric.
Сохранённое сопоставление игрока не совпадает с данными матча.	The saved player mapping does not match the match data.
Сопоставьте игроков сохранённого матча. Активный состав изменён.	Map the players of the saved match. The active roster has changed.
Новый игрок в архиве	New archived player
Не получены Steam ID игроков. Сопоставьте игроков только для этого матча.	Player Steam IDs are unavailable. Assign players for this match only.
Некорректное сопоставление состава.	Invalid roster mapping.
Состав изменился. Подтвердите сопоставление игроков заново.	Roster changed. Confirm the player mapping again.
Нельзя изменить подтверждённый сетевой результат.	A confirmed network result cannot be changed.
Сопоставление игроков матча	Match player mapping
Новый игрок без Steam ID	New player without Steam ID
Подтвердить состав	Confirm roster
Переходы не нужны. Будут выбраны указанные команды.	No transfers needed. The selected teams will be used.
Повторная запись результата	Retry result recording
Теперь повторите сохранение результата в списке несохранённых матчей.	Retry the result in the list of unsaved matches.
Некорректный результат матча.	Invalid match result.
Некорректный состав команды.	Invalid team roster.
Некорректный счёт серии Main.	Invalid series score from primary.
Необязательно: Steam Account ID / SteamID64	Optional: Steam Account ID / SteamID64
Неполный ответ Main.	Incomplete primary response.
Несовместимая версия синхронизации.	Incompatible sync version.
Нет активного турнира	No active tournament
Нет активного турнира. История игроков не отображается.	No active tournament. Player history is hidden.
Нет героя игрока	No hero selected
Нет данных матча.	No match data.
Нет данных текущего матча	No current match data
Нет действительного ID матча.	No valid match ID.
Нет подтверждённого ID текущего матча.	No confirmed current match ID.
Нет полного состава двух сторон текущего матча.	The current match does not have two complete rosters.
Нет состава обеих сторон матча.	Rosters for both sides are required.
Нужен локальный IPv4-адрес, не общий адрес сети или Интернет.	Enter a local IPv4 address, not a network or Internet address.
Игровой HUD / Эфир	In-game HUD / Broadcast
Нажмите Num 0–9 с включённым Num Lock или F1–F12 без модификаторов. Esc — отмена.	Press Num 0–9 with Num Lock on or F1–F12 without modifiers. Esc cancels.
В Deadlock переключает игровой HUD и эфирный вид. Изменения действуют со следующего запуска игры.	Switch between the in-game HUD and the broadcast HUD in Deadlock. Changes apply on the next game launch.
Клавиша игрового HUD сохранена. Изменения действуют со следующего запуска игры.	In-game HUD key saved. Changes apply on the next game launch.
Некорректная клавиша игрового HUD.	Invalid in-game HUD key.
Обновить графику	Refresh graphics
Обновить графику · Alt+R	Refresh graphics · Alt+R
Обновления	Updates
Один игрок присутствует в матче дважды.	A player appears twice in the match.
Ожидаю турнир Main	Waiting for the primary tournament
Ответ Main неполный.	Incomplete primary response.
Отдельный код записи DSM	Separate DSM write code
Откройте предпросмотр в браузере ·	Open preview in browser ·
Открыть живой предпросмотр	Open live preview
Открыть или скопировать URL с актуальными данными	Open or copy the live data URL
Ошибка запуска:	Launch error:
Пакет Panorama	Panorama package
Подтвердить и сохранить результат	Confirm and save result
Подтвердить, что матч #	Confirm that match #
Подтверждённый результат DSM сохранён в турнире.	Confirmed DSM result saved in the tournament.
Показать / скрыть покупки в HUD	Show / hide purchases in HUD
Показывает статистику игроков из матчей выбранного турнира.	Shows player statistics from the selected tournament's matches.
Полноэкранная статистика команд	Full-screen team statistics
Обзор команд	Team overview
Мегасводка турнира	Tournament overview
Режим мегасводки	Tournament overview mode
Секунд на слайд	Seconds per slide
Плавное появление и скрытие	Fade in and out
Длительность анимации, мс	Transition duration, ms
Недопустимая длительность анимации.	Invalid transition duration.
Единая сводка	Unified overview
Карусель	Carousel
Экспорт JSON / CSV	Export JSON / CSV
Все данные	All data
Выбранный турнир	Selected tournament
Текущий матч	Current match
Сохранить JSON	Save JSON
Сохранить CSV	Save CSV
Копировать URL JSON	Copy JSON URL
Копировать URL CSV	Copy CSV URL
Сохранить экспорт	Save export
URL экспорта скопирован.	Export URL copied.
Экспорт сохранён.	Export saved.
Уменьшить	Decrease
Увеличить	Increase
Получены данные игроков ·	Player data received ·
Поля карточки игрока	Player card fields
Помощь	Help
Помощь по первому запуску HUD Manager	HUD Manager first-launch help
Помощь — первый запуск HUD Manager	Help — HUD Manager first launch
Порт LAN	LAN port
Предыдущий пакет сохранён:	Previous package saved:
Применять скорость при запуске Deadlock	Apply speed when launching Deadlock
Проверьте значение	Check value
Проверьте цвет	Check color
Проверяем обновления…	Checking for updates…
Проверяем размер и контрольную сумму…	Verifying size and checksum…
Пропущены повреждённые HUD:	Damaged HUDs skipped:
Разрешить запись результатов из DSM	Allow DSM to record match results
Результат текущего матча	Current match result
Результаты турнира	Tournament results
Роль	Role
С последнего обновления ·	Since last update ·
Сапфировые	Sapphire
Сбросить горячие клавиши	Reset hotkeys
Свободная камера наблюдателя	Spectator free camera
Сводка боя	Fight recap
Сервер HUD недоступен.	HUD server unavailable.
Сервер не подтвердил отвязку.	Server did not confirm unlinking.
Сетевой доступ недоступен.	Network access unavailable.
Синхронизация выключена.	Sync is off.
Синхронизация выключена. Выберите роль и запустите вручную.	Sync is off. Select a role and start it manually.
Синхронизация наблюдателей по LAN	Observer LAN synchronization
Скачивание установщика	Downloading installer
Скопировать запрос скорости	Copy speed query
Скопировать команду скорости	Copy speed command
Скорость меняет перемещение свободной камеры. Отдельная настройка сглаживания полёта для наблюдателя на публичном сервере не подтверждена.	This setting changes free-camera movement speed. A separate spectator flight-smoothing control on public servers has not been confirmed.
Скорость полёта	Flight speed
Слишком большой объём данных синхронизации.	Sync data too large.
Слишком большой результат матча.	Match result too large.
Слишком сложные данные синхронизации.	Sync data too complex.
Сначала отправьте ранее подтверждённый результат.	Send the previously confirmed result first.
Создать турнир	Create tournament
Сохраните результат после окончания матча, пока данные ещё доступны. Запись учитывается только в выбранном турнире. Для каждого ID — одна запись.	Save the result after the match while its data is still available. It counts only toward the selected tournament. Each match ID can be recorded once.
Сохранить копию и применить режим	Back up and apply mode
Сохранён «	Saved “
Сочетание занято. Выберите другое.	Shortcut in use. Choose another.
Статистика героев	Hero statistics
Статистика турнира	Tournament statistics
Копировать ID	Copy ID
Эфир · быстрые действия	Broadcast · quick actions
Выбрать команды	Choose teams
Загрузить сводку DSM…	Load DSM summary…
Оверлеи и JSON	Overlays and JSON
Настроить HUD	Configure HUD
Синхронизация LAN	LAN sync
Наблюдатель	Observer
Дополнительные настройки наблюдателя…	Advanced observer settings…
Активный HUD: {name}	Active HUD: {name}
Турнир: {name}	Tournament: {name}
Panorama: ожидание данных	Panorama: waiting for data
Panorama: отключена	Panorama: disabled
Автономно	Standalone
Наблюдатель: {role} · JSON: {status}	Observer: {role} · JSON: {status}
доступен	available
локально	local only
История и обслуживание турнира…	Tournament history and maintenance…
Создание турнира…	Create tournament…
Шаблоны, редактор и обслуживание…	Templates, editor and maintenance…
Настройки графики и горячих клавиш…	Graphics and hotkey settings…
Импортированный состав	Imported roster
Ручная регистрация / игровой состав	Manual registration / game roster
Очистить историю матчей…	Clear match history…
Очистить результаты турнира…	Clear tournament results…
Убрать старые матчи из истории и экспорта? Текущий матч, команды и составы сохранятся. Будет создана резервная копия.	Hide old matches from history and exports? The current match, teams and rosters will be kept. A backup will be created.
Убрать все сыгранные матчи этого турнира? Команды, составы и логотипы сохранятся. Будет создана резервная копия.	Clear completed results for this tournament? Teams, rosters and logos will be kept. A backup will be created.
Результаты очищены. Резервная копия: {path}	Results cleared. Backup: {path}
Победы в турнире	Tournament wins
Матчей в турнире	Tournament matches
Средний урон в турнире	Average tournament damage
Статистика текущего турнира	Current tournament statistics
Статистика турнира недоступна.	Tournament statistics unavailable.
Сыгранные матчи	Played matches
Таблица матча	Match scoreboard
Таблица недоступна.	Table unavailable.
Такой Steam Account ID уже зарегистрирован в турнире.	This Steam Account ID is already registered in the tournament.
Только доверенная локальная сеть: данные и код передаются без шифрования.	Use a trusted LAN: data and connection codes are sent without encryption.
Трансляция SourceTV	SourceTV broadcast
Требуется явное подтверждение результата.	Explicit confirmation of the result is required.
Турнир, команды или ID матча изменились на Main. Обновите контекст.	The tournament, teams or match ID changed on the primary computer. Refresh the context.
Турниры	Tournaments
Удалить «	Delete “
Укажите локальный IPv4-адрес.	Enter a local IPv4 address.
Укажите название или ник (1–120 символов).	Enter a name or nickname (1–120 characters).
Укажите уникальный игровой ник и эфирный ник до	Enter a unique in-game and broadcast name of up to
Установлен «	Installed “
Читать данные из Deadlock (Panorama)	Read Deadlock data (Panorama)
Шаблон сохранён ·	Template saved ·
Это сочетание назначено другой графике.	This shortcut is assigned to another graphic.
Этот код записи уже использован для другого результата.	This write code was already used for a different result.
Этот матч уже записан в турнире.	This match is already recorded in the tournament.
Янтарные	Amber
завершён и его результат верен?	has finished and the result is correct?
команд ·	teams ·
матчей	matches
не найден в команде	not found on the team
с	s
символов.	characters.
сохранён в турнире.	saved in the tournament.
у блока.	in the block."""

_HUD_LAYOUT_ROWS = """Название левой команды	Left team name
Название правой команды	Right team name
Цвет левой команды	Left team color
Цвет правой команды	Right team color
Оформление	Appearance
Команды и счёт — вся панель	Teams and score — entire panel
Названия команд	Team names
Души команд	Team souls
Убийства команд	Team kills
Заряды Rejuvenator команд	Team Rejuvenator charges
Формат и счёт серии BO	Best-of format and series score
Размер всех ников, %	All player name sizes, %
Размеры текста	Text sizes
Размер ников в составах, %	Roster nickname size, %
Размер ника выбранного игрока, %	Selected player nickname size, %
Размер названий команд, %	Team name size, %
Размер логотипов команд, %	Team logo size, %
Составы команд	Team rosters
Составы — весь блок	Rosters — entire section
Здоровье игроков	Player health
K / D / A игроков	Player K / D / A
Души игроков	Player souls
Ультимейты игроков	Player ultimates
Значки Rejuvenator игроков	Player Rejuvenator icons
Выбранный игрок — все блоки	Observed player — all sections
Выбранный игрок	Observed player
Карточка героя	Hero card
Портрет героя	Hero portrait
Ник выбранного игрока	Observed player name
Название героя	Hero name
Уровень героя	Hero level
Здоровье героя	Hero health
Регенерация здоровья	Health regeneration
Выносливость	Stamina
Души героя	Hero souls
Инвентарь	Inventory
Активные предметы	Active items
Щиты героя	Hero shields
Щиты и состояния героя	Hero shields and status
Цели карты — весь блок	Map objectives — entire section
Цели карты и события	Map objectives and events
Время до мид-босса	Time until Mid Boss
Время и состояние рифта	Rift time and status
Команда, забравшая босса / Rejuvenator	Team that claimed the boss / Rejuvenator
Предупреждение о рифте	Rift warning
Рифт появится через	Rift appears in
Здоровье и объекты	Health and objectives
Секции полосы HP героя	Hero HP segments
Градиент полосы HP героя	Hero HP gradient
Полоски HP объектов	Objective HP bars
Секции полос HP объектов	Objective HP segments
Градиент полос HP объектов	Objective HP gradient
DMG и DPS по героям	Hero damage and DPS
Цифры попаданий по героям	Hero hit numbers
Центр экрана	Screen center
Прицел игры	Game crosshair
Цифры урона в игре	In-game damage numbers
Сохраните настройки и перезапустите Deadlock из менеджера в режиме «HUD и JSON».	Save your settings and restart Deadlock from the manager in HUD and JSON mode.
Вся статистика турнира · единый источник	Tournament statistics · unified source
Итоговая статистика · JSON / CSV	Final statistics · JSON / CSV
Вся статистика турнира	All tournament statistics
Поменять цвета команд HUD	Swap HUD team colors
Меняет только цвета левой и правой команды; составы, счёт и статистика не меняются.	Swap only the left and right team colors; rosters, score and stats stay unchanged.
Цвета команд HUD поменяны; составы и счёт сохранены.	HUD team colors swapped; rosters and score preserved.
Архив сырых снимков	Raw snapshot archive
Эфир · каждые 5 сек	Broadcast · every 5 sec
Расширенный · каждые 2 сек	Extended · every 2 sec
Отладочный · все кадры	Debug · every frame
Финальная сводка матча	Match final summary
Текущий матч · постоянная ссылка	Current match · permanent link
Только финалы по Match ID	Final results by Match ID only
Ожидание финалов по Match ID…	Waiting for Match ID finals…
Финалы сохранены.	Final results saved.
Дополнительные HUD Manager	Additional HUD Managers
По одному LAN URL на строку	One LAN URL per line
Только завершённые матчи из официальных данных по Match ID. HUD не требуется.	Completed games from official data by Match ID only. No HUD required.
Финалы по Match ID	Final results by Match ID
Match ID через пробел или с новой строки	Match IDs separated by spaces or newlines
Декодеры SourceTV (0 — только API)	SourceTV decoders (0 — API only)
Список ID не ограничен. Количество одновременных декодеров выбирает оператор; API проверяет финалы с паузами.	No limit on the ID list. The operator sets concurrent decoders; final API checks are rate-limited.
Живые игроки · постоянная ссылка HUD	Live players · permanent HUD link
HUD {slot} · постоянная ссылка	HUD {slot} · permanent link
Match ID {match} · финал	Match ID {match} · final
HUD: {sources} · Матчи: {matches}	HUD: {sources} · Matches: {matches}
Резервный	Standby
Различие данных	Data discrepancy
Финалы по Match ID · декодеры {count}/{maximum}	Match ID finals · decoders {count}/{maximum}
Ожидание финала	Waiting for final
Собирается через HUD	Collected via HUD
Сохранено	Saved
Локальная запись защищена	Local record protected
Для нескольких HUD вставьте локальные URL JSON целиком, по одному на строку.	For multiple HUDs paste full local JSON URLs, one per line.
Для параллельного сбора нужна локальная база DSM.	Parallel collection requires the local DSM database.
Укажите хотя бы один Match ID.	Enter at least one Match ID.
Финальная сводка матча · игроки	Match final summary · players
Финальная сводка матча · команды	Match final summary · teams
Итог сезона · топ-12 и рекорды	Season totals · top 12 and records
Тип выгрузки	Export type
Завершённый матч	Completed match
Все сезоны	All seasons
Без сезона	No season
Выберите источник итоговой статистики.	Select a final statistics source.
Единый JSON или CSV для выбранного режима. Только завершённые матчи. LAN-URL обновляется из базы автоматически.	One JSON or CSV for the selected mode. Completed matches only. The LAN URL refreshes from the database automatically.
Копировать LAN URL JSON	Copy LAN JSON URL
Копировать LAN URL CSV	Copy LAN CSV URL
Одна таблица: матчи, игроки, команды, герои, лидеры и рекорды. LAN-URL обновляется из базы автоматически.	One table: matches, players, teams, heroes, leaders and records. The LAN URL refreshes from the database automatically.
Уведомления о боссе / Rejuvenator	Boss / Rejuvenator notifications
Лента событий матча	Match event feed
Уведомления о покупке	Purchase notifications
История покупок	Purchase history
Плашка 1	Banner 1
Плашка 2	Banner 2
Настраиваемые плашки	Custom banners
Плашка 1 — подпись	Banner 1 — caption
Плашка 2 — подпись	Banner 2 — caption
Плашка 1 — путь Panorama	Banner 1 — Panorama path
Плашка 2 — путь Panorama	Banner 2 — Panorama path
Прогноз победы	Win probability
Цели карты	Map objectives
Состояние строений	Structure status
Захват каждой сферы	Orb captures
Стоимость предметов по категориям	Item value by category
Показывать составы команд	Show team rosters
Показывать выбранного героя	Show observed hero
Показывать уведомления о покупке	Show purchase notifications
Показывать порядок покупок	Show purchase order
Показывать ленту событий	Show event feed"""

CATALOG = dict(line.split('\t', 1) for block in (_ROWS, _HUD_ROWS, _POV_ROWS, _STAT_ROWS, _TOURNAMENT_ROWS, _OBSERVER_ROWS, _HUD_LAYOUT_ROWS)
               for line in block.splitlines())
TEMPLATES = {
    'Матч #{id}: восстановите исторический состав. Активные команды и текущий состав не изменятся.': 'Match #{id}: recover the historical roster. Active teams and current lineups will not change.',
    'Матч #{id}: Steam ID части игроков недоступны. Выберите существующую регистрацию или нового игрока. Сопоставление действует только в этом матче и не изменяет предыдущую историю.': 'Match #{id}: Steam IDs are unavailable for some players. Choose an existing registration or a new player. This mapping applies only to this match and does not change prior history.',
    'Использовать исправленные составы и сохранённые данные матча #{id}? Победившая сторона и исходная резервная запись останутся неизменными.': 'Use corrected rosters and saved data for match #{id}? The winning side and original recovery record will remain unchanged.',
    'Сопоставлено игроков для этого матча: {count}.': 'Players mapped for this match: {count}.',
    'Некорректный показатель матча {match_id}: {field}.': 'Invalid metric in match {match_id}: {field}.',
    'Финальных снимков: {count}': 'Final snapshots: {count}',
    'Новые матчи: {name}': 'New matches: {name}',
    'Матч {match_id}': 'Match {match_id}',
    'ID матча {match_id}': 'Match ID {match_id}',
    'ID матча —': 'Match ID —',
    'Ошибка запуска: {error}': 'Launch error: {error}',
    'Ошибка запуска: Steam не найден. Установите или откройте Steam и повторите запуск.': 'Launch error: Steam was not found. Install or open Steam and try launching again.',
    'Ошибка запуска: Установка Deadlock не найдена в библиотеках Steam.': 'Launch error: Deadlock was not found in the Steam libraries.',
    'Ошибка запуска: Запуск Deadlock через менеджер доступен в Windows.': 'Launch error: Launching Deadlock through the manager is available on Windows.',
    'Ошибка запуска: Не удалось проверить, запущен ли Deadlock.': 'Launch error: Could not check whether Deadlock is running.',
    'Ошибка запуска: Deadlock уже запущен. Закройте игру перед новым запуском.': 'Launch error: Deadlock is already running. Close the game before launching it again.',
    'Версия {version}': 'Version {version}',
    'Доступна версия {version}. Скачать и установить её?': 'Version {version} is available. Download and install it?',
    'Скачать и установить версию {version}?': 'Download and install version {version}?',
    'Ищу трансляцию матча {match_id}…': 'Looking for match {match_id} broadcast…',
    'С последнего обновления · {seconds} с': 'Since last update · {seconds} s',
    'Получены данные игроков · {count}': 'Player data received · {count}',
    'Матч {match_id} · Получены данные игроков · {count}': 'Match {match_id} · Player data received · {count}',
    'Таблица недоступна. {error}': 'Table unavailable. {error}',
    'История героев недоступна. {error}': 'Hero history unavailable. {error}',
    'Сетевой доступ недоступен. {error}': 'Network access unavailable. {error}',
    'Сервер HUD недоступен. {error}': 'HUD server unavailable. {error}',
    'Не удалось получить обновление. {error}': 'Could not obtain update. {error}',
    'Не удалось запустить установщик. {error}': 'Could not start installer. {error}',
    'Не удалось импортировать HUD. {error}': 'Could not import HUD. {error}',
    'Не удалось открыть редактор. {error}': 'Could not open editor. {error}',
    'Не удалось открыть оверлей. {error}': 'Could not open overlay. {error}',
    'Не удалось удалить HUD. {error}': 'Could not delete HUD. {error}',
    'Не удалось сохранить шаблон. {error}': 'Could not save template. {error}',
    'Не удалось открыть локальные метки миникарты. {error}': 'Could not open local minimap markers. {error}',
    'Конфигурация выпуска недоступна. {error}': 'Release configuration unavailable. {error}',
    'На втором ПК откройте скопированный URL · {address}': 'Open the copied URL on the other PC · {address}',
    'Откройте предпросмотр в браузере · {url}': 'Open the preview in a browser · {url}',
    'Настройки · {name}': 'Settings · {name}',
    'Удалить «{name}» из библиотеки менеджера?': 'Delete “{name}” from the manager library?',
    'Установлен «{name}»': 'Installed “{name}”',
    'Сохранён «{name}»': 'Saved “{name}”',
    'Шаблон сохранён · {path}': 'Template saved · {path}',
    'Полей · {count}': 'Fields · {count}',
    'MVP (предварительно) · {name}': 'Provisional MVP · {name}',
    'MVP матча · {name}': 'Match MVP · {name}',
    'Матч {match}': 'Match {match}',
    'Не удалось записать файл: {error}': 'Could not write the file: {error}',
    'Не удалось обновить историю: {error}': 'Could not update history: {error}',
    'Показано {shown} из {total}': 'Showing {shown} of {total}',
    'Профиль «{profile}» · {layout}': 'Profile “{profile}” · {layout}',
    'Текущий матч без ID · {clock}': 'Current match has no ID · {clock}',
    'Удалить профиль «{profile}»?': 'Delete the “{profile}” profile?',
    'Матчей: {matches} · Игроков: {players}': 'Matches: {matches} · Players: {players}',
    'DSM ответил HTTP {status}. Смените интерфейс и откройте доступ снова.': 'DSM returned HTTP {status}. Change the interface and enable access again.',
    'Источник матча недоступен ({code}). {hint}': 'Match source unavailable ({code}). {hint}',
    'Установлен «{name}» · {version}': 'Installed “{name}” · {version}',
    'Пропущены повреждённые HUD: {details}': 'Skipped damaged HUD packages: {details}',
    'Укажите уникальный игровой ник и эфирный ник до {count} символов.': 'Enter a unique in-game nickname and a broadcast nickname up to {count} characters.',
    'Сервер не подтвердил отвязку. {details}': 'The server did not confirm unlinking. {details}',
    'Действует до {date}': 'Valid until {date}',
    'Активация {title}': 'Activate {title}',
    'Лицензия до {date}': 'License valid until {date}',
    'Укажите количество дней от 1 до {count}.': 'Enter a number of days from 1 to {count}.',
    'Задержка по данным SourceTV · {seconds} с': 'SourceTV reported delay · {seconds} s',
    'Отставание от последнего тика SourceTV · {seconds} с': 'Delay since the latest SourceTV tick · {seconds} s',
    'Не удалось применить изменения. {error}': 'Could not apply changes. {error}',
    'Заменить пакет «{name}»?': 'Replace package “{name}”?',
    'Исходники HUD · {name}': 'HUD source · {name}',
    'Проверьте значение {setting} у блока.': "Check the block's {setting} value.",
    'Проверьте цвет {setting} у блока.': "Check the block's {setting} color.",
    '{filename} превышает допустимый размер.': '{filename} exceeds the size limit.',
    'Не удалось прочитать {filename}.': 'Could not read {filename}.',
    '{filename} должен содержать объект JSON.': '{filename} must contain a JSON object.',
    'Некорректное поле {key}.': 'Invalid field {key}.',
    'Некорректное описание поля {key}.': 'Invalid description for field {key}.',
    'Недопустимый файл в ZIP: {name}.': 'Invalid ZIP entry: {name}.',
    'Позиции {first} и {second}: одинаковое название для vMix.': 'Positions {first} and {second} use the same vMix title.',
    'Матч {match_id} · ожидаем позиции 12 игроков.': 'Match {match_id} · waiting for 12 player positions.',
    'Матч {match_id} · 12 игроков. Порядок портретов Panorama слева направо.': 'Match {match_id} · 12 players. Panorama portraits ordered left to right.',
    'Матч {match_id} · 12 игроков. Порядок SourceTV рассчитан по командам и линиям. Внутри линии он может отличаться от HUD.': 'Match {match_id} · 12 players. SourceTV order is based on teams and lanes. Within a lane, it may differ from the HUD.',
    'Ожидаем Match ID · 12 игроков. Порядок портретов Panorama слева направо.': 'Waiting for match ID · 12 players. Panorama portraits ordered left to right.',
    'Ожидаем Match ID · 12 игроков. Порядок SourceTV рассчитан по командам и линиям. Внутри линии он может отличаться от HUD.': 'Waiting for match ID · 12 players. SourceTV order is based on teams and lanes. Within a lane, it may differ from the HUD.',
    'API Companion недоступен. Проверьте настройки сети. {error}': 'Companion API is unavailable. Check the network settings. {error}',
    'Откройте «Ники игроков → Сопоставить игроков». Нет привязок: {names}': 'Open Player nicknames → Map players. Missing mappings: {names}',
    'Новых камер: {count}. {details}': 'New cameras: {count}. {details}',
    'Вебки до матча: {count}/{total}. {details}': 'Pre-match cameras: {count}/{total}. {details}',
    'vMix подтвердил 24/24 входа. Камеры и заглушки: {count}/12. {details}': 'vMix verified 24/24 inputs. Cameras and placeholders: {count}/12. {details}',
    'Не удалось получить список входов vMix ({error}).': 'Could not retrieve the vMix input list ({error}).',
    'Позиция {position}. Выберите оригинал и его виртуальную копию.': 'Position {position}. Select the original and its virtual copy.',
    'Один вход выбран для позиций {first} и {second}.': 'The same input is selected for positions {first} and {second}.',
    'Оригинал для позиции {position}': 'Original input for position {position}',
    'Виртуальный вход для позиции {position}': 'Virtual input for position {position}',
    'Устройство захвата для позиции {position}': 'Capture device for position {position}',
    'Вход vMix для позиции {position}': 'vMix input for position {position}',
    'Вход vMix для гостя {name}': 'vMix input for guest {name}',
    'Гость для входа {number}': 'Guest for input {number}',
    'Видимых гостей · {count}': 'Visible guests · {count}',
    'Без имени · {stream}': 'Unnamed · {stream}',
    'Недоступна турнирная таблица (HTTP {status}).': 'Tournament spreadsheet unavailable (HTTP {status}).',
    'Поля «{name}» нет во входах vMix {inputs}.': 'The “{name}” field is missing from vMix inputs {inputs}.',
    'Титры {count}/{total}. {details}': 'Titles {count}/{total}. {details}',
    'Ошибка записи титра во вход {input} ({error}).': 'Could not write the title in input {input} ({error}).',
    'Ожидаемый текст не подтверждён во входе {input}.': 'The expected text was not confirmed for input {input}.',
    'Позиция {position}: выбранный вход захвата исчез. Обновите назначение.': 'Position {position}: the selected capture input disappeared. Refresh its assignment.',
    'Позиция {position}: для игрока без камеры выберите пару с оригиналом Web Browser.': 'Position {position}: for a player without a camera, select a pair with an original Web Browser input.',
    'Позиция {position}: выберите «Задать вручную», если оригинал стоит под другим номером.': 'Position {position}: choose Set manually if the original has a different number.',
    'Позиция {position}: укажите оригинал и его виртуальную копию в составе матча.': 'Position {position}: choose the original and its virtual copy in the roster.',
    'Позиция {position}: проверьте виртуальную копию и повторяющиеся входы.': 'Position {position}: check the virtual copy and any duplicate inputs.',
    'Позиция {position}: оригинал должен быть входом устройства захвата.': 'Position {position}: the original must be a capture device input.',
    'Позиция {position}: оригинал должен быть входом Web Browser.': 'Position {position}: the original must be a Web Browser input.',
    'Позиция {position}: вход Replay не является виртуальной копией.': 'Position {position}: the Replay input is not a virtual copy.',
    'Позиция {position}: источник копии в XML не совпадает с оригиналом.': "Position {position}: the copy's source in XML differs from the original.",
    'Позиция {position}: подтвердите в vMix, от какого оригинала создана копия.': 'Position {position}: verify the source of the copy in vMix.',
    'Позиция {position}: порядок или названия камер изменились. Повторите синхронизацию.': 'Position {position}: the camera order or names have changed. Sync again.',
    'Не удалось получить XML vMix ({error}).': 'Could not retrieve vMix XML ({error}).',
    'Не удалось прочитать входы vMix ({error}).': 'Could not read vMix inputs ({error}).',
    'Не удалось прочитать титры vMix ({error}).': 'Could not read vMix titles ({error}).',
    'vMix не подтвердил {action} ({error}). Повторите синхронизацию.': 'vMix did not confirm {action} ({error}). Sync again.',
    'Виртуальная копия № {number}: {details}': 'Virtual copy #{number}: {details}',
    'Готово: {count}. Пропущено: {skipped}. Ошибок: {errors}.': 'Done: {count}. Skipped: {skipped}. Errors: {errors}.',
    'Отправка отменена. Готово: {count}. Пропущено: {skipped}. Ошибок: {errors}.': 'Sending canceled. Done: {count}. Skipped: {skipped}. Errors: {errors}.',
    'Входы заняты: {inputs}. Для передачи управления примените назначения вручную.': 'Inputs in use: {inputs}. Apply assignments manually to transfer control.',
    'Этими входами управляет {name}. Остановить это управление и записать камеры из комнаты? Текущий выбор Program сохранится, изображение изменённых входов обновится.': 'These inputs are controlled by {name}. Release that control and apply the room cameras? The current Program selection is preserved and the changed inputs will update.',
    'Panorama передала игроков: {count}. Ожидаем 12 различимых позиций портретов.': 'Panorama reported {count} players. Waiting for 12 distinct portrait positions.',
    'Закройте Deadlock и запустите скачанный установщик:\n{path}': 'Close Deadlock and run the downloaded installer:\n{path}',
    'HUD Manager недоступен. Проверьте адрес и доступ по сети. Повторяем подключение.': 'HUD Manager is unavailable. Check the address and network access. Retrying.',
    'Чтение SourceTV прервано. Повтор через {seconds} с.': 'SourceTV reading interrupted. Retrying in {seconds} s.',
    'Поток SourceTV закрыт. Повтор через {seconds} с.': 'SourceTV stream closed. Retrying in {seconds} s.',
}
TEMPLATES.update({
    'Не удалось сохранить экспорт: {error}': 'Could not save export: {error}',
    'Уменьшить · {name}': 'Decrease · {name}',
    'Увеличить · {name}': 'Increase · {name}',
    'Живой предпросмотр: {title}': 'Live preview: {title}',
    'Игровой HUD / Эфир · {key}': 'In-game HUD / Broadcast · {key}',
    'Назначить горячую клавишу: {name}': 'Assign hotkey: {name}',
    'Матч #{id} сохранён в турнире.': 'Match #{id} saved in the tournament.',
    '{name} · {teams} команд · {matches} матчей': '{name} · {teams} teams · {matches} matches',
    'Подтвердить, что матч #{id} завершён и его результат верен?': 'Confirm that match #{id} has ended and its result is correct?',
    'Slave подключён к Main · версия данных {revision}': 'Secondary connected to primary · data version {revision}',
    'Main работает: {address}. Передайте код Slave.': 'Primary running: {address}. Share the code with the secondary computer.',
})
TEMPLATES['Убрать команду «{name}» из активного состава? Сыгранные матчи сохранятся.'] = 'Remove team “{name}” from the active roster? Played matches will be kept.'
TEMPLATES['Убрать игрока «{name}» из активного состава? Сыгранные матчи сохранятся.'] = 'Remove player “{name}” from the active roster? Played matches will be kept.'
TEMPLATES['Новые игроки из матча: {count}.'] = 'New players imported from the match: {count}.'
TEMPLATES['ID матча {match_id} · {clock}'] = 'Match ID {match_id} · {clock}'
TEMPLATES['Размер ника: {percent}%'] = 'Nickname size: {percent}%'
CATALOG.update({
    'Добавить игроков из текущего матча': 'Add players from the current match',
    'Создаёт недостающие команды и добавляет текущие составы по сторонам. Выбранные команды сохраняются, если их составы совпадают.': 'Creates missing teams and imports the current rosters by side. Selected teams are kept if their rosters match.',
    'Переименовать команду': 'Rename team',
    'Восстановите удалённую команду, повторно добавив её с прежним названием.': 'Restore a removed team by adding it again with its previous name.',
    'Восстановите удалённого игрока, повторно добавив его с прежним ником и Steam ID.': 'Restore a removed player by adding them again with their previous nickname and Steam ID.',
    'Логотип до 512 × 512; большие изображения уменьшаются с сохранением пропорций.': 'Logo up to 512 × 512; larger images are resized with their aspect ratio preserved.',
    'Удалить команду': 'Remove team',
    'Удалить игрока': 'Remove player',
    'Игрок или команда находится в архиве. Добавьте вручную для восстановления.': 'A player or team is archived. Add them manually to restore.',
    'Новое название команды': 'New team name',
    'Логотип выбранной команды': 'Selected team logo',
    'Загрузить / заменить логотип': 'Upload / replace logo',
    'Убрать логотип': 'Remove logo',
    'Изменить эфирный ник игрока': 'Edit player broadcast nickname',
    'Размер ника игрока': 'Player nickname size',
    'Размер ника, %': 'Nickname size, %',
    'Масштаб только выбранного игрока в верхней панели и карточке наблюдения. 100% — как в настройках HUD.':
        'Scale only this player in the roster and observed-player card. 100% uses HUD settings.',
    'Размер ника должен быть от 60 до 150%.': 'Nickname size must be between 60 and 150%.',
    'Игровой ник и Steam ID остаются без изменений. Пустой эфирный ник возвращает исходное имя.': 'The game name and Steam ID stay unchanged. An empty broadcast nickname restores the original name.',
    'Эфирный ник (пусто — исходный игровой ник)': 'Broadcast nickname (empty restores the game name)',
    'Логотип команды': 'Team logo',
    'Изображения (*.png *.jpg *.jpeg *.webp *.bmp)': 'Images (*.png *.jpg *.jpeg *.webp *.bmp)',
    'Файл логотипа больше 8 МБ.': 'Logo file is larger than 8 MB.',
    'Выберите изображение PNG, JPEG, WEBP или BMP.': 'Select a PNG, JPEG, WEBP or BMP image.',
    'Размер изображения логотипа должен быть не больше 4096 × 4096.': 'The logo image must not exceed 4096 × 4096.',
    'Не удалось открыть логотип команды.': 'Could not open the team logo.',
    'Не удалось подготовить компактный логотип команды.': 'Could not prepare a compact team logo.',
    'Некорректный логотип команды.': 'Invalid team logo.',
    'Достигнут общий лимит логотипов турнира.': 'Tournament logo storage limit reached.',
    'Противоречивые Steam ID игрока.': 'Conflicting Steam IDs for a player.',
    'Неоднозначный ник игрока. Укажите Steam ID.': 'Ambiguous player nickname. Specify a Steam ID.',
    'Неоднозначный ник игрока. Укажите команды и Steam ID.': 'Ambiguous player nickname. Specify teams and Steam IDs.',
    'Игроки текущей стороны зарегистрированы в разных командах.': 'Players on the current side are registered with different teams.',
    'Выберите игрока команды.': 'Select a player in the team.',
    'Эфирный ник не должен быть длиннее 80 символов.': 'The broadcast nickname must not exceed 80 characters.',
    'Некорректные игровые ники игрока.': 'Invalid game nicknames for the player.',
    'Подтвердить переходы игроков': 'Confirm player transfers',
    'Выберите команды текущего матча. Переносятся только совпавшие Steam ID. Старые матчи, результаты и эфирные ники сохраняются; архивные игроки текущего состава восстанавливаются.':
        'Choose the current match teams. Only matching Steam IDs are transferred. Previous matches, results and broadcast nicknames are preserved; matching archived players are restored.',
    'Перенести игроков': 'Transfer players',
    'Выберите две действующие команды для текущих сторон.': 'Select two active teams for the current sides.',
    'Для перехода игроков дождитесь подтверждённых Steam ID обеих сторон.': 'Wait for confirmed Steam IDs on both sides before transferring players.',
    'Состав изменился. Подтвердите переходы игроков заново.': 'The roster changed. Confirm player transfers again.',
    'Сначала восстановите несохранённый результат матча со старым составом.': 'Recover the unsaved match result with its previous roster first.',
    'Достигнут лимит истории переходов игрока.': 'Player transfer history limit reached.',
    'Некорректная история переходов игрока.': 'Invalid player transfer history.',
    'Нет подтверждённых переходов между выбранными командами.': 'No confirmed transfers between the selected teams.',
    'Импорт отменён. Составы не изменены.': 'Import cancelled. Rosters were not changed.',
    'Достигнут лимит игровых ников игрока.': 'Player game nickname limit reached.',
    'Выберите две разные команды.': 'Select two different teams.',
})
CATALOG.update({
    'Резервная история матчей…': 'Match backup history…',
    'Резервная история матчей': 'Match backup history',
    'Резервная копия хранится локально без автоудаления. История не подменяет текущий матч.': 'The local backup is retained without automatic deletion. The archive does not replace the live match.',
    'Последние данные': 'Last recorded data',
    'Матч завершён, победитель неизвестен': 'Finished, winner unknown',
    'Не подтверждён': 'Unconfirmed',
    'Обновить историю': 'Refresh history',
    'Сохранить матч в JSON…': 'Export match as JSON…',
    'Сохранить матч в CSV…': 'Export match as CSV…',
    'Промежуточные снимки HUD…': 'Intermediate HUD snapshots…',
    'Промежуточных снимков: {count}': 'Intermediate snapshots: {count}',
    'Снимки, отправленные оператором во время матча. Не подтверждают победителя.': 'Snapshots sent by the operator during a match. They do not confirm a winner.',
    'Возобновить автоматическое сохранение': 'Resume automatic recording',
    'Нет подтверждённых данных текущего матча.': 'No verified current match data.',
    'Матч ещё идёт. Дождитесь подтверждённого завершения игры.': 'The match is still in progress. Wait for a confirmed game end.',
    'Можно возобновить только ошибочный автоматический финал текущего матча.': 'Only an erroneous automatic final of the current match can be resumed.',
    'Отправить промежуточный результат в Stat Manager': 'Send intermediate result to Stat Manager',
    'Не удалось сохранить промежуточный результат: {error}': 'Could not save intermediate result: {error}',
    'Снимок сохранён. Stat Manager получит его при подключении по LAN.': 'Snapshot saved. Stat Manager will receive it when connected via LAN.',
    'Этот снимок уже сохранён для Stat Manager.': 'This snapshot is already saved for Stat Manager.',
    'Нет данных текущего незавершённого матча.': 'No current unfinished match data.',
    'Экспорт финала матча для Stat Manager…': 'Export final match for Stat Manager…',
    'Импорт финала матча из файла…': 'Import final match from file…',
    'Выберите завершённый матч и сохраните один JSON-файл для Stat Manager. Только подтверждённые игрой финалы.':
        'Choose an ended match and save one JSON file for Stat Manager. Only game-confirmed finals are available.',
    'Доступно только после подтверждённого игрой завершения матча. Результаты турнира не меняются.':
        'Available only after the game confirms the match has ended. Tournament results are not changed.',
    'Нет завершённых матчей, подтверждённых игрой. Нажмите «Обновить историю».':
        'No game-confirmed ended matches. Choose Refresh history.',
    'Файл финала сохранён. В Stat Manager выберите «Импорт финала матча из файла…».':
        'Final match file saved. In Stat Manager, choose Import final match from file…',
    'Игра ещё не подтвердила завершение этого матча.': 'The game has not confirmed that this match has ended.',
    'Некорректный файл финала матча.': 'Invalid final match file.',
    'Слишком большой пакет финальных матчей.': 'Final match data is too large.',
    'Некорректный пакет финальных матчей.': 'Invalid final match data.',
    'Некорректная запись финального матча.': 'Invalid final match record.',
    'Некорректный состав финального матча.': 'Invalid final match roster.',
    'Некорректный курсор финальных матчей.': 'Invalid final match cursor.',
    'Финал проверен. Для сохранения нажмите «Импортировать».':
        'Final match checked. Choose Import to save it.',
    'Этот финальный снимок уже сохранён. Дубликат не добавлен.':
        'This final snapshot is already saved. No duplicate was added.',
    'Финальный снимок с таким ID уже содержит другие данные. Сохранённый снимок не изменён.':
        'A final snapshot with this ID has different data. The saved snapshot was not changed.',
    'Финал матча сохранён. Откройте «История» → «HUD» → «Финальные снимки HUD…».':
        'Final match saved. Open History → HUD → Final HUD snapshots…',
    'Открыть папку базы': 'Open database folder',
    'Матч не найден.': 'Match not found.',
    'Резервная копия матча сохранена.': 'Match backup exported.',
    'Не удалось открыть папку.': 'Could not open the folder.',
})
TEMPLATES['Не удалось сохранить резервную историю: {error}'] = 'Could not save the match backup: {error}'
TEMPLATES['Матч #{match_id} · {clock} · {date}'] = 'Match #{match_id} · {clock} · {date}'
CATALOG.update({
    'Восстановить данные матча': 'Recover match data',
    'Вернуться к текущему матчу': 'Return to live match',
    'Повторить сохранение': 'Retry save',
    'Удалить выбранный матч': 'Delete selected match',
    'Нет несохранённых результатов': 'No unsaved results',
    'Не удалось сохранить результат': 'Could not save result',
    'ID матча (пусто — последний сохранённый)': 'Match ID (blank — latest saved)',
    'Сохранённые данные матча не найдены.': 'Saved match data not found.',
    'Запись доступна только на Main.': 'Saving is available on Main only.',
    'Некорректный ID резервной записи.': 'Invalid recovery record ID.',
    'Слишком большой снимок результата.': 'Result snapshot is too large.',
    'Некорректный снимок результата.': 'Invalid result snapshot.',
    'Этот матч был удалён из турнира.': 'This match was deleted from the tournament.',
    'Матч не найден в турнире.': 'Match not found in the tournament.',
    'Результат DSM не сохранён. Проверьте несохранённые результаты.': 'DSM result not saved. Check unsaved results.',
})
TEMPLATES.update({
    'Восстановленный матч #{match_id} · {clock}': 'Recovered match #{match_id} · {clock}',
    'Снимок для повторной записи: {path}': 'Snapshot for retry: {path}',
    'Удалить матч #{id} из турнира? Статистика будет пересчитана, резервные данные сохранятся.':
        'Delete match #{id} from the tournament? Statistics will be recalculated; backup data will be kept.',
    'Матч #{id} удалён из турнира.': 'Match #{id} deleted from the tournament.',
})
CATALOG.update({
    'Добавить по Steam ID': 'Add by Steam ID',
    'Ник не нужен: игрок определяется по Steam ID, актуальный ник обновляется из матча.':
        'No nickname required: the Steam ID identifies the player, and the current nickname updates from the match.',
    'Ник не нужен: загружается из текущего матча или публичного профиля Steam.':
        'No nickname required: it is loaded from the current match or public Steam profile.',
    'Загружаю ник Steam…': 'Loading Steam nickname…',
    'Игрок добавлен: {name}.': 'Player added: {name}.',
    'Ник Steam недоступен. ID сохранён; ник может обновиться из матча.':
        'Steam nickname unavailable. The ID is saved; the nickname can update from a match.',
    'Укажите Steam Account ID или SteamID64.': 'Enter a Steam Account ID or SteamID64.',
    'Не получены Steam ID игроков. Дождитесь данных матча и повторите импорт.':
        'Player Steam IDs are unavailable. Wait for match data and try the import again.',
})
CATALOG.update({
    'Цвета миникарты': 'Minimap colors',
    'Штатные цвета игры': 'Native game colors',
    'Цвета HUD (метки)': 'HUD colors (markers)',
    'Палитра меток применяется при запуске Deadlock через менеджер. Линии в игре остаются штатными. Отдельная миникарта OBS использует текущие цвета HUD для распознанных линий в режиме «Цвета HUD».':
        'The marker palette applies when you launch Deadlock from the manager. In-game rails retain their native colors. In HUD colors mode the separate OBS minimap uses the current HUD palette for recognized rails.',
})
CATALOG.update({
    'Ручной JSON': 'Manual JSON',
    'Таблицы оверлеев': 'Overlay tables',
    'Профили и ссылки': 'Profiles and links',
    'Сетевые ссылки': 'Network links',
    'Оверлеи HUD': 'HUD overlays',
})
CATALOG.update({
    'Выберите оверлей или введите собственный JSON.': 'Choose an overlay or enter your own JSON.',
    'Набор JSON': 'JSON source',
    'Загрузить данные HUD': 'Load HUD data',
    'Пустой шаблон': 'Empty template',
    'Формат JSON': 'JSON format',
    'Форматировать JSON': 'Format JSON',
    'Опубликовать JSON': 'Publish JSON',
    'Редактор JSON': 'JSON editor',
    'URL опубликованного JSON': 'Published JSON URL',
    'URL появится после публикации и открытия LAN-доступа': 'The URL appears after publishing and enabling LAN access',
    'Настроить LAN': 'Set up LAN',
    'Оверлей': 'Overlay',
    'Все отдельными CSV…': 'All as separate CSV files…',
    'Редактируйте JSON вручную или загрузите текущие данные HUD. Черновики сохраняются отдельно; сеть получает только опубликованный JSON.': 'Edit JSON manually or load current HUD data. Drafts are stored separately; only published JSON is served.',
    'Черновик восстановлен.': 'Draft restored.',
    'Пустой шаблон. Загрузите текущие данные или заполните его вручную.': 'Empty template. Load current data or fill it in manually.',
    'Черновик изменён. В сети остаётся последний опубликованный JSON.': 'Draft changed. The last published JSON remains online.',
    'Черновик изменён. Нажмите «Опубликовать JSON».': 'Draft changed. Choose Publish JSON.',
    'Данные этого оверлея ещё не получены. Используйте пустой шаблон или подключите HUD.': 'No data received for this overlay yet. Use an empty template or connect to HUD.',
    'JSON проверен и отформатирован.': 'JSON validated and formatted.',
    'JSON опубликован. Ссылка готова.': 'JSON published. The link is ready.',
    'JSON подготовлен. Откройте LAN-доступ для получения ссылки.': 'JSON prepared. Enable LAN access to get the link.',
    'Сохраните текущие данные HUD в таблицу CSV. Один общий файл или отдельный файл для каждого доступного оверлея.': 'Save current HUD data in a CSV table. One combined file or separate files for each available overlay.',
    'Выбрать папку': 'Select folder',
    'Все оверлеи (Alt+1–7)': 'All overlays (Alt+1–7)',
    'Не удалось сохранить черновик JSON на диск.': 'Could not save the JSON draft to disk.',
    'Текущие данные загружены. Можно редактировать и публиковать.': 'Current data loaded. Ready to edit and publish.',
    'Свободный JSON': 'Custom JSON',
    'Многострочный JSON': 'Multi-line JSON',
    'JSON в одну строку': 'Single-line JSON',
    'Доступно': 'Available',
    'Нет источника': 'No source',
    'Строки CSV': 'CSV rows',
})
TEMPLATES.update({
    'Доступно оверлеев: {available} из {total}.': 'Overlays available: {available} of {total}.',
    'Файл сохранён: {path}': 'File saved: {path}',
    'Таблицы сохранены: {path}': 'Tables saved: {path}',
    'Некорректный JSON: {error}': 'Invalid JSON: {error}',
    'Шаблон готов. Ожидаем данные HUD.': 'Template ready. Waiting for HUD data.',
    'Загружены данные оверлеев: {available} из {total}.': 'Loaded overlay data: {available} of {total}.',
    'Не удалось опубликовать JSON: {error}': 'Could not publish JSON: {error}',
})
CATALOG.update({
    'Сегодня': 'Today',
    'Последние 7 дней': 'Last 7 days',
    'Последние 30 дней': 'Last 30 days',
    'Свой период': 'Custom period',
    'Игрок: ник, Steam Account ID или SteamID64': 'Player: nickname, Steam Account ID or SteamID64',
    'Доп. фильтры': 'More filters',
    'Выбрать дату': 'Choose date',
    'Поиск в таблице: Match ID, имя, команда': 'Search table: Match ID, name, team',
    'Поиск в таблице': 'Search table',
    'Поиск только в таблицах. Экспорт использует фильтры истории.': 'Search displayed tables only. Export uses history filters.',
    'Открыть матч': 'Open match',
    'Матчи по этим фильтрам не найдены. Сбросьте фильтры.': 'No matches found. Reset the filters.',
    'Состав по текущим фильтрам истории': 'Roster under current history filters',
})
TEMPLATES.update({
    'Команд: {teams}': 'Teams: {teams}',
})
CATALOG.update({'Незавершённые': 'Incomplete', 'Ср.': 'Avg.'})
CATALOG.update({
    'DSM ответил HTTP 403: адрес сервера не совпадает. Скопируйте актуальный URL из LAN-выдачи.': 'DSM returned HTTP 403: server address mismatch. Copy the current URL from LAN export.',
    'DSM ответил HTTP 403: клиент вне разрешённой локальной сети. Проверьте сетевой интерфейс.': 'DSM returned HTTP 403: client outside the permitted LAN. Check the network interface.',
    'DSM ответил HTTP 403: ключ доступа отсутствует или неверен. Скопируйте ссылку целиком.': 'DSM returned HTTP 403: missing or invalid access key. Copy the complete link.',
})
TEMPLATES.update({
    'Добавлено игроков: {count}. Составы: {left} — {right}.': 'Players added: {count}. Rosters: {left} — {right}.',
    'Перенесено игроков: {moved}. Добавлено или восстановлено: {count}. Составы: {left} — {right}.':
        'Players transferred: {moved}. Added or restored: {count}. Rosters: {left} — {right}.',
    'Составы уже зарегистрированы: {left} — {right}. Данные проверены.': 'Rosters already registered: {left} — {right}. Data verified.',
    'Восстановить состав из архива': 'Restore archived roster',
    'В текущем матче найдены архивные игроки или команды. Восстановить только совпавшие регистрации и добавить новых игроков? История и эфирные ники сохранятся.':
        'Archived players or teams were found in the current match. Restore matching registrations and add new players? History and broadcast nicknames will be preserved.',
    'Импорт отменён. Архивные записи не изменены.': 'Import cancelled. Archived registrations are unchanged.',
    'Матч или турнир изменился. Повторите импорт.': 'The match or tournament changed. Retry the import.',
    'Восстановлены составы: {left} — {right}. Добавлено или восстановлено игроков: {count}.':
        'Rosters restored: {left} — {right}. Players added or restored: {count}.',
})
CATALOG.update({
    'Копировать': 'Copy',
    'Обновить код': 'Update code',
    'Код подключения: чтение HUD для Slave. Код DSM: запись результатов турнира. Оба сохраняются; «Обновить код» аннулирует старый код. Перед обновлением отключите соответствующий доступ.':
        'Connection code: HUD read access for the secondary observer. DSM code: tournament result submission. Both are saved; Update code invalidates the old code. Disable the corresponding access before updating.',
    'Не удалось сохранить код подключения.': 'Could not save the connection code.',
    'Код обновлён. Старый код больше не действует.': 'Code updated. The old code is no longer valid.',
    'Код DSM недействителен. Обновите код.': 'DSM code is invalid. Update the code.',
    '6 цифр с компьютера Main': '6 digits from the primary computer',
    '6 цифр для DSM': '6 digits for DSM',
    'Код подключения: чтение HUD и координация камер Slave. Код DSM: запись результатов турнира. Оба кода содержат 6 цифр и сохраняются; «Обновить код» аннулирует старый код. Перед обновлением отключите соответствующий доступ.':
        'Connection code: read HUD and coordinate secondary cameras. DSM code: tournament result submission. Both are six digits and are saved; Update code invalidates the old code. Disable the corresponding access before updating.',
    'Старые коды заменены на шестизначные. Переподключите Slave и DSM с новыми кодами.':
        'Old codes were replaced with six-digit codes. Reconnect the secondary observer and DSM using the new codes.',
    'Введите новый шестизначный код с компьютера Main.': 'Enter the new six-digit code from the primary computer.',
    'Введите шестизначный код подключения Main.': 'Enter the six-digit primary connection code.',
    'Введите отдельный шестизначный код DSM.': 'Enter the separate six-digit DSM code.',
    'Введите порт и шестизначный код DSM.': 'Enter the port and six-digit DSM code.',
    'Старый код DSM заменён. Скопируйте новый шестизначный код из Main.':
        'The old DSM code has been replaced. Copy the new six-digit code from the primary computer.',
    'Слишком много неверных кодов. Повторите через минуту.': 'Too many incorrect codes. Try again in one minute.',

    'Ключ статистики HUD → DSM (чтение JSON)': 'HUD → DSM statistics key (read JSON)',
    'Ключ создаётся при первом открытии доступа.': 'The key is created the first time access is opened.',
    'Перед обновлением отключите соответствующий доступ.': 'Disable the corresponding access before updating.',
    'Показать код': 'Show code',
    'Запись результатов в Main': 'Submit results to Main',
    'Настроить код DSM…': 'Configure DSM code…',
    'Код DSM берётся в HUD Manager → Синхронизация наблюдателей по LAN. Это код записи результатов, не ключ выдачи JSON.':
        'Get the DSM code in HUD Manager → Observer LAN synchronization. This is the result submission code, not the JSON export key.',
    'Ключ выдачи DSM (чтение JSON)': 'DSM export key (read JSON)',
    'Для vMix и CharacterWorks скопируйте полный URL — отдельный код не нужен. Для другого ПК выберите IPv4 локальной сети, не Loopback.':
        'For vMix and CharacterWorks, copy the complete URL; no separate code is needed. For another PC, choose a LAN IPv4 address instead of Loopback.',
    'Обновить ссылки доступа': 'Refresh access links',
    'Прежние URL перестанут работать. Сначала закройте LAN-доступ.':
        'Existing URLs will stop working. Close LAN access first.',
    'Все прежние URL перестанут работать. Обновить ссылки и заменить их во внешних программах?':
        'All existing URLs will stop working. Refresh the links and replace them in external applications?',
    'Ссылки доступа обновлены. Откройте LAN-доступ и скопируйте новые URL.':
        'Access links refreshed. Open LAN access and copy the new URLs.',
    'Готовые ссылки для графики': 'Ready-to-use graphics links',
    'Игроки · JSON для vMix': 'Players · JSON for vMix',
    'Фиксированная таблица игроков для vMix и другой графики.':
        'Fixed player table for vMix and other graphics applications.',
    'Активный профиль · JSON': 'Active profile · JSON',
    'Активный профиль · CSV': 'Active profile · CSV',
    'Таблица JSON с колонками, псевдонимами и раскладкой активного профиля.':
        'JSON table with columns, aliases and layout of the active profile.',
    'Таблица CSV с колонками, псевдонимами и раскладкой активного профиля.':
        'CSV table with columns, aliases and layout of the active profile.',
    'Откройте LAN-доступ для получения URL': 'Open LAN access to get the URL',
    'Скопируйте URL целиком. Ссылки дают доступ только к чтению данных; не публикуйте их вне доверенной локальной сети.':
        'Copy the complete URL. Links are read-only; do not share them outside your trusted LAN.',
    'Профили': 'Profiles',

})
CATALOG.update({
    'Управление базой': 'Database management',
    'База данных': 'Database',
    'Игроки матча': 'Match players',
    'Составы': 'Rosters',
    'Неопознанные наблюдения': 'Unidentified observations',
    'Тип записей': 'Record type',
    'Имя / название': 'Name',
    'Игроков в составе': 'Roster size',
    'Сопоставленная запись': 'Matched record',
    'Доступ': 'Access',
    'Можно изменять': 'Editable',
    'Можно удалить': 'Deletable',
    'Только чтение': 'Read-only',
    'Неизвестен': 'Unknown',
    'Неизвестно (пусто)': 'Unknown (blank)',
    'Введите неотрицательное число: {field}': 'Enter a non-negative number: {field}',
    'Введите название или имя.': 'Enter a name.',
    'Введите Steam Account ID или SteamID64.': 'Enter a Steam Account ID or SteamID64.',
    'Изменить запись': 'Edit record',
    'Изменить запись…': 'Edit record…',
    'Удалить запись…': 'Delete record…',
    'Удалить запись?': 'Delete record?',
    'Удалить: {record}?': 'Delete: {record}?',
    'Перед изменением автоматически создаётся резервная копия.': 'A backup is created automatically before changes.',
    'Подтвердите результат незавершённого матча во вкладке «История».': 'Confirm an incomplete match in History.',
    'Подтверждённый Steam ID нельзя заменить.': 'A confirmed Steam ID cannot be replaced.',
    'Показатели матча': 'Match statistics',
    'Аккаунты состава': 'Roster accounts',
    'Один Steam Account ID или SteamID64 в строке': 'One Steam Account ID or SteamID64 per line',
    'Локальные записи базы: выберите тип данных, найдите строку, затем измените или удалите её.': 'Local database records: choose a record type, find a row, then edit or delete it.',
    'Поиск по ID, имени, команде…': 'Search by ID, name, team…',
    'Записей: {visible} из {total}': 'Records: {visible} of {total}',
    'По вашему запросу ничего не найдено.': 'No records match your search.',
    'Выберите запись в таблице.': 'Select a record in the table.',
    'История недоступна. Изменения отключены.': 'History unavailable. Editing is disabled.',
    'Запись больше недоступна. Обновите список.': 'This record is no longer available. Refresh the list.',
    'Изменения сохранены. Резервная копия: {path}': 'Changes saved. Backup: {path}',
    'Изменения сохранены.': 'Changes saved.',
    'Открыть папку резервных копий': 'Open backup folder',
    'Папка резервных копий: {path}': 'Backup folder: {path}',
    'Эта запись доступна только для чтения.': 'This record is read-only.',
    'Матч и его локальные показатели будут удалены и не восстановятся при повторном получении данных. Исходный финальный снимок HUD и другие матчи сохранятся.':
        'The match and its local statistics will be deleted and will not be restored by later data intake. The original HUD final snapshot and other matches are preserved.',
    'Будут удалены показатели этого игрока только в выбранном матче.': 'Only this player’s statistics in the selected match will be deleted.',
    'Турнир и его составы будут удалены. Матчи сохранятся без назначения турниру.': 'The tournament and its rosters will be deleted. Matches will remain without a tournament assignment.',
    'Команда и её состав будут удалены. Матчи сохранятся, ссылки на эту команду будут сняты.': 'The team and its roster will be deleted. Matches are kept, but links to this team are removed.',
    'Будет удалена только привязка аккаунта к составу команды.': 'Only the account’s team roster membership will be deleted.',
    'Данные получены из HUD Gold. Измените их в исходном HUD и повторите импорт.': 'These records came from HUD Gold. Edit them in the original HUD and import again.',
    'Результат отправлен или ожидает отправки в Main. Измените его в исходном HUD.': 'The result has been submitted or is queued for Main. Edit it in the original HUD.',
    'Локальная правка DSM. Отправленный результат и подтверждение Main не изменяются; повторной отправки не будет.': 'Local DSM correction. The submitted result and Main receipt remain unchanged; it will not be resubmitted.',
    'Архив исходного наблюдения. Для изменения используйте подтверждённую запись матча.': 'Original archived observation. Use the confirmed match record to make corrections.',
    'Матч ещё не завершён. Подтвердите результат после окончания.': 'This match is not finished. Confirm the result after it ends.',
    'Неизвестный раздел базы данных.': 'Unknown database record type.',
    'Введите непустое название или имя.': 'Enter a non-empty name.',
    'Показатель должен быть неотрицательным числом или пустым.': 'The statistic must be non-negative or blank.',
    'Подтвердите изменение базы данных.': 'Confirm the database change.',
    'Нарушена целостность базы данных; изменения отменены.': 'Database integrity check failed; changes cancelled.',
    'Не удалось проверить резервную копию.': 'Could not verify the backup.',
    'Не удалось создать резервную копию. Изменения отменены.': 'Could not create the backup. Changes cancelled.',
    'Выберите корректного победителя.': 'Choose a valid winner.',
    'Игрок не найден в этом матче.': 'Player not found in this match.',
    'Некорректный ID героя.': 'Invalid hero ID.',
    'Неизвестный показатель игрока.': 'Unknown player statistic.',
    'Введите корректный Steam Account ID или SteamID64.': 'Enter a valid Steam Account ID or SteamID64.',
    'Подтверждённый Steam ID нельзя заменить другим аккаунтом.': 'A confirmed Steam ID cannot be replaced by another account.',
    'Этот Steam-аккаунт уже присутствует в данном матче.': 'This Steam account already appears in this match.',
    'Последнего игрока нельзя убрать отдельно. Удалите весь матч.': 'The last player cannot be removed individually. Delete the match instead.',
    'Турнир с таким названием уже существует.': 'A tournament with this name already exists.',
    'Команда не найдена в этом турнире.': 'Team not found in this tournament.',
    'Steam-аккаунт уже зарегистрирован в другой команде турнира.': 'The Steam account belongs to another team in this tournament.',
    'Команда с таким названием уже существует.': 'A team with this name already exists.',
})
CATALOG.update({
    'Скрыт локально': 'Hidden locally',
    'Матч скрыт из локальной статистики.': 'This match is hidden from local statistics.',
    'Скрыть': 'Hide',
    'Восстановить': 'Restore',
    'Можно скрыть': 'Can hide',
    'Скрыть из статистики…': 'Hide from statistics…',
    'Восстановить в статистике…': 'Restore to statistics…',
    'Восстановить матч?': 'Restore match?',
    'Вернуть матч {record} в статистику и экспорт?': 'Restore match {record} to statistics and export?',
    'Исходные данные Gold снова будут видны в локальных отчётах.': 'Original Gold data will be visible in local reports again.',
    'Скрыть матч?': 'Hide match?',
    'Скрыть матч {record} из локальной статистики и экспорта?': 'Hide match {record} from local statistics and export?',
    'Исходный HUD Gold и архив не изменятся. Повторный импорт не вернёт матч в отчёты.':
        'Original HUD Gold data and archive are unchanged. Re-import will not restore this match to reports.',
    'Gold сохранён · новые: {new} · существующие: {existing} · локально пропущено: {skipped}':
        'Gold saved · new: {new} · existing: {existing} · skipped locally: {skipped}',
    'Локальные решения сохранены · пропущено матчей: {count}': 'Local decisions preserved · matches skipped: {count}',
})
CATALOG.update({
    'Конфликт Gold · открыть подключение': 'Gold conflict · open connection',
    'Записи': 'Records',
    'Импорт': 'Import',
    'Запись в файл': 'File output',
    'Настройка турниров…': 'Tournament setup…',
    'Настроить запись результатов в Main…': 'Configure results submission to Main…',
})
CATALOG.update({
    'Локально исправлено': 'Corrected locally',
    'Локальная правка HUD': 'Local HUD correction',
    'Локальная правка DSM. Исходные данные HUD Gold не изменяются и не перезаписывают эту правку.':
        'Local DSM correction. Original HUD Gold data is preserved and will not overwrite this correction.',
    'Локальная статистика матча снова будет видна в отчётах. Исходные данные Gold сохранятся.':
        'Local match statistics will be visible in reports again. Original Gold data is preserved.',
    'Исходные данные HUD Gold сохранятся.': 'Original HUD Gold data is preserved.',
    'Изменения коснутся только локальной статистики DSM. Исходные данные HUD Gold сохранятся.':
        'Corrections affect only local DSM statistics. Original HUD Gold data is preserved.',
})
CATALOG.update({
    'Добавить готовый блок…': 'Add ready data block…',
    'Добавить готовый блок JSON': 'Add ready JSON block',
    'Соберите JSON из готовых блоков или отредактируйте вручную. В сети остаётся только опубликованный документ.':
        'Build JSON from ready data blocks or edit it manually. Only the published document is served.',
    'Выберите готовый блок или раскройте его до нужного поля. В черновик попадёт выбранное значение.':
        'Choose a ready block or expand it to the required field. The selected value will be added to the draft.',
    'Блок / поле': 'Block / field',
    'Готовые блоки данных': 'Ready data blocks',
    'Эфирные таблицы': 'Broadcast tables',
    'Локальная история': 'Local history',
    'Имя поля в вашем JSON': 'Field name in your JSON',
    'Предпросмотр блока': 'Block preview',
    'Добавить блок': 'Add block',
    'Текущие входящие данные': 'Current incoming data',
    'Готовые оверлеи (Alt+1–7)': 'Ready overlays (Alt+1–7)',
    'шаблон': 'template',
    'Введите имя поля для нового блока.': 'Enter a field name for the new block.',
    'Для добавления блока используйте JSON-объект или массив.': 'Use a JSON object or array to add a block.',
    'Блок добавлен. Для передачи в сеть нажмите «Опубликовать JSON».': 'Block added. Publish JSON to serve the new document.',
})
TEMPLATES.update({
    'Полей: {count}': 'Fields: {count}',
    'Элементов: {count}': 'Items: {count}',
    'Поле «{key}» уже существует. Выберите новое имя.': 'Field “{key}” already exists. Choose a new name.',
})
CATALOG.update({
    'Турнир · матчи': 'Tournament · matches',
    'Сводка дня…': 'Daily summary…',
    'Дата начала матчей (ГГГГ-ММ-ДД, местное время)': 'Match start date (YYYY-MM-DD, local time)',
    'Сводка дня сохранена · финалов: {count} · для HUD: {included} · проверить: {review}': 'Daily summary saved · finals: {count} · for HUD: {included} · review: {review}',
    'Дополнительно…': 'More…',
    'Турнир и этап': 'Tournament and stage',
    'Этап турнира': 'Tournament stage',
    'Квалификация': 'Qualification',
    'Основной этап': 'Main stage',
    'Четвертьфинал': 'Quarterfinal',
    'Полуфинал': 'Semifinal',
    'Финал': 'Final',
    'Поменять стороны команд': 'Swap team sides',
    'Например: Квалификация': 'e.g. Qualification',
    'Команды и составы…': 'Teams and rosters…',
    'Аналитика турнира': 'Tournament analytics',
    'Сохранить сводку для HUD Alt+2/3/7…': 'Save HUD Alt+2/3/7 history…',
    'Расширенные настройки подключения': 'Advanced connection settings',
    'Очередь матчей': 'Match queue',
    'Добавить Match ID…': 'Add Match IDs…',
    'Открыть сохранённые матчи': 'Open saved matches',
    'Сначала выберите турнир для новых матчей.': 'Select the tournament for new matches first.',
    'Вставьте Match ID новых матчей (пробел, запятая или новая строка).': 'Paste new Match IDs (spaces, commas or new lines).',
    'Новых Match ID нет.': 'No new match IDs.',
    'Проверьте список Match ID: допускаются только номера.': 'Check match IDs: numbers only.',
    'Ожидает финала — API ещё не подтвердил завершение. Это не ошибка и не доказательство, что матч сейчас идёт.': 'Waiting means the API has not confirmed completion yet. It is not an error or evidence of live play.',
    'Вставьте Match ID и нажмите «Подключить». Для финалов HUD не требуется.': 'Paste match IDs and click Connect. No HUD required for finals.',
    'Команды не сопоставлены': 'Teams not matched',
    'Финалы: {saved} из {total} · осталось {remaining}': 'Finals: {saved} of {total} · remaining {remaining}',
    'Сбор финалов по Match ID': 'Collect finals by Match ID',
    'Проверить: {count}': 'Review: {count}',
    'Декодеры: {count}': 'Decoders: {count}',
    'Состояние': 'Status',
    'Игроков': 'Players',
    'Победитель': 'Winner',
    'Очистить результаты…': 'Clear results…',
    'Очистить все результаты?': 'Clear all results?',
    'Убрать все сохранённые матчи из локальной статистики? Команды и составы сохранятся. Текущий матч не затрагивается. Перед изменением автоматически создаётся резервная копия.': 'Hide all saved matches from local statistics? Teams, rosters and current matches will be kept. A backup will be created first.',
    'Удалить локально…': 'Delete locally…',
    'Удалить локально?': 'Delete locally?',
    'Очистить результаты турнира?': 'Clear tournament results?',
    'Восстановить турнир?': 'Restore tournament?',
    'Турнир, составы и матчи будут убраны из локального DSM. Повторный импорт не восстановит их автоматически. HUD Main не изменится. Турнир можно восстановить.':
        'The tournament, rosters and matches will be removed from local DSM. Re-import will not restore them automatically. HUD Main will not change. The tournament can be restored.',
    'Команды и составы сохранятся. Новые матчи будут поступать как обычно. Старые не вернутся автоматически; их можно восстановить по отдельности. HUD Main не изменится.':
        'Teams and rosters will be preserved. New matches will arrive as usual. Old matches will not return automatically; you can restore them individually. HUD Main will not change.',
    'Турнир и его матчи снова появятся в DSM. Отдельно скрытые матчи останутся скрытыми.':
        'The tournament and its matches will reappear in DSM. Individually hidden matches will stay hidden.',
    'Матч с локальной правкой исчезнет из статистики и экспорта. Исходный HUD не изменится. Матч можно восстановить.':
        'The locally corrected match will be removed from statistics and export. The original HUD will not change. The match can be restored.',
    'Турнир удалён локально. Его можно восстановить.': 'Tournament deleted locally. It can be restored.',
    'Матч скрыт вместе с турниром. Сначала восстановите турнир.': 'Match hidden with its tournament. Restore the tournament first.',
    'Составы берутся из HUD Gold. Очистка и удаление действуют только в DSM.':
        'Rosters come from HUD Gold. Clearing and deletion affect DSM only.',
    'Результаты связаны с Main. Очистка и удаление действуют только в DSM.':
        'Results are linked to Main. Clearing and deletion affect DSM only.',
    'В турнире есть результат, ожидающий отправки в Main. Завершите синхронизацию.':
        'A tournament result is awaiting submission to Main. Complete synchronization first.',
    'Турнир нельзя удалить.': 'Tournament cannot be deleted.',
    'Нет результатов для очистки.': 'No results to clear.',
    'Турнир не удалён локально.': 'Tournament is not deleted locally.',
    'Сначала восстановите скрытые матчи или турнир.': 'Restore the hidden matches or tournament first.',
    'Все активные': 'All active',
    'Промежуточные': 'Intermediate',
    'Финальные': 'Final',
    'Удалённые': 'Deleted',
    'Промежуточный': 'Intermediate',
    'Идёт матч': 'Match in progress',
    'Финальный': 'Final',
    'Удалён': 'Deleted',
    'Игроки матча…': 'Match players…',
    'К матчам': 'Back to matches',
    'Победитель неизвестен': 'Unknown winner',
    'Промежуточный снимок — финал сохранится после окончания матча.':
        'Intermediate snapshot — the final will be saved after the match ends.',
    'Изменения только в DSM. HUD Main останется без изменений.':
        'Changes apply only to DSM. HUD Main is unchanged.',
    'Исправлено локально. HUD Main останется без изменений.':
        'Corrected locally. HUD Main is unchanged.',
    'Матч исчезнет из статистики и экспорта. HUD Main не изменится. Восстановление доступно в разделе «Удалённые».':
        'The match will be removed from statistics and export. HUD Main is unchanged. Restore it from Deleted.',
    'Запись восстановлена. Выберите «Все активные».': 'Record restored. Choose All active.',
    'Запись убрана. Восстановить её можно в фильтре «Удалённые».':
        'Record removed. Restore it using the Deleted filter.',
    'Матчи удалены из статистики. Восстановление: Матчи → Удалённые.':
        'Matches removed from statistics. Restore: Matches → Deleted.',
})
TEMPLATES.update({
    'Вернуть турнир {record} в локальную статистику?': 'Restore tournament {record} to local statistics?',
    'Убрать все текущие матчи турнира {record} из DSM?': 'Remove all current matches of tournament {record} from DSM?',
    'Удалить матч {record} из локальной базы DSM?': 'Delete match {record} from the local DSM database?',
})
CATALOG.update({
    'JSON обновлён. Используйте ту же ссылку.': 'JSON updated. Keep using the same URL.',
    'Автоматически обновлять блок из источника': 'Automatically refresh block from source',
    'Блок добавлен. JSON обновлён по прежней ссылке.': 'Block added. JSON updated at the same URL.',
    'Выше ↑': 'Move up ↑',
    'Готово': 'Done',
    'Выбрать данные…': 'Choose data…',
    'Наборы данных': 'Datasets',
    'Игроки, команды и герои': 'Players, teams and heroes',
    'Данные': 'Data',
    'Ниже ↓': 'Move down ↓',
    'Порядок блоков (сверху вниз)': 'Block order (top to bottom)',
    'Связанные данные обновлены. Ссылка не изменилась.': 'Linked data refreshed. The URL is unchanged.',
    'Источник связанного блока недоступен. Сохранено последнее значение.': 'Linked block source is unavailable. The last value is retained.',
    'Соберите JSON из готовых блоков. После первой публикации корректные изменения обновляют ту же ссылку автоматически.':
        'Build JSON from ready blocks. After publishing once, valid edits update the same URL automatically.',
    'Убрать блок': 'Remove block',
    'Черновик изменён. JSON проверяется…': 'Draft changed. Validating JSON…',
    '↻ В сети блок обновляется автоматически; черновик не меняется. Ручная правка отключает связь только этого блока.':
        '↻ Linked blocks update on the network without changing the draft. A manual edit unlinks only that block.',
})
TEMPLATES.update({
    'Некорректный JSON. В сети остаётся последний корректный документ: {error}':
        'Invalid JSON. The last valid document remains online: {error}',
})
CATALOG.update({
    'Автоматически получать турнир из HUD Manager': 'Automatically receive tournament from HUD Manager',
    'Турнир, команды и игроки берутся из HUD автоматически. Подтверждённые матчи сохраняются без дубликатов.':
        'Tournament, teams and players are received automatically from HUD. Confirmed matches are saved without duplicates.',
    'Некорректный контекст текущего турнира HUD.': 'Invalid current HUD tournament context.',
    'Контекст HUD не сопоставлен с локальным турниром.': 'HUD context is not linked to a local tournament.',
})
TEMPLATES.update({'Турнир HUD: {name}': 'HUD tournament: {name}'})
CATALOG.update(TEMPLATES)
_REVERSE_CATALOG = {translated: source for source, translated in reversed(CATALOG.items())}
_SOURCE_TEMPLATES = sorted(TEMPLATES.items(), key=lambda item: len(item[0]), reverse=True)
_TRANSLATED_TEMPLATES = sorted(TEMPLATES.items(), key=lambda item: len(item[1]), reverse=True)
_EDGE_SPACE = re.compile(r'^(\s*)(.*?\S)(\s*)$', re.DOTALL)


@lru_cache(maxsize=2048)
def _pattern(template):
    parts, names = [], []
    for literal, name, spec, conversion in Formatter().parse(template):
        parts.append(re.escape(literal))
        if name is not None:
            parts.append('(.*?)')
            names.append(name)
    return re.compile('^' + ''.join(parts) + '$', re.DOTALL), names


@lru_cache(maxsize=4096)
def source_text(text):
    """Recover a UI source for a reversible switch; never used on user inputs."""
    if text in CATALOG or not text:
        return text
    if text in _REVERSE_CATALOG:
        return _REVERSE_CATALOG[text]
    padded = _EDGE_SPACE.fullmatch(text)
    if padded and (padded[1] or padded[3]) and padded[2] in _REVERSE_CATALOG:
        return padded[1] + _REVERSE_CATALOG[padded[2]] + padded[3]
    for source, translated in _TRANSLATED_TEMPLATES:
        pattern, names = _pattern(translated)
        match = pattern.fullmatch(text)
        if match:
            return source.format(**dict(zip(names, match.groups())))
    return text


def tr(text, language='ru', **values):
    """Translate an exact UI phrase/template, keeping interpolation opaque."""
    if not isinstance(text, str):
        return text
    if language != 'en':
        return text.format(**values) if values else text
    translated = CATALOG.get(text)
    if translated is not None:
        return translated.format(**values) if values else translated
    if values:
        return text.format(**values)
    return _rendered_translation(text)


@lru_cache(maxsize=4096)
def _rendered_translation(text):
    padded = _EDGE_SPACE.fullmatch(text)
    if padded and (padded[1] or padded[3]) and padded[2] in CATALOG:
        return padded[1] + CATALOG[padded[2]] + padded[3]
    for source, translated in _SOURCE_TEMPLATES:
        pattern, names = _pattern(source)
        match = pattern.fullmatch(text)
        if match:
            return translated.format(**dict(zip(names, match.groups())))
    return text


CATALOG.update({
    'Папка базы данных': 'Database folder',
    'Папка БД…': 'Database folder…',
    'Резервная копия…': 'Backup…',
    'Резервная копия': 'Backup',
    'Создать архив БД…': 'Create database archive…',
    'Создать архив БД': 'Create database archive',
    'Восстановить из архива…': 'Restore from archive…',
    'Восстановить из архива': 'Restore from archive',
    'Отменить ожидающее восстановление': 'Cancel pending restore',
    'Выберите отдельную пустую папку для восстановления': 'Choose a separate empty restore folder',
    'Восстановление БД': 'Restore database',
    'После перезапуска будет подключена восстановленная база и её очередь Match ID. Текущая база останется нетронутой. Настройки источников и облачных выгрузок потребуется привязать заново. Продолжить?': 'The restored database and its Match ID queue will be used after restart. The current database will remain unchanged. Source assignments and cloud exports must be configured again. Continue?',
    'Архив восстановлен. Закройте и снова запустите DSM. Исходная база не изменена.': 'Archive restored. Close and restart DSM. The original database has not changed.',
    'Турниры источников…': 'Source tournaments…',
    'Турниры источников': 'Source tournaments',
    'Назначьте отдельный турнир и необязательный этап для каждого HUD. Без назначения используется общий выбор. При отдельных назначениях автоматический импорт турнирного контекста HUD отключён.': 'Assign a tournament and optional stage to each HUD. Unassigned sources use the shared selection. Separate assignments disable automatic import of HUD tournament context.',
    'Общий выбор': 'Shared selection',
    'Необязательно': 'Optional',
    'Другой турнир/этап у сохранённого матча': 'Saved match belongs to another tournament/stage',
    'Обработка архива БД…': 'Processing database archive…',
    'Ошибка архива БД': 'Database archive error',
    'База восстановлена. Перезапустите DSM.': 'Database restored. Restart DSM.',
    'Архив БД сохранён.': 'Database archive saved.',
    'Восстановление отменено. Файлы сохранены.': 'Restore cancelled. Files retained.',
    'Открыть папку БД': 'Open database folder',
    'После перезапуска': 'After restart',
    'Не удалось перенести базу; используется прежняя папка.': 'Database migration failed; the previous folder is still used.',
    'Закройте все окна этого менеджера и запустите его снова. База и резервные копии будут скопированы в новую папку. Исходные данные останутся на месте.': 'Close all windows of this manager and start it again. The database and backups will be copied to the new folder. The original data will be kept.',
    'Используется текущая папка.': 'The current folder is in use.',
})


CATALOG.update({
    'Команда с таким названием уже есть.': 'A team with this name already exists.',
    'Игрок уже есть в команде.': 'Player is already on the team.',
})


CATALOG.update({
    'Остановите текущий сбор, чтобы изменить турнир.': 'Stop the current collection to change the tournament.',
    'Для добавляемых Match ID используется выбранный турнир. Точный контекст HUD имеет приоритет.': 'New Match IDs use the selected tournament. Exact HUD context takes precedence.',
})


CATALOG.update({
    'Подключить Stat Manager по LAN…': 'Connect Stat Manager over LAN…',
    'Ссылка для HUD · автообновление…': 'HUD link · automatic updates…',
    'Откройте LAN-доступ, затем вернитесь к ссылке для HUD.': 'Open LAN access, then return to the HUD link.',
    'Выберите объём статистики для HUD.': 'Select the statistics scope for HUD.',
    'Сегодня': 'Today',
    'Ссылка HUD скопирована. Вставьте её в HUD Manager → Турниры → Подключить Stat Manager по LAN…': 'HUD link copied. Paste it in HUD Manager → Tournaments → Connect Stat Manager over LAN…',
    'Скопируйте ссылку целиком.': 'Copy the full link.',
    'Вставьте полную LAN-ссылку для HUD из Stat Manager.': 'Paste the complete LAN HUD link from Stat Manager.',
    'Скопируйте полную LAN-ссылку статистики из Stat Manager.': 'Copy the complete statistics LAN link from Stat Manager.',
    'Stat Manager не вернул сводку. Проверьте LAN-доступ и ссылку.': 'Stat Manager did not return history. Check LAN access and the link.',
    'Некорректный размер сводки DSM.': 'Invalid DSM history size.',
    'Неполная сводка DSM.': 'Incomplete DSM history.',
    'Нет связи со Stat Manager. Последняя сводка сохранена.': 'Stat Manager disconnected. Last history retained.',
    'Нет связи со Stat Manager.': 'Stat Manager disconnected.',
    'Подключение к Stat Manager…': 'Connecting to Stat Manager…',
    'Последняя сводка: {count} матчей': 'Last history: {count} matches',
    'Выберите тот же турнир в HUD.': 'Select the same tournament in HUD.',
    '{name} · {count} матчей · автообновление LAN': '{name} · {count} matches · LAN auto-update',
    '{name} · {count} матчей · только оверлеи': '{name} · {count} matches · overlays only',
})

CATALOG.update({
    'Обновить очередь': 'Refresh queue',
    'Пауза API': 'API cooldown',
    'Лимит API': 'API rate limit',
    'API недоступен': 'API unavailable',
    'Нет данных API': 'No API data',
    'Неполные данные': 'Incomplete data',
    'Нет связи': 'Connection unavailable',
    'Ошибка API': 'API error',
    'API HTTP {code} · повтор после {time}. Обновление очереди не отменяет паузу.': 'API HTTP {code} · retry after {time}. Refresh does not bypass cooldown.',
    'Очередь обновлена. Проверка начнётся после разрешённой паузы API.': 'Queue refreshed. Checks resume after the API cooldown.',
    'Очередь обновлена из базы. Для запросов API нажмите «Подключить».': 'Queue refreshed from database. Connect to query the API.',
    'Экспорт CSV': 'Export CSV',
    'Поиск по Match ID': 'Search Match ID',
    'Найдено: {count} из {total}': 'Found: {count} of {total}',
    'Править Match ID…': 'Edit Match ID…',
    'ПКМ — править Match ID': 'Right-click to edit Match ID',
    'Текущий Match ID: {match}': 'Current Match ID: {match}',
    'Правильный Match ID': 'Correct Match ID',
    'Замена или исключение не удаляет сохранённую статистику. Остальные матчи продолжают собираться.': 'Replacing or excluding an ID preserves saved statistics. Other matches keep collecting.',
    'Заменить': 'Replace',
    'Исключить из очереди': 'Remove from queue',
    'Правка очереди недоступна для этого источника.': 'Queue editing is unavailable for this source.',
    'Матч больше не находится в очереди.': 'Match is no longer queued.',
    'Этот Match ID уже есть в очереди.': 'This Match ID is already queued.',
    'Очередь изменена. Старый финал сохранён в базе.': 'Queue updated. The existing final remains in the database.',
    'Очередь изменена. Остальные матчи продолжают собираться.': 'Queue updated. Other matches continue collecting.',
    'Предпросмотр JSON': 'JSON preview',
    'Всего записей: {count}': 'Total records: {count}',
    'Итоги последнего матча': 'Last match results',
    'Нет завершённых матчей': 'No completed matches',
    'Найти игрока по нику': 'Find player by nickname',
    'Предпросмотр выгрузки': 'Export preview',
    'Выбранный набор данных': 'Selected dataset',
    'Инструменты экспорта': 'Export tools',
    'Настройки выгрузки': 'Export settings',
    'БД · ожидание записи': 'Database · awaiting write',
    'БД недоступна': 'Database unavailable',
    'БД · сохранено': 'Database · saved',
    'БД · ошибка записи': 'Database · write failed',
    'Источник · ожидание': 'Source · waiting',
    'Источник · нет связи': 'Source · disconnected',
    'Настройки подключения': 'Connection settings',
    'Настройки подключения…': 'Connection settings…',
    'Журнал турнира…': 'Tournament journal…',
    'Данные': 'Data',
    'Дополнительно': 'Advanced',
    'Старые ссылки': 'Legacy links',
    'Диагностика': 'Diagnostics',
    'CSV оверлеев': 'Overlay CSV',
    'Совместимость со старыми графстанциями': 'Legacy workstation compatibility',
    'Выберите набор данных': 'Select dataset',
    'Финал матча · игроки': 'Match final · players',
    'Финал матча · команды': 'Match final · teams',
    'Live · игроки': 'Live · players',
    'Турнир · результаты матчей': 'Tournament · match results',
    'Турнир · средние игроков': 'Tournament · player statistics',
    'Турнир · средние команд': 'Tournament · team statistics',
    'Турнир · герои': 'Tournament · heroes',
    'Турнир · рекорды': 'Tournament · records',
    'Турнир · серии': 'Tournament · series',
    'HUD Alt+2/3/7 · история турнира': 'HUD Alt+2/3/7 · tournament history',
    'Период / этап': 'Period / stage',
    'Архив дня JSON…': 'Day archive JSON…',
    'Все финалы отдельными CSV…': 'All finals as separate CSVs…',
    'Папка для CSV всех финалов': 'Folder for all final CSVs',
    'Выгрузка финалов в CSV…': 'Exporting finals to CSV…',
    'Создано CSV: {saved} · уже существовали: {skipped} · ошибок: {errors}': 'CSV files created: {saved} · already existed: {skipped} · errors: {errors}',
    'Сохранить диагностический JSON…': 'Save diagnostic JSON…',
    'Подтвердить матч…': 'Confirm match…',
    'Требует подтверждения': 'Needs confirmation',
    'Требуют подтверждения': 'Needs confirmation',
    'Подтверждение': 'Confirmation',
    'Фильтры столбцов': 'Column filters',
    'Фильтр столбца': 'Column filter',
    'Сбросить фильтры столбцов': 'Clear column filters',
    'Матч ещё не сохранён или не назначен турниру.': 'Match has not been saved or assigned to a tournament.',
    'Нет сохранённых матчей для подтверждения.': 'No saved matches to confirm.',
    'Журнал турнира': 'Tournament journal',
    'Прошла / победитель': 'Advanced / winner',
    'Без поражений · повторные попытки разрешены': 'Undefeated · repeat attempts allowed',
    'Прошли квалификацию ({count})': 'Qualified ({count})',
    'Прошли этап: {stage} ({count})': 'Advanced from {stage} ({count})',
    'Турнир · результаты команд': 'Tournament · team results',
    'Инструменты': 'Tools',
    'К выгрузкам': 'Back to exports',
    '← К выгрузкам': '← Back to exports',
    'Профили выгрузки': 'Export profiles',
    'Запись Live-профиля': 'Live profile output',
    'Автообновление…': 'Auto-sync…',
    'Автообновление… ({count})': 'Auto-sync… ({count})',
    'Автоматически обновлять выбранные наборы в Google Sheets.': 'Automatically sync selected datasets to Google Sheets.',
    'Автообновление Google Sheets': 'Google Sheets auto-sync',
    'Выбранный набор': 'Selected dataset',
    'Отдельная вкладка для DSM': 'Separate DSM-managed tab',
    'Включите Google Sheets API и предоставьте сервисному аккаунту доступ редактора. DSM будет полностью обновлять только указанную вкладку.': 'Enable Google Sheets API and grant the service account editor access. DSM will replace values only in the specified tab.',
    'Подключить автообновление': 'Connect auto-sync',
    'Подключённые выгрузки': 'Connected datasets',
    'Интервал, с': 'Interval, s',
    'Вкл.': 'On',
    'Обновлено': 'Updated',
    'Удалить привязку': 'Remove binding',
    'Доступ редактора для: {email}': 'Grant editor access to: {email}',
    'Вкладка «{tab}» будет полностью обновляться Stat Manager. Если она уже существует, её ячейки будут заменены. Другие вкладки не изменятся. Продолжить?': 'Stat Manager will fully manage the “{tab}” tab. If it already exists, its cell values will be replaced. Other tabs will not change. Continue?',
    'Привязка добавлена. Обновление начнётся автоматически.': 'Binding added. Auto-sync will begin automatically.',
    'Привязка удалена. Данные в Google Sheets сохранены.': 'Binding removed. Google Sheets data was retained.',
    'Ошибка синхронизации': 'Sync error',
    'Отключено': 'Disabled',
    'Выберите табличный набор данных.': 'Select a tabular dataset.',
    'Выберите действительный JSON-ключ сервисного аккаунта.': 'Choose a valid service account JSON key.',
    'Укажите корректное название вкладки (до 100 символов).': 'Enter a valid tab title (up to 100 characters).',
    'Эта вкладка уже подключена. Используйте или удалите прежнюю привязку.': 'This tab is already connected. Use or remove the existing binding.',
    'Проверьте JSON-ключ сервисного аккаунта.': 'Check the service account JSON key.',
    'Название вкладки отличается регистром. Укажите точное название.': 'The tab title differs in case. Enter its exact title.',
    'Выбранная вкладка не является таблицей.': 'The selected tab is not a grid.',
    'Некорректная таблица для выгрузки.': 'Invalid table for export.',
    'Превышен лимит ячеек Google Sheets.': 'Google Sheets cell limit exceeded.',
    'Результаты турнира': 'Tournament results',
    'Отдельный матч': 'Single match',
    'Для эфира': 'For broadcast',
    'Результаты команд · победы и поражения': 'Team results · wins and losses',
    'Результаты матчей · по Match ID': 'Match results · by Match ID',
    'Серии и техвины': 'Series and technical wins',
    'Игроки · средние и итоги': 'Players · averages and totals',
    'Команды · средние и итоги': 'Teams · averages and totals',
    'Герои · пики и винрейт': 'Heroes · picks and win rate',
    'Игроки · финал матча': 'Players · match final',
    'Команды · финал матча': 'Teams · match final',
    'Набор данных': 'Dataset',
    'Предпросмотр': 'Preview',
    'Сохранение и ссылки': 'Files and links',
    'Архив турнира': 'Tournament archive',
    'Загрузка предпросмотра…': 'Loading preview…',
    'Выберите набор данных.': 'Select a dataset.',
    'Предпросмотр недоступен: {error}': 'Preview unavailable: {error}',
    'Нет данных для выбранного набора.': 'No data for this dataset.',
    'История HUD · показано {shown} из {total} матчей': 'HUD history · showing {shown} of {total} matches',
    'Показано {shown} из {total} строк · {columns} столбцов': 'Showing {shown} of {total} rows · {columns} columns',
    'Ник / название': 'Name',
    'ID команды': 'Team ID',
    'ID игрока': 'Player ID',
    'ID героя': 'Hero ID',
    'Сторона победителя': 'Winning side',
    'Длительность, с': 'Duration, s',
    'Побед в сериях': 'Series wins',
    'Поражений в сериях': 'Series losses',
    'Винрейт, %': 'Win rate, %',
    'Средний DPS': 'Average DPS',
    'Средний урон': 'Average damage',
    'Среднее лечение': 'Average healing',
    'Счёт A': 'Score A',
    'Счёт B': 'Score B',
    'Одна строка на команду: победы, поражения, техвины и итог этапа. Выберите турнир или этап, не день.': 'One row per team: wins, losses, technical wins and stage outcome. Choose tournament or stage, not a day.',
    'Победители · поражение означает вылет': 'Winners · elimination on first loss',
    'Победители решающих встреч': 'Winners of deciding series',
    'Топ-N по победам в сериях': 'Top N by series wins',
    'N побед до M поражений': 'N wins before M losses',
    'Нет подтверждённых результатов этого этапа.': 'No confirmed results for this stage.',
    'Есть команды с несколькими поражениями. Выберите другое правило.': 'Some teams lost more than once. Choose a different rule.',
    'Есть встречи после поражения. Проверьте правило вылета или выберите решающие встречи.': 'Some teams played after a loss. Check the elimination rule or choose deciding series.',
    'Выберите все решающие встречи, победители которых проходят дальше.': 'Select all deciding series whose winners advance.',
    'Команда не должна участвовать в двух решающих встречах.': 'A team must not be in two deciding series.',
    'Число проходящих должно быть меньше числа участвующих команд.': 'The number advancing must be less than the number participating.',
    'Равенство побед на границе прохода. Нужны решающие встречи или иное правило.': 'A tie at the cutoff. Choose deciding series or a different rule.',
    'Не для всех команд достигнут порог побед или поражений.': 'Not all teams have reached their win or loss threshold.',
    'Нет ни одной прошедшей команды.': 'No teams advanced.',
    'Без этапа': 'No stage',
    'Статус квалификации': 'Qualification status',
    'Итог этапа': 'Stage outcome',
    'Правило прохода': 'Advancement rule',
    'Несгруппированные карты считать отдельными BO1': 'Count ungrouped maps as separate BO1s',
    'Для BO3 и выше сначала объедините карты в серии.': 'For BO3 and above, first group maps into series.',
    'Сколько команд проходит': 'Teams advancing',
    'Победы:': 'Wins:',
    'Поражения:': 'Losses:',
    'Порог': 'Threshold',
    'Обновить список прошедших квалификацию для HUD': 'Update qualified team list for HUD',
    'Выберите все решающие встречи этого этапа:': 'Select all deciding series for this stage:',
    'Побед': 'Wins',
    'Поражений': 'Losses',
    'Тех. побед': 'Technical wins',
    'Тех. поражений': 'Technical losses',
    'Подтвердить итоги этапа': 'Confirm stage outcome',
    'Ожидают данных (введённые Match ID): {ids}': 'Waiting for data (entered Match IDs): {ids}',
    'Не удалось синхронизировать очередь с БД: {error}': 'Could not synchronize the queue with the database: {error}',
    'Итоги этапа': 'Stage outcomes',
    'Проходят: {advanced} · выбывают: {eliminated} · встреч: {games}': 'Advance: {advanced} · eliminated: {eliminated} · series: {games}',
    'Без встреч в этом этапе: {count} · их статусы не изменятся.': 'No matches in this stage: {count} · their status will not change.',
    'Проверьте незавершённые/несопоставленные матчи: {ids}': 'Review unfinished/unassigned matches: {ids}',
    'Проверьте незавершённые/спорные серии: {ids}': 'Review unfinished/disputed series: {ids}',
    'Несгруппированные карты: {ids}': 'Ungrouped maps: {ids}',
    'Итоги этапа сохранены.': 'Stage outcomes saved.',
    'Данные или правило изменились после сохранения; проверьте новый итог.': 'Data or rule changed since saving; review the new outcome.',
    'Журнал турнира · серии и команды…': 'Tournament journal · series and teams…',
    'Серия матчей': 'Match series',
    'Необязательно: номер встречи или название': 'Optional: encounter number or title',
    'Название серии': 'Series title',
    'Команда A': 'Team A',
    'Команда B': 'Team B',
    'Не указан': 'Not specified',
    'Серия завершена (если формат не задан)': 'Series complete (if format is unknown)',
    'Техническая победа без сыгранных карт': 'Technical win without played maps',
    'Техническая победа': 'Technical win',
    'Отметьте только карты одной встречи. Повторные встречи тех же команд создавайте отдельными сериями.': 'Select only maps from one encounter. Create separate series for rematches.',
    'Сохранить серию': 'Save series',
    'Некоторые ранее привязанные карты недоступны; сохранение обновит только выбранные связи.': 'Some previously linked maps are unavailable; saving updates only selected links.',
    'Удалить недоступные связи с картами? Данные матчей не будут удалены.': 'Remove unavailable map links? Match data will not be deleted.',
    'Карты хранятся независимо от серий. Сопоставляйте только реальные встречи; сетка не требуется.': 'Maps are independent of series. Group only actual encounters; no bracket is required.',
    'Серия': 'Series',
    'Серии': 'Series',
    'Создать серию…': 'Create series…',
    'Изменить серию…': 'Edit series…',
    'Удалить серию…': 'Remove series…',
    'Предложения по нескреплённым картам (пара и этап совпадают):': 'Suggestions for ungrouped maps (same pair and stage):',
    'Создать серию из выбранных карт…': 'Create series from selected maps…',
    'Match ID карт': 'Map Match IDs',
    'Поиск команды…': 'Find team…',
    'Применить к выбранным командам': 'Apply to selected teams',
    'Прошедших команд: {count} из {total}': 'Qualified teams: {count} of {total}',
    'Прошла квалификацию': 'Qualified',
    'Выбыла': 'Eliminated',
    'Запланирована': 'Planned',
    'Не завершена': 'In progress',
    'Завершена': 'Complete',
    'Ничья': 'Draw',
    'Удалить только группировку? Все карты и статистика сохранятся.': 'Remove only the grouping? All maps and statistics will be retained.',
    'Только прошедшие команды': 'Qualified teams only',
})

# Broadcast desk screens. Keep user-owned names and external identities literal.
_DESK_TEXT = {
    'Быстрый старт':'Quick setup','Графика':'Graphics','Календарь':'Calendar','В эфире':'On air',
    'Библиотека HUD':'HUD library','Настроить элементы…':'Configure elements…','Редактор макета HUD':'HUD layout editor',
    'Архивные':'Archived','В архив':'Archive','Архивировать':'Archive record',
    'Добавьте команду или импортируйте Excel':'Add a team or import Excel',
    'Добавьте игрока или импортируйте Excel':'Add a player or import Excel',
    'Поиск по названию или стране':'Search by name or country',
    'Поиск по нику, имени, команде или Steam ID':'Search nickname, name, team or Steam ID',
    'Поиск турнира':'Search tournaments','Краткое название':'Short name','Страна':'Country','Страна (ISO)':'Country (ISO)',
    'Фото':'Photo','Никнейм':'Nickname','Имя и фамилия':'Full name','Фамилия':'Last name',
    'Роль':'Role','Тренер':'Coach','Запасной':'Reserve','Менеджер':'Manager','Статический предпросмотр · сервер недоступен':'Static preview · server unavailable','Ожидает участников':'Awaiting teams','Ожидает пар':'Awaiting pairings','Без команды':'No team','Загрузить изображение…':'Upload image…',
    'Убрать изображение':'Remove image','Экспорт Excel…':'Export Excel…','Импорт Excel…':'Import Excel…',
    'Экспорт Excel':'Export Excel','Импорт Excel':'Import Excel','Скачать шаблон':'Download template',
    'Выбрать файл…':'Choose file…','Импортировать':'Import','Импорт турнира Excel…':'Import tournament Excel…',
    'Импорт турнира':'Import tournament','Структура турнира':'Tournament structure',
    'Плей-офф':'Playoffs','Группы':'Groups','Группы + плей-офф':'Groups and playoffs','Swiss + плей-офф':'Swiss and playoffs',
    'Сетка':'Bracket','Количество групп':'Number of groups','Выходят из группы':'Advance from each group',
    'BO плей-офф':'Playoff BO','BO групп':'Group BO','Побед для выхода':'Wins to qualify','Поражений для вылета':'Losses to eliminate',
    'Очки за серию':'Series points','Очки за ничью':'Points for a draw','Победа':'Win','Поражение':'Loss','Ничья':'Draw',
    'Участники':'Participants','Группа':'Group','Логотип турнира':'Tournament logo','Свободный':'Open',
    'Настройки турнира…':'Tournament settings…','Настройки турнира':'Tournament settings',
    'Сделать активным':'Set active','Обновить составы из каталога…':'Update rosters from directory…',
    'Обновить составы':'Refresh rosters','Создать турнир':'Create tournament','Прошли':'Qualified',
    'Продолжают':'Playing','Выбыли':'Eliminated','Сформировать плей-офф':'Generate playoffs',
    'Выберите турнир для просмотра.':'Select a tournament to view.',
    'Групповой этап отсутствует.':'No group stage.',
    'После завершения групповых серий сформируйте сетку плей-офф.':'Generate playoffs after the qualifying stage.',
    'Верхняя сетка':'Upper bracket','Нижняя сетка':'Lower bracket','Гранд-финал':'Grand final','Гранд-финал · Повтор':'Grand final reset',
    'Изменить пары':'Edit pairings','Подтвердить пары':'Confirm pairings','Импорт пар из Excel…':'Import pairings from Excel…',
    'Пара':'Pair','Команда A':'Team A','Команда B':'Team B','BYE / не выбрана':'BYE / not selected',
    'Выберите команду из каталога':'Choose a team from the directory',
    'Авто':'Auto',
    'Карта':'Map',
    'Счёт серии':'Series score',
    'Создать серию':'Create series','Редактировать серию':'Edit series','Удалить серию':'Remove series',
    'Подготовить эфир':'Prepare broadcast','Серия / этап':'Series / stage','Дата и время':'Date and time',
    'Все серии':'All series','Текущие':'Current','Будущие':'Upcoming','Завершённые':'Finished',
    'Будущая':'Scheduled','Текущая':'Live','Не требуется':'Not needed',
    'Название / этап':'Title / stage','Запланировать на дату':'Schedule date','Счёт вручную':'Manual score',
    'Выберите игрока':'Select player','Создать команду…':'Create team…','Добавить игрока…':'Add player…',
    '1. Команды':'1. Teams','2. Игроки':'2. Players','3. HUD':'3. HUD',
    'Заполнить по текущему матчу':'Fill from live match','Применить и запустить':'Apply and launch',
    'Открыть предпросмотр':'Open preview','Логотип не загружен':'No logo uploaded',
    'Включено — элемент HUD. Выключено — элемент игры после перезапуска Deadlock. У строк без отметки HUD или Игра нет штатной замены.':
        'On shows the HUD element. Off restores the game element on the next launch. Unmarked switches have no stock equivalent.',
    'Выключите, чтобы при следующем запуске вернуть элемент игры.':'Turn off to restore the stock element on the next launch.',
    'Игра':'Game', 'Табло матча':'Match scoreboard', 'Уровни способностей':'Ability ranks',
    'Серии убийств':'Kill streaks', 'Боезапас':'Ammo', 'Усиления с моста':'Bridge buffs',
    'Урна и время переноса':'Urn and carry time', 'Подпись турнира':'Tournament caption',
    'Расположение':'Layout', 'Найти элемент':'Find an element',
    'Смещение X':'X offset', 'Смещение Y':'Y offset', 'Масштаб':'Scale',
    'Сбросить элемент':'Reset element', 'Сбросить всё':'Reset all',
    'Инвертировать левый логотип':'Invert left logo', 'Инвертировать правый логотип':'Invert right logo',
    'Перетащите блок в предпросмотре. Alt выбирает деталь, Shift отключает привязку. Бирюзовые линии показывают выравнивание, золотые — равные промежутки.':
        'Drag a block in the preview. Alt selects a detail. Hold Shift to disable snapping. Teal guides show alignment and gold guides show equal spacing.',
    'Смещения заданы для 1920 × 1080. Штатные элементы Deadlock остаются на своих местах.':
        'Offsets use a 1920 × 1080 canvas. Native Deadlock elements stay in place.',
    'Преимущество по душам':'Soul lead', 'Уровни предметов':'Item tiers',
    'Таймер возрождения':'Respawn timer', 'Миникарта в окне захвата':'Minimap in capture window',
    'Кастомные элементы / штатная замена':'Custom blocks / native fallback',
    'Перейти к разделу:':'Jump to section:',
    'Нижняя панель':'Bottom panel','Вся нижняя панель':'Entire bottom panel',
    'Карточка героя':'Hero card','Здоровье и выносливость':'Health and stamina',
    'Способности и предметы':'Abilities and items','Души и уровень':'Souls and level',
    'Цели карты и объекты':'Map objectives and structures','События и покупки':'Events and purchases',
    'Логотипы команд':'Team logos','Полоса HP героя':'Hero health bar','Полосы HP объектов':'Objective health bars',
    'Галочка показывает элемент HUD. У блоков «замена» при отключении возвращается штатная панель игры после перезапуска Deadlock. Настройки сохраняются отдельно для каждого HUD.':
        'Checked items appear in the HUD. Unchecking a replacement restores the native game panel on the next Deadlock launch. Settings are saved per HUD.',
    'Штатные настройки применяются при следующем запуске Deadlock. Режим «Только JSON» сохраняет штатную графику.':
        'Native settings apply on the next Deadlock launch. JSON only keeps the native graphics.',
    'Верхняя панель и составы · замена':'Match bar and rosters · replacement',
    'Нижняя панель — все блоки · замена':'Bottom panel — all blocks · replacement',
    'Карточка героя · замена':'Hero card · replacement','Полоса здоровья · замена':'Health bar · replacement',
    'Способности нижней панели · замена':'Abilities · replacement','Инвентарь · замена':'Inventory · replacement',
    'Активные предметы · замена':'Active items · replacement','Души и уровень игрока · замена':'Souls and level · replacement',
    'Лента событий · замена':'Event feed · replacement','Полоски HP объектов · замена':'Objective health bars · replacement',
    'Круговой индикатор башен':'Circular tower indicator','OBS: авто (тест → эфир)':'OBS: auto (test → live)',
    'Верхняя панель и составы':'Match bar and rosters','Здоровье и способности':'Health and abilities',
    'Души и уровень игрока':'Player souls and level','Здоровье объектов':'Objective health',
    'Элементы':'Elements','Элементы HUD':'HUD elements','Оформление':'Appearance','Контурный фон миникарты':'Contour minimap background',
    'Предпросмотр · тестовые данные':'Preview · test data',
    'Штатные элементы при запуске: {items}':'Native blocks on launch: {items}',
    'Снимите галочку, чтобы при следующем запуске вернуть штатную панель.':'Uncheck to restore the native panel on the next launch.',
    'Если отключено, остаётся штатная рамка Deadlock.':'When off, Deadlock retains its default minimap frame.',
    'Состав активного турнира':'Active tournament roster',
    'Дополнительные операции с составом…':'Additional roster operations…',
    'Подключения и устройства':'Connections and devices','Настройки игры и вывода':'Game and output settings',
    'Main / Slave, связь с другими HUD Manager':'Main / Slave and other HUD Manager instances',
    'Авторежиссёр, камера и штатные элементы Deadlock':'Auto director, camera and native Deadlock panels',
    'Panorama, SourceTV, локальные JSON-ссылки':'Panorama, SourceTV and LAN JSON links',
    'Монитор, оформление, импорт и видимость':'Monitor, appearance, import and visibility',
    'На ПК наблюдателя в HUD Manager нажмите «Копировать URL для POV Manager» и вставьте полную ссылку.':
        'On the observer PC, click Copy POV Manager URL and paste the full address.',
    'URL без ключа доступен только для локального IPv4.':'A token-free URL requires a local IPv4 address.',
    'В ссылке пустой ключ доступа.':'The URL contains an empty access key.',
    'Турнир: {name}':'Tournament: {name}',
    'Матч: {name}':'Match: {name}',
    'Победитель серии':'Series winner',
    'Удалить турнир…':'Delete tournament…','Удалить турнир':'Delete tournament',
    'Турнир удалён':'Tournament deleted','Резервная копия базы: {path}':'Database backup: {path}',
    'Удалить турнир «{name}»? Его расписание и результаты исчезнут из HUD Manager. Команды и игроки в общем каталоге останутся. Перед удалением будет создана резервная копия базы.':
        'Delete tournament “{name}”? Its schedule and results will disappear from HUD Manager. Shared teams and players will remain. A database backup will be created first.',
    'Горячие клавиши и графика для эфира':'Shortcuts and broadcast graphics',
    'MVP матча':'Match MVP','Матчи команд':'Team matches','Игроки команды · средние и итоги':'Team players · averages and totals',
    'Статистика команды · единый JSON':'Team statistics · combined JSON','Статистика игрока · единый JSON':'Player statistics · combined JSON',
    'Статистика этапа · единый JSON':'Stage statistics · combined JSON',
    'Показатели игроков по матчам':'Player performances by match',
    'Популярные герои':'Popular heroes','Лидеры по винрейту':'Win rate leaders','Статистика турнира':'Tournament statistics',
    'Куда отправить':'Export destination','JSON по LAN':'LAN JSON','Онлайн-таблица (Google Sheets)':'Online spreadsheet (Google Sheets)',
    'Локальный файл (CSV)':'Local file (CSV)','Включить LAN JSON':'Enable LAN JSON',
    'Настроить онлайн-таблицу…':'Configure online spreadsheet…',
    'Настроить онлайн-таблицу… ({count})':'Configure online spreadsheet… ({count})',
    'Турнирная таблица выбранного этапа.':'Standings for the selected stage.',
    'Одна строка на выступление выбранного игрока в матче.':'One row per selected player performance.',
    'Самые популярные герои в выбранном наборе.':'Most popular heroes in the selected dataset.',
    'Герои с наибольшим винрейтом в выбранном наборе.':'Heroes with the highest win rate in the selected dataset.',
    'MVP последнего завершённого матча в выбранном наборе.':'MVP of the latest completed match in the selected dataset.',
    'Анализ подтверждённых матчей по выбранным фильтрам; без фильтров — весь турнир.':'Analysis of confirmed matches using the selected filters; without filters, the whole tournament.',
    'Этап не выбран: данные за весь турнир.':'No stage selected: whole tournament.',
    'Активный турнир: {name}':'Active tournament: {name}',
    'Пары раунда {number}…':'Round {number} pairings…',
    'Раунд {number}':'Round {number}',
    '{wins} побед для выхода · {losses} поражений для вылета · {count} команд':'{wins} wins to qualify · {losses} losses to eliminate · {count} teams',
}
for _source,_translated in _DESK_TEXT.items():
    CATALOG.setdefault(_source,_translated)
    _REVERSE_CATALOG.setdefault(_translated,_source)
    if '{' in _source:
        TEMPLATES.setdefault(_source,_translated)
_SOURCE_TEMPLATES=sorted(TEMPLATES.items(),key=lambda item:len(item[0]),reverse=True)
_TRANSLATED_TEMPLATES=sorted(TEMPLATES.items(),key=lambda item:len(item[1]),reverse=True)
