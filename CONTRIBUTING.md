# Где что лежит

| Что хочешь изменить | С чего начать |
| --- | --- |
| Экран лекции и ответы | [Android-клиент](android/app/src/main/java/ru/smartstudent/app) · `LectureScreen.kt`, `AnswerContent.kt` |
| Запись и распознавание речи | [LectureService.kt](android/app/src/main/java/ru/smartstudent/app/LectureService.kt) и [stt.py](backend/smartstudent/stt.py) |
| Подключение к встрече | [telemost.py](backend/smartstudent/telemost.py), [jazz_proxy.py](backend/smartstudent/jazz_proxy.py) и [capture.html](backend/smartstudent/capture.html) |
| Вопросы и контекст лекции | [lecture_reader.py](backend/smartstudent/lecture_reader.py) |
| Индексация материалов | [library.py](backend/smartstudent/library.py) |
| API и сессии | [app.py](backend/smartstudent/app.py) |
| Состав архива | [release_files.py](scripts/release_files.py) |

## Как проверить изменения

Для серверной части нужны Python 3.12 и uv. Запусти `.\scripts\setup.ps1` из корня проекта. Скрипт установит версии из `uv.lock`, создаст локальный токен и ярлык. Тесты можно запускать без личных материалов и настоящей встречи.

```powershell
.\.venv\Scripts\ruff.exe check backend scripts tests
.\.venv\Scripts\ruff.exe format --check backend scripts tests
.\.venv\Scripts\mypy.exe backend
.\.venv\Scripts\pytest.exe -q
cd android
.\gradlew.bat :app:testDebugUnitTest :app:lintDebug :app:assembleLite
```

Для проверки интерфейса создай отдельный эмулятор. Разреши уведомления, микрофон и показ поверх других окон. В Android Studio запусти `ru.smartstudent.app.ErgonomicsTest`. В нём уже есть тестовый сервер, вопросы и слайды.

## Лицензии

Изменения в собственном коде Android-клиента принимаются под [GPL-2.0-only](android/LICENSE), в сервере и остальных частях проекта — под [MIT](backend/LICENSE). Если добавляешь библиотеку, проверь её лицензию и укажи её в [NOTICE.md](NOTICE.md).

## Перед отправкой

Покажи, как повторить проблему, что изменилось и какие тесты прошли. Если менял интерфейс, приложи снимок с тестовыми данными.

Проверь `git diff --cached` и `git ls-files`. Файл, который уже попал в Git, останется в истории даже после добавления в `.gitignore`. Не отправляй файлы подписи, приглашения на встречи, логи и материалы занятий. [Подробнее о приватности](SECURITY.md).
