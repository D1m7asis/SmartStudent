# Лицензии SmartStudent

| Собственный код и материалы | Лицензия |
| --- | --- |
| Android-клиент в `android/` | [GNU GPL версии 3](android/LICENSE) · `GPL-3.0-only` |
| Сервер, скрипты, документация и остальные файлы вне `android/` | [MIT](backend/LICENSE) |

Лицензия зависит от части проекта. У сторонних компонентов, включая Gradle Wrapper, сохраняются их собственные лицензии.

## Распространение APK

Приложите исходники конкретной сборки, инструкции и лицензии. При загрузке через интернет получателям APK нужен доступ к исходникам без дополнительной платы. Ссылка на закрытый репозиторий подходит только тем, у кого есть доступ к нему. Подробнее в [разделе 6 GPLv3](android/LICENSE) и [инструкции по выпуску](CONTRIBUTING.md#выпуск-apk).

## Android

| Компонент | Назначение | Лицензия |
| --- | --- | --- |
| [Gradle Wrapper](https://github.com/gradle/gradle) | Сборка приложения | Apache 2.0 |
| [Markwon](https://github.com/noties/Markwon) | Markdown, таблицы и математическая разметка | Apache 2.0 |
| [JLaTeXMath Android 0.2.0](https://github.com/noties/jlatexmath-android/tree/v0.2.0) | Отрисовка формул | GPL версии 2 или более поздней |
| CommonMark и расширение для таблиц | Разбор Markdown | [BSD 2-Clause](android/third-party/CommonMark.txt) |

[Лицензия JLaTeXMath Android](https://github.com/noties/jlatexmath-android/blob/v0.2.0/jlatexmath/LICENSE) разрешает использовать GPL версии 3. Для SmartStudent выбрана эта версия с учётом [совместимости с Apache 2.0](https://www.apache.org/licenses/GPL-compatibility.html). AndroidX, Kotlin, OkHttp, Okio и остальные [зависимости](android/third-party/components.txt), кроме указанных исключений, распространяются под [Apache 2.0](android/third-party/Apache-2.0.txt).

Внутри APK тексты лицензий находятся в `assets/licenses/`, лицензии шрифтов — в `assets/org/scilab/forge/jlatexmath/fonts/licences/`, уведомление OkHttp — в `okhttp3/internal/publicsuffix/NOTICE`.

## Сервер и модели

- **Речь.** [faster-whisper](https://github.com/SYSTRAN/faster-whisper) и [WhisperLive](https://github.com/collabora/WhisperLive) распространяются под MIT. Установщик скачивает WhisperLive отдельно и сохраняет его лицензию.
- **Локальные ответы.** [llama.cpp](https://github.com/ggml-org/llama.cpp) — MIT. [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) — Apache 2.0. Для запуска используется GGUF от Unsloth.
- **Распознавание текста.** [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) и [PaddlePaddle](https://github.com/PaddlePaddle/Paddle) — Apache 2.0.
- **Поиск.** [SearXNG](https://github.com/searxng/searxng) — AGPL-3.0. Сервис запускается в отдельном контейнере.

Веса моделей и образ SearXNG скачиваются отдельно. Версии и источники загрузки указаны в [uv.lock](uv.lock), [runtime-assets.lock.json](runtime-assets.lock.json) и [конфигурации Android](android/app/build.gradle.kts).
