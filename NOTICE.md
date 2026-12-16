# Лицензии и сторонние компоненты

Для собственного кода SmartStudent действуют две лицензии. Выбор зависит от каталога.

| Часть проекта | Лицензия |
| --- | --- |
| Android-клиент в `android/` | [GNU GPL версии 3](android/LICENSE) · `GPL-3.0-only` |
| Сервер в `backend/`, скрипты, документация и остальные файлы вне `android/` | [MIT](backend/LICENSE) |

Сторонние компоненты сохраняют свои лицензии. Это касается и файлов, которые входят в репозиторий, например Gradle Wrapper.

## Android

- [Gradle Wrapper](https://github.com/gradle/gradle) — Apache 2.0.
- [Markwon](https://github.com/noties/Markwon) отображает Markdown, таблицы и математическую разметку. Лицензия Apache 2.0.
- [JLaTeXMath Android 0.2.0](https://github.com/noties/jlatexmath-android/tree/v0.2.0) рисует формулы. В [лицензии модуля](https://github.com/noties/jlatexmath-android/blob/v0.2.0/jlatexmath/LICENSE) разрешена GPL версии 2 или более поздней. Для этой сборки выбрана GPL версии 3. Это позволяет использовать библиотеку вместе с [компонентами Apache 2.0](https://www.apache.org/licenses/GPL-compatibility.html).
- CommonMark и расширение для таблиц — [BSD 2-Clause](android/third-party/CommonMark.txt).
- AndroidX, Kotlin, OkHttp, Okio и остальные компоненты из [списка зависимостей](android/third-party/components.txt), кроме оговорённых выше, — [Apache 2.0](android/third-party/Apache-2.0.txt).

В APK тексты лицензий лежат в `assets/licenses/`. Лицензии шрифтов JLaTeXMath сохранены в `assets/org/scilab/forge/jlatexmath/fonts/licences/`. Уведомление для списка публичных суффиксов OkHttp находится в `okhttp3/internal/publicsuffix/NOTICE`.

При передаче APK приложи исходники именно этой сборки, инструкции и лицензии. Для скачивания через интернет дай получателям такой же доступ к исходникам без дополнительной платы. Одной ссылки на закрытый репозиторий для посторонних недостаточно. См. [раздел 6 GPLv3](android/LICENSE).

## Распознавание и ответы

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) и [WhisperLive](https://github.com/collabora/WhisperLive) — MIT. Скрипт скачивает WhisperLive отдельно и сохраняет его файл лицензии.
- [llama.cpp](https://github.com/ggml-org/llama.cpp) — MIT. Модель [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) распространяется по Apache 2.0. Для локального запуска используется GGUF от Unsloth.
- [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) и [PaddlePaddle](https://github.com/PaddlePaddle/Paddle) — Apache 2.0.
- [SearXNG](https://github.com/searxng/searxng) запускается отдельно в контейнере. Лицензия AGPL‑3.0.

В репозитории нет весов моделей и контейнера SearXNG. Версии зависимостей и источники загрузки указаны в [uv.lock](uv.lock), [runtime-assets.lock.json](runtime-assets.lock.json) и [конфигурации Android](android/app/build.gradle.kts).
