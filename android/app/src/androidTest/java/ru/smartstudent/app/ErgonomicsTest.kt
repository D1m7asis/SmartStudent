package ru.smartstudent.app

import android.accessibilityservice.AccessibilityServiceInfo
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Rect
import android.os.Bundle
import android.os.SystemClock
import android.provider.Settings
import android.text.Spanned
import android.view.InputDevice
import android.view.MotionEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.widget.TextView
import androidx.core.view.allViews
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import io.noties.markwon.ext.latex.JLatexAsyncDrawableSpan
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.io.ByteArrayOutputStream
import java.io.File
import java.net.ServerSocket
import java.net.DatagramSocket
import java.net.DatagramPacket
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread

@RunWith(AndroidJUnit4::class)
class ErgonomicsTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val automation = instrumentation.uiAutomation

    private fun nodes(node: AccessibilityNodeInfo?): List<AccessibilityNodeInfo> =
        if (node == null) emptyList() else listOf(node) + (0 until node.childCount).flatMap { nodes(node.getChild(it)) }
    private fun visible(text: String): Boolean {
        if (android.os.Build.VERSION.SDK_INT >= 33) automation.clearCache()
        return nodes(automation.rootInActiveWindow).any { it.text?.toString()?.contains(text) == true && it.isVisibleToUser }
    }
    private fun awaitVisible(text: String, timeout: Long = 5000) {
        val until = SystemClock.uptimeMillis() + timeout
        while (SystemClock.uptimeMillis() < until) {
            if (visible(text)) return
            Thread.sleep(100)
        }
        fail("Text not visible: $text")
    }
    private fun awaitDescription(value: String, overlay: Boolean = false): AccessibilityNodeInfo {
        val until = SystemClock.uptimeMillis() + 6000
        while (SystemClock.uptimeMillis() < until) {
            if (android.os.Build.VERSION.SDK_INT >= 33) automation.clearCache()
            val current = if (overlay) automation.windows.flatMap { nodes(it.root) } else nodes(automation.rootInActiveWindow)
            current.firstOrNull { it.contentDescription?.toString() == value && it.isVisibleToUser }?.let { return it }
            Thread.sleep(100)
        }
        throw AssertionError("Control not found: $value")
    }
    private fun click(text: String) {
        val until = SystemClock.uptimeMillis() + 6000
        while (SystemClock.uptimeMillis() < until) {
            if (android.os.Build.VERSION.SDK_INT >= 33) automation.clearCache()
            val node = nodes(automation.rootInActiveWindow).firstOrNull { it.text?.toString() == text }
            if (node != null) {
                var target: AccessibilityNodeInfo? = node
                while (target != null && !target.isClickable) target = target.parent
                if (target?.performAction(AccessibilityNodeInfo.ACTION_CLICK) == true) { Thread.sleep(500); return }
            }
            Thread.sleep(150)
        }
        fail("Clickable text not found: $text")
    }
    private fun screenshot(name: String) {
        Thread.sleep(400)
        automation.takeScreenshot()?.let { image -> File(context.filesDir, name).outputStream().use { image.compress(Bitmap.CompressFormat.PNG, 100, it) } }
    }
    private fun enterQuestion(value: String) {
        if (android.os.Build.VERSION.SDK_INT >= 33) automation.clearCache()
        val field = nodes(automation.rootInActiveWindow).first { it.isEditable }
        val arguments = Bundle().apply {
            putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, value)
        }
        assertTrue(field.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, arguments))
        awaitVisible(value)
    }
    private fun answer(version: Int) = JSONObject().put("id", "same-question").put("type", "answer").put("seq", version)
        .put("payload", JSONObject().put("question", "Чем первичный ключ отличается от внешнего?")
            .put("short", if (version == 1) "Старая версия" else "Первичный ключ определяет строку, внешний — связывает таблицы.")
            .put("explanation", "Связь между таблицами обеспечивает ссылочную целостность.")
            .put("example", "В заказе customer_id ссылается на id покупателя.")
            .put("basis", JSONArray().put("По материалам"))
            .put("sources", JSONArray().put(JSONObject().put("title", "Скрытый файл.pdf").put("url", "https://example.org/private"))))
    private fun transcript(index: Int) = JSONObject().put("id", "line-$index").put("type", "transcript").put("seq", 100 + index)
        .put("payload", JSONObject().put("text", "Фрагмент $index. Реляционная модель хранит данные в таблицах и задаёт отношения между ними.")
            .put("start", index * 5.0).put("end", index * 5.0 + 4).put("final", true))

    private fun plot(): ByteArray {
        val graph = Bitmap.createBitmap(960, 410, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(graph)
        val pen = Paint(Paint.ANTI_ALIAS_FLAG)
        canvas.drawColor(Color.rgb(25, 32, 53))
        pen.strokeWidth = 2f
        pen.color = Color.rgb(49, 60, 89)
        for (x in 30..930 step 75) canvas.drawLine(x.toFloat(), 22f, x.toFloat(), 384f, pen)
        for (y in 40..380 step 70) canvas.drawLine(30f, y.toFloat(), 930f, y.toFloat(), pen)
        pen.color = Color.rgb(160, 170, 201)
        canvas.drawLine(30f, 320f, 930f, 320f, pen)
        canvas.drawLine(480f, 22f, 480f, 384f, pen)
        pen.textSize = 27f
        canvas.drawText("x", 914f, 353f, pen)
        canvas.drawText("y", 444f, 42f, pen)
        canvas.drawText("0", 449f, 355f, pen)
        val curve = Path()
        for (i in -307..307) {
            val y = 320f - i * i / 320f
            if (i == -307) curve.moveTo(480f + i, y) else curve.lineTo(480f + i, y)
        }
        pen.strokeWidth = 7f
        pen.style = Paint.Style.STROKE
        pen.color = Color.rgb(186, 174, 255)
        canvas.drawPath(curve, pen)
        pen.style = Paint.Style.FILL
        canvas.drawText("y = x²", 56f, 64f, pen)
        pen.color = Color.rgb(104, 225, 202)
        canvas.drawCircle(480f, 320f, 9f, pen)
        return ByteArrayOutputStream().apply { graph.compress(Bitmap.CompressFormat.JPEG, 95, this) }.toByteArray()
    }

    @Test fun historyVersionsAndFollowScrollAndAnswerSheet() = runBlocking {
        val settings = ConnectionSettings(context)
        val savedLink = settings.meetingUrl
        val savedUrl = settings.baseUrl; val savedToken = settings.token
        val server = ServerSocket(0)
        val urgent = AtomicInteger()
        val typed = AtomicInteger()
        val diagram = plot()
        val imageReads = AtomicInteger()
        val sid = "a".repeat(32)
        val qid = "b".repeat(32)
        val history = JSONArray().put(answer(1)).put(answer(2)).put(JSONObject().put("id", "same-question")
            .put("type", "answer_cancelled").put("seq", 3).put("payload", JSONObject().put("message", "Облачное дополнение отменено")))
        val worker = thread(isDaemon = true) {
            while (!server.isClosed) runCatching {
                server.accept().use { socket ->
                    val input = socket.getInputStream().bufferedReader()
                    val request = input.readLine()
                    val path = request.split(' ')[1]
                    while (!input.readLine().isNullOrEmpty()) { }
                    if (path == "/sessions/$sid/images/$qid") {
                        imageReads.incrementAndGet()
                        socket.getOutputStream().apply {
                            write("HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\nContent-Length: ${diagram.size}\r\nConnection: close\r\n\r\n".toByteArray())
                            write(diagram)
                            flush()
                        }
                        return@use
                    }
                    val failFirst = (request.startsWith("POST /sessions/scroll/answer-now ") && urgent.incrementAndGet() == 1) ||
                        (request.startsWith("POST /sessions/scroll/question ") && typed.incrementAndGet() == 1)
                    val body = when {
                        path == "/sessions?active=true" -> "[]"
                        path == "/sessions" -> """{"id":"$sid","started":100}"""
                        path.startsWith("/sessions/history") -> JSONObject().put("events", history).toString()
                        else -> "{}"
                    }.toByteArray()
                    val status = if (failFirst) "503 Unavailable" else "200 OK"
                    socket.getOutputStream().apply { write("HTTP/1.1 $status\r\nContent-Type: application/json\r\nContent-Length: ${body.size}\r\nConnection: close\r\n\r\n".toByteArray()); write(body); flush() }
                }
            }
        }
        settings.meetingUrl = ""
        settings.baseUrl = "http://127.0.0.1:${server.localPort}"; settings.token = "test-only-token-abcdefghijklmnopqrstuvwxyz"
        LectureState.view.value = LectureView()
        val scenario = ActivityScenario.launch(MainActivity::class.java)
        try {
            awaitVisible("Начать через Телемост", 12000)
            awaitVisible("Ссылка на встречу")
            awaitVisible("Начать с микрофона телефона")
            enterQuestion("https://example.org/j/123456789")
            awaitVisible("Нужна ссылка Телемоста")
            enterQuestion("https://salutejazz.ru/calls/abc123?psw=Example")
            awaitVisible("Начать через Jazz")
            screenshot("qa-jazz.png")
            enterQuestion("https://telemost.360.yandex.ru/j/123456789")
            assertFalse(visible("Нужна ссылка Телемоста"))
            awaitVisible("123456789")
            scenario.recreate()
            awaitVisible("123456789")
            assertEquals("https://telemost.360.yandex.ru/j/123456789", settings.meetingUrl)
            screenshot("qa-remembered.png")
            assertTrue(awaitDescription("Очистить ссылку").performAction(AccessibilityNodeInfo.ACTION_CLICK))
            awaitVisible("Ссылка на встречу")
            assertEquals("", settings.meetingUrl)
            assertFalse(visible("Материалы"))
            assertFalse(visible("История"))
            assertFalse(visible("Новый курс"))
            screenshot("qa-start.png")
            click("Связь")
            awaitVisible("Найти компьютер")
            assertFalse(visible("Tailscale"))
            assertFalse(visible("Локальная сеть / VPN"))
            assertTrue(awaitDescription("Закрыть").performAction(AccessibilityNodeInfo.ACTION_CLICK))
            awaitVisible("Начать")
            val api = Api(settings.baseUrl, settings.token)
            assertEquals(sid, api.startLecture().getString("id"))
            val saved = api.history("history")
            scenario.onActivity { LectureState.view.value = saved }
            assertEquals(1, LectureState.view.value.events.count { it.optString("type") == "answer" })
            click("Ответы · +1")
            awaitVisible("Первичный ключ определяет строку")
            awaitVisible("В заказе customer_id")
            assertFalse(visible("Старая версия"))
            click("Чем первичный ключ отличается от внешнего?")
            awaitVisible("Связь между таблицами")
            assertFalse(visible("По материалам"))
            assertFalse(visible("Скрытый файл"))
            assertFalse(visible("example.org"))
            assertFalse(visible("источники"))
            assertEquals("Скрытый файл.pdf", LectureState.view.value.events.first { it.optString("type") == "answer" }
                .getJSONObject("payload").getJSONArray("sources").getJSONObject(0).getString("title"))
            screenshot("qa-answer-sheet.png")
            click("Свернуть")
            scenario.onActivity {
                LectureState.view.value = LectureView(session = "scroll", running = true, status = "Слушаю лекцию",
                    events = (0..60).map { transcript(it) } + answer(2))
            }
            Thread.sleep(1200)
            assertTrue("Live view follows latest transcript", visible("Фрагмент 60."))
            val bounds = Rect()
            nodes(automation.rootInActiveWindow).first { it.isScrollable }.getBoundsInScreen(bounds)
            val down = SystemClock.uptimeMillis()
            for (i in 0..20) {
                val event = MotionEvent.obtain(down, down + i * 20L,
                    when (i) { 0 -> MotionEvent.ACTION_DOWN; 20 -> MotionEvent.ACTION_UP; else -> MotionEvent.ACTION_MOVE },
                    bounds.exactCenterX(), bounds.top + bounds.height() * (0.2f + i * 0.03f), 0)
                event.source = InputDevice.SOURCE_TOUCHSCREEN
                automation.injectInputEvent(event, true); event.recycle(); Thread.sleep(20)
            }
            Thread.sleep(600)
            scenario.onActivity { LectureState.event(transcript(61)) }
            Thread.sleep(700)
            assertFalse("Reading older transcript pauses follow", visible("Фрагмент 61."))
            screenshot("qa-reading-paused.png")
            click("↓ Вниз")
            scenario.onActivity { LectureState.event(transcript(62)) }
            Thread.sleep(800)
            assertTrue("Jump to bottom resumes follow", visible("Фрагмент 62."))
            screenshot("qa-lecture.png")
            click("Встреча")
            awaitVisible("Подключиться")
            screenshot("qa-remote.png")
            click("Закрыть")
            click("Ответить сейчас")
            awaitVisible("Нет подтверждения от ПК")
            click("Ответить сейчас")
            awaitVisible("Ответы · 1")
            awaitVisible("Первичный ключ определяет строку")
            assertEquals(2, urgent.get())
            assertFalse(visible("Нет подтверждения от ПК"))
            click("Свернуть")
            click("Уточнить")
            awaitVisible("Уточнить вопрос")
            Thread.sleep(650)
            awaitVisible("Ответить сейчас")
            awaitVisible("Стоп")
            awaitVisible("Фрагмент 62.")
            screenshot("qa-typing.png")
            enterQuestion("Поясни на примере")
            click("Ответить сейчас")
            awaitVisible("Первичный ключ определяет строку")
            assertEquals(3, urgent.get())
            click("Свернуть")
            awaitVisible("Уточнить")
            assertFalse(visible("Уточнить вопрос"))
            click("Уточнить")
            awaitVisible("Поясни на примере")
            assertTrue(awaitDescription("Отправить вопрос").performAction(AccessibilityNodeInfo.ACTION_CLICK))
            awaitVisible("Вопрос не отправлен")
            awaitVisible("Поясни на примере")
            assertTrue(awaitDescription("Отправить вопрос").performAction(AccessibilityNodeInfo.ACTION_CLICK))
            awaitVisible("Первичный ключ определяет строку")
            assertEquals(2, typed.get())
            click("Свернуть")
            assertFalse(visible("Вопрос не отправлен"))
            showExampleLecture(scenario)
            awaitVisible("Какой тип связи")
            screenshot("qa-text.png")
            click("Ответы · +4")
            awaitVisible("У одного клиента может быть несколько заказов")
            assertFalse(visible("По материалам"))
            screenshot("qa-answers.png")
            click("Свернуть")
            val formula = JSONObject().put("id", qid).put("type", "answer").put("payload", JSONObject()
                .put("question", "Где у параболы минимум?")
                .put("short", "**В вершине** при \$x=0\$. Производная меняет знак с минуса на плюс.\n\n\\[f(x)=x^2,\\qquad f'(x)=2x\\]")
                .put("example", "При \$x=\\frac{1}{2}\$ получаем \$f(x)=\\frac{1}{4}\$.")
                .put("explanation", "1. Найдите производную.\n2. Решите уравнение.\n\n[Проверка](https://example.org/proof) по знаку.")
                .put("image", true))
            scenario.onActivity {
                LectureState.view.value = LectureView(session = sid, running = true, status = "Чат Codex на связи",
                    events = listOf(transcript(1), formula))
            }
            awaitVisible("Ответы · +1")
            assertEquals(0, imageReads.get())
            click("Ответы · +1")
            awaitVisible("В вершине")
            click("Где у параболы минимум?")
            awaitVisible("Найдите производную")
            awaitVisible("Проверка по знаку")
            assertFalse(visible("**"))
            assertFalse(visible("example.org"))
            val image = awaitDescription("Увеличить иллюстрацию")
            assertEquals(1, imageReads.get())
            // ModalBottomSheet has its own window. Text alone also passes on raw TeX fallback.
            if (android.os.Build.VERSION.SDK_INT >= 29) {
                val deadline = SystemClock.uptimeMillis() + 8000
                var rendered = 0
                do {
                    instrumentation.runOnMainSync {
                        rendered = android.view.inspector.WindowInspector.getGlobalWindowViews()
                            .asSequence().flatMap { it.allViews }.filterIsInstance<TextView>().sumOf { view ->
                                val text = view.text as? Spanned ?: return@sumOf 0
                                text.getSpans(0, text.length, JLatexAsyncDrawableSpan::class.java)
                                    .count { it.drawable.hasResult() && !it.drawable.bounds.isEmpty }
                            }
                    }
                    if (rendered == 4) break
                    Thread.sleep(100)
                } while (SystemClock.uptimeMillis() < deadline)
                assertEquals("Inline, display and two fraction formulas", 4, rendered)
            }
            screenshot("qa-math.png")
            assertTrue(image.performAction(AccessibilityNodeInfo.ACTION_CLICK))
            awaitDescription("Иллюстрация к ответу")
            screenshot("qa-image.png")
            click("Закрыть")
            click("Ответить сейчас")
            awaitVisible("Где у параболы минимум?")
            click("Свернуть")

            scenario.onActivity {
                LectureState.event(JSONObject().put("id", "live").put("type", "capture")
                    .put("payload", JSONObject().put("title", "Математика").put("page", 1)
                        .put("images", JSONArray().put(qid).put(qid))))
            }
            awaitVisible("Математика")
            click("Математика")
            awaitVisible("Математика · 1/2")
            click("Далее")
            awaitVisible("Математика · 2/2")
            awaitDescription("Увеличить иллюстрацию")
            screenshot("qa-slides.png")
            click("Сейчас · 1")
            awaitVisible("Математика · 1/2")
            instrumentation.sendKeyDownUpSync(android.view.KeyEvent.KEYCODE_BACK)
            awaitVisible("Стоп")
        } finally {
            scenario.close(); server.close(); worker.join(1000)
            settings.meetingUrl = savedLink
            settings.baseUrl = savedUrl; settings.token = savedToken
            LectureState.view.value = LectureView()
        }
    }

    private fun showExampleLecture(scenario: ActivityScenario<MainActivity>) {
        val lines = listOf(
            "Сегодня разберём, как спроектировать базу данных для интернет-магазина.",
            "Начнём с покупателей. Для каждого нам нужно хранить имя и адрес электронной почты.",
            "Имя не подходит в качестве ключа. В магазине могут зарегистрироваться два человека с одинаковым именем.",
            "Поэтому дадим каждому покупателю уникальный номер. Назовём его id.",
            "Теперь добавим вторую таблицу для заказов. У заказа есть номер, дата и сумма.",
            "Нам нужно знать, кто сделал заказ. Можно скопировать в заказ имя и адрес покупателя.",
            "Но что произойдёт при смене адреса? Придётся найти и исправить все копии.",
            "Вместо этого в таблице заказов сохраним только номер покупателя — внешний ключ.",
            "Посмотрим на схему. Анна сделала три заказа, а Борис пока ни одного.",
            "Каждый из этих заказов принадлежит одному покупателю. Какой тип связи мы получили?"
        ).mapIndexed { index, text -> transcript(index).apply { getJSONObject("payload").put("text", text) } }
        fun reply(id: String, question: String, short: String, example: String) = JSONObject().put("id", id)
            .put("type", "answer").put("payload", JSONObject().put("question", question).put("short", short).put("example", example))
        val cards = listOf(
            reply("id", "Почему нельзя взять имя за ключ?", "Ключ должен быть уникальным. У двух покупателей могут совпасть и имя, и фамилия.",
                "Однофамильцам присвоим разные номера, например 42 и 57."),
            reply("copy", "Зачем разделять данные на таблицы?", "Чтобы хранить каждый факт в одном месте и избежать расхождений при обновлении.",
                "Покупатель сменил почту — достаточно изменить одну строку."),
            answer(2),
            reply("type", "Как связаны покупатели и заказы?", "Один ко многим. У одного клиента может быть несколько заказов, у каждого заказа один клиент.",
                "Анна → заказы № 105, 106 и 108.")
        )
        scenario.onActivity {
            LectureState.view.value = LectureView(session = "example", running = true,
                status = "Чат Codex на связи", events = lines + cards)
        }
    }

    @Test fun floatingWindowCollapsesAndExpandsOverHome() {
        assertTrue("Grant SYSTEM_ALERT_WINDOW app-op on test emulator", Settings.canDrawOverlays(context))
        val info = automation.serviceInfo
        info.flags = info.flags or AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS
        automation.serviceInfo = info
        val urgent = AtomicInteger()
        val overlay = AnswerOverlay(context) { urgent.incrementAndGet() }
        try {
            automation.executeShellCommand("input keyevent KEYCODE_HOME").close()
            instrumentation.runOnMainSync { overlay.render(LectureView(session = "overlay", running = true, overlay = true, events = listOf(transcript(1), answer(2)))) }
            val header = awaitDescription("Развернуть окно ответов", overlay = true)
            assertTrue(header.performAction(AccessibilityNodeInfo.ACTION_CLICK))
            awaitDescription("Переместить окно ответов", overlay = true)
            Thread.sleep(600)
            assertTrue(automation.windows.flatMap { nodes(it.root) }.any { it.text?.toString()?.contains("Первичный ключ определяет строку") == true })
            val content = automation.windows.flatMap { nodes(it.root) }
            assertTrue(content.any { it.text?.toString()?.contains("В заказе customer_id") == true })
            assertFalse(content.any { it.text?.toString()?.contains("По материалам") == true })
            screenshot("qa-floating-window.png")
            val button = automation.windows.flatMap { nodes(it.root) }.first { it.text?.toString() == "Ответить сейчас" }
            assertTrue(button.performAction(AccessibilityNodeInfo.ACTION_CLICK))
            instrumentation.waitForIdleSync()
            assertEquals(1, urgent.get())
            assertTrue(content.first { it.text?.toString() == "Свернуть" }.performAction(AccessibilityNodeInfo.ACTION_CLICK))
            Thread.sleep(400)
            assertTrue(automation.windows.flatMap { nodes(it.root) }.any {
                it.contentDescription?.toString() == "Развернуть окно ответов"
            })
        } finally { instrumentation.runOnMainSync { overlay.close() } }
    }

    @Test fun discoversDirectVpnPeerOverUdpWithoutSendingToken() = runBlocking {
        DatagramSocket(8001).use { socket ->
            socket.soTimeout = 5000
            var request = ""
            val responder = thread(isDaemon = true) {
                runCatching {
                    val packet = DatagramPacket(ByteArray(2048), 2048)
                    socket.receive(packet)
                    request = String(packet.data, 0, packet.length)
                    val data = """{"service":"smartstudent","protocol":1,"name":"Тестовый ПК","port":8000}""".toByteArray()
                    socket.send(DatagramPacket(data, data.size, packet.address, packet.port))
                }
            }
            val computers = ServerDiscovery.scan("http://127.0.0.1:8000")
            responder.join(6000)
            assertEquals("SMARTSTUDENT_DISCOVER_V1", request)
            assertTrue("Discovery response reaches Android scanner", computers.any { it.name == "Тестовый ПК" })
        }
    }
}
