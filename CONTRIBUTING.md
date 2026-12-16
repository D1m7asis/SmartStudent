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

Изменения в собственном коде Android-клиента принимаются под [GPL-3.0-only](android/LICENSE), в сервере и остальных частях проекта — под [MIT](backend/LICENSE). Если добавляешь библиотеку, проверь её лицензию и укажи её в [NOTICE.md](NOTICE.md).

## Выпуск APK

1. Собирай приложение из чистой копии конкретного коммита. Для постоянной подписи в Android Studio выбери **Build → Generate Signed Bundle / APK → APK → release**. Храни свой ключ и пароли вне проекта. Версия с другим ключом не установится поверх Lite без удаления приложения. При удалении сотрутся настройки.
2. Сверь зависимости командой `./gradlew :app:dependencies --configuration releaseRuntimeClasspath` из каталога `android` и обнови [список компонентов](android/third-party/components.txt) при изменении версий. В ZIP-содержимом APK проверь каталог `assets/licenses/`. Сохрани уведомления шрифтов и OkHttp.
3. Из корня проекта собери архив командой `git archive --format=zip -o SmartStudent-source.zip HEAD`. Приложи исходники использованных зависимостей и ресурсы для сборки. Для JLaTeXMath Android 0.2.0 используй [код, ресурсы и шрифты модуля](https://github.com/noties/jlatexmath-android/tree/cc2a83dcf695028b5588f91a90734d94eb5bd02b/jlatexmath). Сохрани лицензии и инструкции. Если менял чужой код, приложи именно свою версию с описанием изменений.
4. Передавай комплект с исходниками вместе с APK. Для загрузки через интернет размести архив рядом с APK и открой его тем же получателям без дополнительной платы. Не включай ключи подписи, токены и реальные материалы.

## Перед отправкой

Покажи, как повторить проблему, что изменилось и какие тесты прошли. Если менял интерфейс, приложи снимок с тестовыми данными.

Проверь `git diff --cached` и `git ls-files`. Файл, который уже попал в Git, останется в истории даже после добавления в `.gitignore`. Не отправляй файлы подписи, приглашения на встречи, логи и материалы занятий. [Подробнее о приватности](SECURITY.md).
