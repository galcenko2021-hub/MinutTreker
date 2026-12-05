# MinutTreker — заметки для разработки

- С пользователем общаться только по-русски.
- Интерфейс — макеты пользователя (`web/desktop.html`, `web/phone.html`, общий `web/common.js`). ПК-версия
  (Python, `minuttreker/`) и Android-версия (Java, `android/src/`) отдают одинаковый `/api/v1` — держать их в согласии.

## Выпуск обновления

Каждое обновление — новый GitHub Release в `galcenko2021-hub/MinutTreker` с двумя файлами и кратким списком изменений:

1. Поднять версию: `__version__` в `minuttreker/__init__.py`, `VERSION_CODE` (+1) и `VERSION_NAME` в `android/build.py`.
2. Дописать сверху раздел в `CHANGELOG.md` — коротко, по-русски, что изменилось.
3. Проверки: `.venv/Scripts/python.exe -m unittest discover tests` и `.venv/Scripts/python.exe android/test/check_stats.py`.
4. Сборка: `windows/build.py` → `dist/MinutTreker-Windows.exe`, `android/build.py` → `dist/MinutTreker-Android.apk`.
5. Коммит и push, затем
   `gh release create vX.Y dist/MinutTreker-Windows.exe dist/MinutTreker-Android.apk --title "MinutTreker X.Y" --notes-file <раздел CHANGELOG>`.

## Подводные камни

- `android/keystore/` (ключ подписи APK) не в git и не публикуется. Без него обновление APK не встанет поверх старого.
- Android не поддерживает флаг регулярок `UNICODE_CHARACTER_CLASS` (падает), а на обычной Java он нужен —
  поэтому Java-код проверяется против Python в `android/test/`, но на телефоне всё равно может вести себя иначе.
- На Android 14+ фоновые задачи с условием «есть сеть» требуют `ACCESS_NETWORK_STATE`.
- База ПК в режиме WAL и открыта сутками: без `Storage.checkpoint()` всё новое живёт только в `minuttreker.db-wal`
  и пропадает вместе с ним (так 26.10.2026 исчезли замеры ПК). Регулярный checkpoint и копии в `backups/` не убирать.
- История аккаунта Яндекса включает музыку с чужих устройств на аккаунте и бывает завышена в разы —
  во «Всего» она не входит, показывается отдельно.
