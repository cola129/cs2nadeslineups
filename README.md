# CS2 Nades

CS2 grenade lineups in Russian: smokes, flashes, molotovs and HE grenades on every map, for T and CT. Each landing spot shows every place you can throw it from.

- Website: https://cola129.github.io/cs2nadeslineups/
- The site is in the `docs/` folder and is served via GitHub Pages.
- Lineups update automatically once a week (tab Actions → «Обновление лайнапов»). To run manually: Actions → «Обновление лайнапов» → Run workflow.
- Sources: Valve's official map guides shipped inside CS2 (via [GameTracking-CS2](https://github.com/SteamDatabase/GameTracking-CS2)) and the open [CS2-annotations](https://github.com/ReneRebsdorf/CS2-annotations) set (MIT). Radar images and coordinates: [cs2-map-icons](https://github.com/MurkyYT/cs2-map-icons).
- Every lineup has where to stand, where to aim, the throw technique, when to throw it and a `setpos`/`setang` command that puts you exactly on the spot on your own server.
- T/CT side is estimated from the throw position (closer to whose spawn). The «when» hint is estimated from where the grenade is thrown and where it lands.
- After map updates some community lineups may stop working.
- Build the data yourself: `python build.py docs`.
- Screenshots the site doesn't show right now live in `shots_archive/` (not published); every build brings back the ones it needs.

# CS2 Nades

Раскидки гранат CS2 на русском: смоки, флешки, молотовы и HE на всех картах, за T и CT. Для каждой точки падения показаны все места, откуда туда можно кинуть.

- Сайт: https://cola129.github.io/cs2nadeslineups/
- Сайт лежит в папке `docs/` и раздаётся через GitHub Pages.
- Лайнапы обновляются сами раз в неделю (вкладка Actions → «Обновление лайнапов»). Запустить вручную: Actions → «Обновление лайнапов» → Run workflow.
- Источники: официальные гайды по картам, которые Valve кладёт в CS2 (через [GameTracking-CS2](https://github.com/SteamDatabase/GameTracking-CS2)), и открытый набор [CS2-annotations](https://github.com/ReneRebsdorf/CS2-annotations) (MIT). Радары и координаты карт — [cs2-map-icons](https://github.com/MurkyYT/cs2-map-icons).
- У каждого броска: где встать, куда целиться, как бросать, когда кидать и команда `setpos`/`setang`, которая ставит ровно в точку на своём сервере.
- Сторона T/CT определяется по месту броска (ближе к чьему респауну). Подсказка «когда кидать» — по тому, откуда и куда летит граната.
- После обновлений карт часть бросков из открытого набора может перестать работать.
- Собрать данные у себя: `python build.py docs`.
- Скрины, которые сайт сейчас не показывает, лежат в `shots_archive/` и не публикуются. При каждой сборке нужные возвращаются сами.

## Скрины прицела

У каждого броска на сайте показывается скрин из игры: красный круг — центр экрана, туда и целиться. Скрины снимаются в самой CS2 за несколько минут на карту:

1. Скачай конфиг карты из `docs/cfg/` (или на сайте внизу, «Скрины прицела») и положи в `...\steamapps\common\Counter-Strike Global Offensive\game\csgo\cfg\`.
   `cs2nades_<карта>.cfg` — все броски, `cs2nades_<карта>_new.cfg` — только те, у которых ещё нет скрина.
2. Запусти карту с ботами, открой консоль и введи `exec cs2nades_mirage` (своя карта).
3. Жми **P** — тебя ставит в точку броска и наводит прицел, затем **F12** — скрин Steam. И так до конца. **O** — шаг назад. Если сделал лишний скрин, удали его из папки скринов Steam: важен порядок.
4. Запусти `python tools/shots.py mirage` (для `_new` конфига добавь `--new`, если прошёл не всё — `--count N`). Скрипт сам найдёт папку скринов Steam, возьмёт последние скрины, подпишет их по броскам и положит в `docs/shots/mirage/`. Нужен Pillow: `pip install pillow`.
5. `git add docs && git commit -m "Скрины mirage" && git push` — через минуту скрины появятся на сайте.

Скрины привязаны к броску по его id, поэтому еженедельное обновление лайнапов их не сбивает.
