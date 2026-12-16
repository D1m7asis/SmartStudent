package ru.smartstudent.app

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.IBinder
import android.os.PowerManager
import android.os.SystemClock
import android.os.Handler
import android.os.Looper
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.update
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString.Companion.toByteString
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicBoolean

class LectureService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val active = AtomicBoolean(false)
    private val stopping = AtomicBoolean(false)
    private val buffer = AudioBuffer()
    private var api: Api? = null
    private var session = ""
    private var socket: WebSocket? = null
    private var startedMs = 0L
    private var recorder: AudioRecord? = null
    private var wakeLock: PowerManager.WakeLock? = null
    private val sendLock = Any()
    private var ready = false
    private var sentThrough = -1L
    private var retry: Job? = null
    private var capture: Job? = null
    private var overlay: AnswerOverlay? = null
    private var notificationAnswers = -1

    override fun onCreate() {
        super.onCreate()
        overlay = AnswerOverlay(this) { api?.let { client -> scope.launch { LectureState.answerNow(client) } } }
        scope.launch(Dispatchers.Main.immediate) {
            LectureState.view.collect { state ->
                overlay?.render(state)
                if (state.running && state.session == session) {
                    val count = state.events.count { it.optString("type") == "answer" }
                    if (count != notificationAnswers) {
                        notificationAnswers = count
                        getSystemService(NotificationManager::class.java).notify(1,
                            notification(if (state.remoteOnly) "Встреча · ответов: $count" else "Слушаю лекцию · ответов: $count"))
                    }
                }
            }
        }
    }

    private fun notification(text: String): android.app.Notification {
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(this, 1, Intent(this, LectureService::class.java).setAction("STOP"), PendingIntent.FLAG_IMMUTABLE)
        return NotificationCompat.Builder(this, "lecture").setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle("Умный студент").setContentText(text).setContentIntent(open).setOngoing(true)
            .addAction(android.R.drawable.ic_media_pause, "Остановить", stop).build()
    }

    override fun onBind(intent: Intent?): IBinder? = null
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == "STOP") { stopLecture(); return START_NOT_STICKY }
        if (intent?.action == "MIC") {
            if (active.get() && session == intent.getStringExtra("session") && recorder == null) {
                try {
                    openMicrophone()
                    LectureState.view.update { it.copy(remoteOnly = false, status = "Микрофон телефона") }
                    captureAudio()
                } catch (_: Exception) {
                    recorder?.release()
                    recorder = null
                    LectureState.status("Микрофон недоступен. Проверьте разрешение.")
                }
            }
            return START_NOT_STICKY
        }
        if (active.get() || stopping.get()) return START_NOT_STICKY
        val settings = ConnectionSettings(this)
        try { api = Api(settings.baseUrl, settings.token) }
        catch (_: Exception) { LectureState.status("Проверьте настройки подключения"); stopSelf(); return START_NOT_STICKY }
        session = intent?.getStringExtra("session") ?: ""
        if (session.isBlank()) { stopSelf(); return START_NOT_STICKY }
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel("lecture", "Запись лекции", NotificationManager.IMPORTANCE_LOW))
        val remote = intent?.getBooleanExtra("remoteOnly", false) == true
        startedMs = intent?.getLongExtra("startedMs", System.currentTimeMillis()) ?: System.currentTimeMillis()
        try {
            if (remote) {
                val type = if (android.os.Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC else 0
                ServiceCompat.startForeground(this, 1, notification("Встреча · микрофон телефона выключен"), type)
            } else openMicrophone()
            wakeLock = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "SmartStudent:Lecture").apply { acquire(3 * 60 * 60 * 1000L) }
        } catch (_: Exception) {
            LectureState.status(if (remote) "Не удалось запустить встречу" else "Микрофон недоступен. Разрешите запись и начните из открытого приложения.")
            stopLecture(); return START_NOT_STICKY
        }
        active.set(true)
        val overlayEnabled = getSharedPreferences("connection", MODE_PRIVATE).getBoolean("overlay", false)
        LectureState.view.value = LectureView(session = session, running = true, status = "Подключение…", overlay = overlayEnabled, remoteOnly = remote)
        getSharedPreferences("session", MODE_PRIVATE).edit().putString("active", session).apply()
        if (!remote) captureAudio()
        connect()
        scope.launch { delay(3 * 60 * 60 * 1000L); if (active.get()) stopLecture() }
        return START_NOT_STICKY
    }

    private fun openMicrophone() {
        val type = if (android.os.Build.VERSION.SDK_INT >= 30) ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE else 0
        ServiceCompat.startForeground(this, 1, notification("Микрофон телефона активен"), type)
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) error("mic")
        val min = AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        recorder = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, 16000,
            AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(min, 32000))
        check(recorder?.state == AudioRecord.STATE_INITIALIZED)
        recorder?.startRecording()
        check(recorder?.recordingState == AudioRecord.RECORDSTATE_RECORDING)
    }

    private fun captureAudio() {
        val started = SystemClock.elapsedRealtime()
        val recordingOffset = (System.currentTimeMillis() - startedMs).coerceAtLeast(0)
        capture = scope.launch {
            var sequence = 0L
            val data = ByteArray(8000) // 250 ms at 16 kHz, 16 bit.
            while (active.get()) {
                val count = recorder?.read(data, 0, data.size, AudioRecord.READ_BLOCKING) ?: -1
                if (count <= 0) { LectureState.status("Запись прервана системой"); stopLecture(); break }
                val time = recordingOffset + (SystemClock.elapsedRealtime() - started - count / 32).coerceAtLeast(0)
                buffer.add(AudioPacket(sequence++, time, data.copyOf(count)))
                flush()
            }
        }
    }

    private fun flush() = synchronized(sendLock) {
        if (!ready || !active.get()) return@synchronized
        val ws = socket ?: return@synchronized
        for (packet in buffer.pending(sentThrough)) {
            if (ws.queueSize() > 256000) break
            if (!ws.send(packet.wire().toByteString())) break
            sentThrough = packet.sequence
        }
    }

    private fun connect() {
        if (!active.get()) return
        val client = api ?: return
        val cursor = LectureState.view.value.cursor
        val request = client.request("/sessions/$session/stream?view=compact&after=$cursor").build()
        socket = client.client.newWebSocket(request, object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) {
                if (webSocket != socket) return
                try {
                    val event = JSONObject(text)
                    val payload = event.optJSONObject("payload") ?: JSONObject()
                    when (event.optString("type")) {
                        "ready" -> synchronized(sendLock) {
                            sentThrough = payload.optLong("last_seq", -1)
                            buffer.acknowledge(sentThrough)
                            ready = true
                            LectureState.status(if (LectureState.view.value.remoteOnly) "Микрофон телефона выключен" else "Слушаю лекцию")
                            flush()
                        }
                        "ack" -> { buffer.acknowledge(payload.getLong("seq")); flush() }
                        "ended" -> { LectureState.event(event); stopLecture() }
                        else -> LectureState.event(event)
                    }
                } catch (_: Exception) { LectureState.status("Некорректное событие сервера") }
            }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) { reconnect(webSocket) }
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (code == 4404 || code == 4401) { LectureState.status("Лекция завершена или токен недействителен"); stopLecture() }
                else reconnect(webSocket)
            }
        })
    }

    private fun reconnect(failed: WebSocket) {
        if (failed != socket || !active.get()) return
        synchronized(sendLock) { ready = false }
        LectureState.status(if (LectureState.view.value.remoteOnly) "Нет связи. Переподключаюсь…" else "Нет связи. Сохраняю последние 60 секунд и переподключаюсь…")
        retry?.cancel()
        retry = scope.launch { delay(2000); connect() }
    }

    private fun stopLecture() {
        if (!stopping.compareAndSet(false, true)) return
        active.set(false)
        retry?.cancel()
        LectureState.view.update { if (it.session == session) it.copy(running = false, stopping = true, status = "Запись остановлена · сохраняю лекцию…") else it }
        overlay?.close()
        stopForeground(STOP_FOREGROUND_REMOVE)
        scope.launch {
            runCatching { recorder?.stop() }
            capture?.join()
            runCatching {
                val result = withTimeout(6000) { api?.call("/sessions/$session/stop", "POST") }
                val summary = result?.let { JSONObject(it).optString("summary") }.orEmpty()
                // HTTP can finish before the last WebSocket event reaches the phone.
                if (summary.isNotBlank() && LectureState.view.value.session == session) {
                    LectureState.event(JSONObject().put("type", "ended").put("id", "$session-ended")
                        .put("payload", JSONObject().put("summary", summary)))
                }
            }.onFailure { LectureState.status("Запись остановлена. Сервер недоступен, лекция завершится после тайм-аута.") }
            getSharedPreferences("session", MODE_PRIVATE).edit().remove("active").apply()
            LectureState.view.update { if (it.session == session) it.copy(running = false, stopping = false,
                status = if (it.status.contains("недоступен")) it.status else "Лекция сохранена") else it.copy(stopping = false) }
            Handler(Looper.getMainLooper()).post { stopSelf() }
        }
    }

    override fun onDestroy() {
        active.set(false)
        socket?.cancel()
        runCatching { recorder?.stop() }
        recorder?.release()
        overlay?.close()
        if (wakeLock?.isHeld == true) wakeLock?.release()
        scope.cancel()
        LectureState.view.update { it.copy(running = false, stopping = false) }
        super.onDestroy()
    }
}
