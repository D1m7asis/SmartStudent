# Разработка SmartStudent

[Код](#карта-проекта) · [Проверки](#проверки) · [Выпуск APK](#выпуск-apk) · [Приватность](SECURITY.md)

## Карта проекта

| Задача | Где искать |
| --- | --- |
| Экран лекции и ответы | [LectureScreen.kt](android/app/src/main/java/ru/smartstudent/app/LectureScreen.kt) и [AnswerContent.kt](android/app/src/main/java/ru/smartstudent/app/AnswerContent.kt) |
| Запись и распознавание речи | [LectureService.kt](android/app/src/main/java/ru/smartstudent/app/LectureService.kt) и [stt.py](backend/smartstudent/stt.py) |
| Видеовстречи и захват вкладки | [telemost.py](backend/smartstudent/telemost.py), [jazz_proxy.py](backend/smartstudent/jazz_proxy.py) и [capture.html](backend/smartstudent/capture.html) |
| Вопросы и контекст лекции | [lecture_reader.py](backend/smartstudent/lecture_reader.py) |
| Поиск по материалам | [library.py](backend/smartstudent/library.py) и [materials.py](backend/smartstudent/materials.py) |
| API и сессии | [app.py](backend/smartstudent/app.py) |
| Состав архива | [release_files.py](scripts/release_files.py) |

## Проверки

Для сервера нужны Python 3.12 и uv. Из корня проекта в PowerShell запустите `.\scripts\setup.ps1`. Скрипт установит зависимости из `uv.lock`, при первом запуске создаст `.env` с токеном и добавит ярлык на рабочий стол.

```powershell
.\.venv\Scripts\ruff.exe check backend scripts tests
.\.venv\Scripts\ruff.exe format --check backend scripts tests
.\.venv\Scripts\mypy.exe backend
.\.venv\Scripts\pytest.exe -q
```

Для сборки Android нужны JDK 17–21 и Android SDK 36. Укажите путь к SDK в `ANDROID_HOME` и выполните команды из корня проекта.

```powershell
cd android
.\gradlew.bat :app:testDebugUnitTest :app:lintDebug :app:assembleLite
```

Интерфейс можно проверить без настоящей встречи. На отдельном эмуляторе разрешите уведомления, микрофон и показ поверх других окон. Запустите [ErgonomicsTest](android/app/src/androidTest/java/ru/smartstudent/app/ErgonomicsTest.kt) из Android Studio. В тесте есть локальный сервер, вопросы и слайды.

## Перед отправкой изменений

- Опишите, как повторить проблему, что изменилось и какие проверки прошли. Для правок интерфейса приложите снимок с вымышленными данными.
- Проверьте `git diff --cached` и `git ls-files`. Правила `.gitignore` не действуют на уже отслеживаемые файлы. Не добавляйте токены, ключи подписи, приглашения, логи и материалы занятий.
- Для собственного кода в `android/` действует [GPL-3.0-only](android/LICENSE), для остальной части проекта — [MIT](backend/LICENSE). При добавлении библиотеки проверьте совместимость лицензий и обновите [NOTICE.md](NOTICE.md).

## Выпуск APK

1. **Сборка и подпись.** Используйте чистую копию выбранного коммита. В Android Studio откройте **Build → Generate Signed Bundle / APK → APK → release**. Для обновления используйте прежний ключ подписи и увеличьте `versionCode`. Ключ и пароль храните вне проекта. У Lite отладочная подпись. Перед установкой релиза удалите тестовую версию Lite. Её настройки сбросятся.
2. **Зависимости.** В каталоге `android` выполните `.\gradlew.bat :app:dependencies --configuration releaseRuntimeClasspath`. Сверьте версии со [списком компонентов](android/third-party/components.txt). Откройте APK как ZIP и проверьте `assets/licenses/`, лицензии шрифтов и уведомление OkHttp.
3. **Исходники.** Из корня проекта выполните `git archive --format=zip -o SmartStudent-source.zip HEAD`. В архив войдут файлы коммита. Отдельно приложите исходники зависимостей, включая внесённые изменения, инструкции, лицензии и [ресурсы JLaTeXMath Android 0.2.0](https://github.com/noties/jlatexmath-android/tree/cc2a83dcf695028b5588f91a90734d94eb5bd02b/jlatexmath).
4. **Распространение.** Передавайте исходники вместе с APK. При публикации разместите их рядом с APK и откройте доступ тем же получателям без доплаты. [Условия распространения](NOTICE.md).
