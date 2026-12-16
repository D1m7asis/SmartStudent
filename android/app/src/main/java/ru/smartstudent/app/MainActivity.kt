package ru.smartstudent.app

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.unit.sp
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.launch
import kotlinx.coroutines.CancellationException
import org.json.JSONArray
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(colorScheme = StudentColors) {
                Surface(Modifier.fillMaxSize()) { StudentApp() }
            }
        }
    }
}

fun JSONArray.objects(): List<JSONObject> = (0 until length()).map { getJSONObject(it) }

@Composable
fun StudentApp() {
    val context = LocalContext.current
    val settings = remember { ConnectionSettings(context) }
    val scope = rememberCoroutineScope()
    val lecture by LectureState.view.collectAsStateWithLifecycle()
    var url by remember { mutableStateOf(settings.baseUrl) }
    var token by remember { mutableStateOf(settings.token) }
    var api by remember { mutableStateOf(runCatching { Api(url, token) }.getOrNull()) }
    var showSettings by remember { mutableStateOf(api == null) }
    var error by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val preferences = remember { context.getSharedPreferences("connection", android.content.Context.MODE_PRIVATE) }
    var scanning by remember { mutableStateOf(false) }
    var discovered by remember { mutableStateOf(emptyList<DiscoveredServer>()) }
    var scanMessage by remember { mutableStateOf("") }
    val overlayPermission = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        val enabled = Settings.canDrawOverlays(context)
        preferences.edit().putBoolean("overlay", enabled).apply()
        LectureState.view.value = LectureState.view.value.copy(overlay = enabled)
        if (!enabled) error = "Разрешите показ поверх других приложений, чтобы включить плавающее окно."
    }

    fun toggleOverlay() {
        if (lecture.overlay) {
            preferences.edit().putBoolean("overlay", false).apply()
            LectureState.view.value = LectureState.view.value.copy(overlay = false)
        } else if (Settings.canDrawOverlays(context)) {
            preferences.edit().putBoolean("overlay", true).apply()
            LectureState.view.value = LectureState.view.value.copy(overlay = true)
        } else {
            runCatching { overlayPermission.launch(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:${context.packageName}"))) }
                .onFailure { error = "Откройте настройки Android → Приложения → Специальный доступ → Поверх других приложений." }
        }
    }

    fun action(block: suspend () -> Unit) {
        scope.launch {
            busy = true
            try { error = ""; block() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.message ?: "Не удалось выполнить действие" }
            finally { busy = false }
        }
    }

    fun start(meeting: String? = null) = action {
        val client = api ?: error("Настройте сервер")
        if (meeting == null && lecture.running && lecture.remoteOnly) {
            val sid = lecture.session
            client.telemost(sid, "stop")
            context.startService(Intent(context, LectureService::class.java)
                .setAction("MIC").putExtra("session", sid))
            return@action
        }
        val session = client.startLecture()
        val id = session.getString("id")
        try {
            if (meeting != null) client.telemost(id, meeting)
            ContextCompat.startForegroundService(context, Intent(context, LectureService::class.java)
                .putExtra("session", id).putExtra("remoteOnly", meeting != null)
                .putExtra("startedMs", (session.getDouble("started") * 1000).toLong()))
        } catch (e: Exception) {
            kotlinx.coroutines.withContext(kotlinx.coroutines.NonCancellable) {
                runCatching { client.call("/sessions/$id/stop", "POST") }.exceptionOrNull()?.let(e::addSuppressed)
            }
            throw e
        }
    }

    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { grants ->
        if (grants[Manifest.permission.RECORD_AUDIO] == true) start()
        else error = "Для лекции нужно разрешение на микрофон"
    }
    val colors = MaterialTheme.colorScheme
    if (showSettings) AlertDialog(onDismissRequest = { if (api != null) showSettings = false },
        properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false),
        modifier = Modifier.safeDrawingPadding().widthIn(max = 450.dp).fillMaxWidth().padding(horizontal = 14.dp),
        containerColor = colors.surfaceContainerLow, shape = RoundedCornerShape(24.dp),
        title = { Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Image(painterResource(R.drawable.ic_student), null, Modifier.size(32.dp))
            Text("Подключение к ПК", Modifier.weight(1f), fontSize = 18.sp, lineHeight = 22.sp, fontWeight = FontWeight.Bold)
            if (api != null) IconButton(onClick = { showSettings = false },
                modifier = Modifier.semantics { contentDescription = "Закрыть" }) { Glyph(Mark.Close, 20) }
        } },
        text = { Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Найдите компьютер в своей сети или введите его адрес.", style = MaterialTheme.typography.bodyMedium)
            FilledTonalButton(modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp),
                enabled = !scanning && !lecture.running, onClick = {
                scope.launch {
                    scanning = true; scanMessage = "Ищу ПК в доступных сетях…"
                    try {
                        discovered = ServerDiscovery.scan(url)
                        scanMessage = if (discovered.isEmpty()) "ПК не найден. Проверьте, что сервер запущен, или укажите адрес вручную." else "Выберите компьютер"
                    } catch (e: CancellationException) { throw e }
                    catch (_: Exception) { scanMessage = "Поиск недоступен. Введите локальный IP компьютера вручную." }
                    finally { scanning = false }
                }
            }) { Text(if (scanning) "Поиск…" else "Найти компьютер") }
            if (scanning) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (scanMessage.isNotBlank()) Text(scanMessage, style = MaterialTheme.typography.bodySmall)
            discovered.forEach { server -> TextButton(onClick = { url = server.url }) { Text("${server.name}\n${server.url}") } }
            OutlinedTextField(url, { url = it }, Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp),
                label = { Text("Адрес компьютера", fontSize = 14.sp) },
                placeholder = { Text("http://192.168.1.10:8000", fontSize = 14.sp) },
                singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
            if (url.trim().startsWith("http://")) Text("HTTP не шифрует звук и токен. Используйте только в доверенной сети.",
                color = colors.error, style = MaterialTheme.typography.bodySmall)
            OutlinedTextField(token, { token = it }, Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp),
                label = { Text("Токен приложения", fontSize = 14.sp) }, singleLine = true,
                visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password))
            Text("Токен хранится в файле .env на ПК.", style = MaterialTheme.typography.bodySmall)
            if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
        } },
        confirmButton = { ActionButton(if (busy) "Подключаю…" else "Подключить", Mark.Server,
            !busy && !lecture.running, Modifier.fillMaxWidth()) { action {
            val candidate = Api(url.trim(), token.trim())
            candidate.call("/health")
            settings.baseUrl = url.trim(); settings.token = token.trim(); api = candidate; showSettings = false
        } } })

    val client = api ?: return

    Column(Modifier.fillMaxSize().safeDrawingPadding().padding(horizontal = 16.dp)) {
        Row(Modifier.fillMaxWidth().padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Image(painterResource(R.drawable.ic_student), null, Modifier.size(36.dp))
            if (lecture.running) {
                Column(Modifier.weight(1f)) {
                    Text("Лекция", fontWeight = FontWeight.Bold, fontSize = 17.sp)
                    Text(lecture.status, color = statusColor(lecture.status),
                        style = MaterialTheme.typography.bodySmall)
                }
                Button(onClick = { context.startService(Intent(context, LectureService::class.java).setAction("STOP")) },
                    shape = RoundedCornerShape(13.dp), contentPadding = PaddingValues(horizontal = 14.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = colors.error.copy(alpha = 0.13f), contentColor = colors.error)) {
                    Box(Modifier.size(10.dp).background(colors.error, RoundedCornerShape(3.dp)))
                    Spacer(Modifier.width(7.dp))
                    Text("Стоп", fontWeight = FontWeight.SemiBold)
                }
            } else {
                Text("Умный студент", modifier = Modifier.weight(1f), fontSize = 19.sp, fontWeight = FontWeight.Bold)
                TextButton(onClick = { showSettings = true }, contentPadding = PaddingValues(horizontal = 6.dp)) {
                    Glyph(Mark.Server, 17)
                    Spacer(Modifier.width(6.dp))
                    Text("Связь", fontSize = 13.sp)
                }
            }
        }
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(vertical = 8.dp))
        LectureScreen(lecture, canStart = !busy, api = client, onStart = {
            if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) start()
            else permission.launch(if (android.os.Build.VERSION.SDK_INT >= 33) arrayOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS) else arrayOf(Manifest.permission.RECORD_AUDIO))
        }, onMeeting = { start(it) }, onQuestion = { text ->
            try {
                error = ""
                client.call("/sessions/${lecture.session}/question", "POST", JSONObject().put("text", text))
                true
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                error = "Вопрос не отправлен. Проверьте связь с ПК."
                false
            }
        },
            onAnswerNow = { LectureState.answerNow(client) },
            onOverlay = { toggleOverlay() })
    }
}

@Composable
internal fun EmptyMessage(icon: Mark, title: String, hint: String) {
    Column(Modifier.fillMaxWidth().padding(top = 48.dp, start = 18.dp, end = 18.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Glyph(icon, 30, MaterialTheme.colorScheme.primary)
        Text(title, fontWeight = FontWeight.SemiBold)
        Text(hint, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
            textAlign = androidx.compose.ui.text.style.TextAlign.Center)
    }
}
