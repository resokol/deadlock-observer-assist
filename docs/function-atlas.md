# Атлас функций HUD, POV и Stat

Перед правкой найдите строку по полю или горячей клавише. Путь до символа указан от корня репозитория. Сначала проверьте источник, затем обработку, JSON и отрисовку. При переносе функции обновите ссылку и тест в той же правке. Существующий `hud-presets/emd-paper-111/atlas.py` описывает оформление.

## Матч и данные

| Что проверяем | Где уже реализовано | Условия и проверка |
|---|---|---|
| Часы, команды, выбранный игрок | `observer_assist/panorama/health_sampler.js#playerRows` → `observer_assist/panorama_health.py#PanoramaHealthLog` → `observer_assist/panorama_hud_mode.py#publish` | При смене камеры и карты проверить идентификатор, сторону и игрока. Снимок для диагностики доступен через /api/v1/stats/all. `tests/test_panorama_health.py` |
| Баланс, всего, незащищённые | `observer_assist/panorama/spectator_slots.js#doaSpendableSouls` → `observer_assist/panorama/health_sampler.js#selectedResources` и `observer_assist/panorama/pov_roster.js#doaSpendableSouls` → `hud-presets/emd-paper-111/surface.js#paintMatchSurface` | selected.spendableSouls берётся только из CurrentGoldAmount. В соседней панели тот же ID у стоимости вещей. Отдельно проверять 0, пропуск, insecureSouls и общий заработок. `tests/panorama_player_resources.test.cjs` |
| КД, уровни, изучение | `observer_assist/panorama/roster_loadout.js#doaCardLoadout` и `observer_assist/source_tv/player_upgrades.mjs#readAbilities` → `observer_assist/hud_kda.py#_delayed_timer` → `observer_assist/hud_kda.py#_timer` → `observer_assist/hud_web/default/overlay.js#rosterUltimate` | Для всех 12 слотов. Активный отсчёт следует игровым часам. Сброс при готовности, смене карты и личности. Неизученный навык и нулевой ранг различаются. `tests/panorama_native_objectives.test.cjs` и `tests/test_hud_kda.py` |
| Убийства и лента | `observer_assist/hud_kda.py#NativeDeaths` и `observer_assist/hud_kda.py#_merge_feed` → `observer_assist/hud_web/default/overlay.js#renderEventFeed` | Не удваивать событие при позднем повторе SourceTV. Проверять паузу и возрождение. `tests/test_hud_kda.py` |
| Календарь BO и ники | `observer_assist/broadcast_competition.py#resolve_series` → `observer_assist/tournaments.py#presentation_members` → `observer_assist/panorama_hud_mode.py#_named_stats` | Одна победа на Match ID. При обмене сторонами победа остаётся у команды. Отображаемое имя отделено от идентификатора. `tests/test_broadcast_competition.py` |
| Финал, сводки и статистика | `observer_assist/hud_match_backup.py#overlay_finals` → `observer_assist/tournaments.py#series_final_history` → `observer_assist/panorama_hud_mode.py#_refresh_overlay_history` | Приоритет имеет явно выбранная история Stat. В локальной истории полная запись заменяет командный результат. Промежуточный снимок не даёт победу. Не менять регистрации. `tests/test_hud_match_backup.py` |
| POV, Stat и MVP | `observer_assist/pov_match_data.py#read_pov_snapshot` и `stat_manager/hud_feed.py#HudReader` → `stat_manager/history.py#HistoryStore` → `stat_manager/stat_manager.py#mvp` | Проверять порядок камер, одинаковые Match ID и время в двух клиентах. В экспорте сверять build_item_ids и item_1…item_12 с последним полным замером. `tests/test_panorama_two_readers.py`, `tests/test_stat_history.py` |

## Атлас полей результатов и привязок

| Данные | Путь | Правило |
|---|---|---|
| K/D/A, урон, лечение, души | `observer_assist/panorama/health_sampler.js#terminalPlayers` → `observer_assist/panorama_health.py#terminal_counters` → `observer_assist/hud_match_backup.py#verified_counters` → `stat_manager/history.py#record_match` | Последний состав того же матча, без замены составом экрана итогов. Для запоздавшего источника сверить Match ID, финальное время, победителя, сторону, аккаунт и героя. В hud_game_finals и hud_final_matches сохраняется снимок, в player_results поля kills, deaths, assists, hero_damage, objective_damage, healing, souls. Проверки в `tests/test_native_match_identity.py` и `tests/test_final_winner.py`. |
| Сборки и имена | `stat_manager/final_queue.py#final_items` → `observer_assist/tournaments.py#observed_build` → `stat_manager/tournament_exports.py#compact_final_match_table` и `stat_manager/report_exports.py#report_table` | player_results.hero_id и hero_name, broadcast_build содержит JSON со списком ID. В build_details хранятся lastSeenInventory и время. При отсутствии финального списка допустим полный замер за последние 60 секунд без более поздней продажи. Проверять MVP и item_1…item_12 по строкам одной карты в `tests/test_broadcast_match_graphics.py`. |
| Счёт карт | `observer_assist/broadcast_desk.py#SeriesDialog` → `observer_assist/broadcast_competition.py#series_maps` → `stat_manager/tournament_exports.py#_match_series` | competition.series[].winnerOverrides хранит Match ID → ID команды. Авто удаляет поправку. Поле mapWinners означает уже учтённые командные очки, total считается один раз. Первичный исход карты сохраняется. `tests/test_broadcast_competition.py` и `tests/test_hud_competition_reports.py`. |
| Paper | `observer_assist/panorama/health_sampler.js#selectedResources` → `hud-presets/emd-paper-111/build.py#overlay_data` и `hud-presets/emd-paper-111/print.css` | selected.quickBuy существует только в выбранном кадре. event.firstBlood оформляется на строке убийства. Проверки в `tests/panorama_player_resources.test.cjs` и `tests/test_hud_kda.py`. |

### Проверка Paper 1.1.15 и общих данных

- В карточке выбранного игрока показывать только selected.spendableSouls и selected.insecureSouls. Суммы команд и netWorth в истории не менять. Штатные модификаторы остаются в игре. Проверять keepModifiers в `tests/test_paper_switches.py`.
- `observer_assist/panorama/roster_loadout.js#doaCardLoadout` читает вложенную миниатюру четвёртого слота. `observer_assist/hud_kda.py#RosterObservations` принимает секунды и только при их отсутствии оценивает остаток по равномерному ходу угла за четыре игровые секунды. Признак estimated даёт ≈. Смена матча, изучение и готовность сбрасывают замеры.
- `observer_assist/panorama_hud_mode.py#hero_stats` использует рассчитанный для Alt+7 winRate по ID команды либо уникальному имени при импорте DSM. `observer_assist/hero_stats.py#player_card` возвращает matchStatus по факту окончания карты и winningSide. Счётчики K/D/A не определяют победу.
- `hud-presets/emd-paper-111/print.css` оформляет только отсчёты и появление рифта и босса. Убийство босса, урна и реювенатор используют прежние события.

## Экранные панели

Назначения по умолчанию находятся в `observer_assist/observer_graphics.py#PANELS`. Оператор может их изменить.

| Клавиши и маршрут | Данные → отображение | Проверка |
|---|---|---|
| Alt+1 /stats/ | `observer_assist/match_stats.py#match_stats` → `observer_assist/hud_web/stats.js#render` | Player DMG использует heroDamage. `tests/test_match_stats.py` |
| Alt+2 /hero-stats/ | `observer_assist/tournaments.py#history` → `observer_assist/hud_web/hero-stats.js#teamTable` | Сверить число матчей, долю побед и показатели 12 игроков. `tests/test_hero_stats.py` |
| Alt+3 /player-card/ | `observer_assist/hero_stats.py#player_card` → `observer_assist/hud_web/player-card.js#render` | Смена камеры, текущие показатели и confirmedStats. Для средних брать только карты с замерами. `tests/test_alt3_qualification_rates.py` |
| Alt+4 /fight-recap/ | `observer_assist/panorama_hud_mode.py#fight_recap` → `observer_assist/hud_web/fight-recap.js#render` | Сбитый порядок событий и завершение боя. `tests/test_fight_recap.py` |
| Alt+5 /purchases/ | `observer_assist/hud_kda.py#_inventory` → `observer_assist/hud_web/default/overlay.js#renderPurchaseHistory` и `observer_assist/hud_web/purchases.js#render` | История и текущие вещи различаются при продаже и улучшении. Время первого наблюдения сохраняет источник inventory. `tests/test_hud_kda.py` |
| Alt+6 /overview/ | `observer_assist/hud_kda.py#RosterObservations` → `observer_assist/hud_web/overview.js#render` | Сверить сборки 12 игроков и выбранного. `tests/test_hud_kda.py` |
| Alt+7 /tournament-analytics/ | `observer_assist/tournament_analytics.py#tournament_analytics` → `observer_assist/hud_web/tournament-analytics.js#cards` | Все зачтённые карты выбранного турнира. Среднее по разным героям сохраняет отдельный portraitHero для иконки. Проверить обе формы показа. `tests/test_tournament_analytics.py` и `tests/test_tournament_analytics_browser.py` |

## Полосы HP и редактор

- Покровители. `observer_assist/panorama/native_objectives.js#doaPatronHealth` → `observer_assist/panorama_health.py#_patron_fields` → `observer_assist/hud_kda.py#_patron_readings` → `observer_assist/hud_web/match-extras.js#paintObjectiveMeters`. Проверять обе команды, смену фазы, свободную камеру и финал. Отключение замены проходит через `observer_assist/hud_replacements.py#native_replacements` и `observer_assist/native_hud_config.py#rewrite_native_hud_pack`. Тесты в `tests/test_native_hud_config.py`.
- Макет. `observer_assist/hud_layout.py#HudLayoutEditor` → `observer_assist/hud_web/layout.js#snapAxis`. Привязка и подсказки работают только при перетаскивании в редакторе. Координаты хранятся для 1920 × 1080. Проверять масштаб родителя, равные интервалы и Shift в `tests/layout_snap.test.cjs`.

## Сборка и регрессии

1. Сравнить свежий сценарий и обновляемый шаблон Windows через `observer_assist/build_panorama_health.py#with_hero_reader` и `observer_assist/panorama_mount.py#_configure_pack`. При изменении чтения проверить ключ кеша и автономный пакет `tools/build_standalone_stats_mod.py#build`.
2. Базовый HUD и импортируемый Paper проверять раздельно. Генератор `hud-presets/emd-paper-111/build.py#build` встраивает скрипты. После изменения пересобрать ZIP, сверить переключатели, щиты и центр в `hud-presets/emd-paper-111/print.css`. Проверки в `tests/test_paper_switches.py`.
3. Прогнать совместные проверки по AGENTS.md в обоих порядках загрузки с двумя картами и идентификатором, известным только HUD. Проверить установщики, хеши и подписи до переключения канала.
