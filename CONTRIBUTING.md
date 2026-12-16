# Разработка

Для воспроизводимого окружения используйте Python 3.12 и `uv.lock`. Для полной установки на Windows выполните `.\scripts\setup.ps1`. Настройка создаёт локальный токен и ярлык. Тесты не требуют настоящей встречи или доступа к личным лекциям.

```powershell
.\.venv\Scripts\ruff.exe check backend scripts tests
.\.venv\Scripts\mypy.exe backend
.\.venv\Scripts\pytest.exe -q
cd android
.\gradlew.bat :app:testDebugUnitTest :app:lintDebug :app:assembleLite
```

Для проверки интерфейса используйте отдельный эмулятор с разрешениями на уведомления, микрофон и отображение поверх других окон. Запускайте класс `ru.smartstudent.app.ErgonomicsTest` из Android Studio. Он использует тестовый сервер и синтетические данные.

## Где искать код

- `backend/smartstudent/app.py` — маршруты FastAPI и управление сессиями.
- `telemost.py`, `jazz_proxy.py`, `capture.html` в том же каталоге — вход во встречу и захват вкладки.
- `stt.py`, `lecture_reader.py`, `library.py` — речь, контекст чата и материалы.
- `android/app/src/main/java/ru/smartstudent/app/` — интерфейс и сервис записи.
- `scripts/release_files.py` — перечень исходников для экспорта.

В запросе на изменение опишите воспроизведение, ожидаемый результат и запущенные проверки. Для интерфейса приложите снимок с вымышленным примером. Перед отправкой прочитайте [правила приватности](SECURITY.md).
