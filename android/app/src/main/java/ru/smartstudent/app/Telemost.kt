package ru.smartstudent.app

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun rememberMeetingLink(): MutableState<String> {
    val context = LocalContext.current
    val settings = remember(context) { ConnectionSettings(context) }
    val link = remember(settings) { mutableStateOf(settings.meetingUrl) }
    LaunchedEffect(link.value) {
        val value = link.value.trim()
        if (value.isEmpty() || meetingPattern.matches(value)) settings.meetingUrl = value
    }
    return link
}

internal val meetingPattern = Regex("""https://(?:telemost\.(?:360\.)?yandex\.(?:ru|com)/j/[0-9]{6,32}/?|salutejazz\.ru/calls/[a-zA-Z0-9_-]{4,64}/?(?:\?psw=[a-zA-Z0-9_+=%-]{1,256})?)""")

@Composable
internal fun Telemost(session: String, events: List<JSONObject>, api: Api, remoteOnly: Boolean) {
    val state = events.lastOrNull { it.optString("type") == "capture" }?.optJSONObject("payload")
    val images = state?.optJSONArray("images")
    val live = state?.optInt("page") ?: 0
    val title = state?.optString("title").orEmpty()
    val scope = rememberCoroutineScope()
    var link by remember(session) { mutableStateOf(false) }
    var viewer by remember(session, title) { mutableStateOf(false) }
    var preview by remember(session, title, viewer) { mutableIntStateOf(0) }
    Surface(color = MaterialTheme.colorScheme.secondaryContainer, shape = MaterialTheme.shapes.medium) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = { link = true }) { Text("Встреча", fontSize = 13.sp) }
            val label = when {
                live > 0 -> title
                state?.optBoolean("active") == true -> "Звук с ПК · ищу слайд"
                state?.optString("message").orEmpty().isNotBlank() -> state?.optString("message").orEmpty()
                state?.optBoolean("pending") == true -> "Подключаюсь…"
                else -> "Подключить по ссылке ›"
            }
            Text(label, Modifier.weight(1f).clickable { if (live > 0) viewer = true else link = true }
                .padding(vertical = 12.dp), fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (images != null && live > 0) TextButton(onClick = { viewer = true }) {
                Text("$live/${images.length()} ›")
            }
        }
    }
    if (link) {
        val connected = state?.optBoolean("active") == true || state?.optBoolean("pending") == true
        var url by rememberMeetingLink()
        var error by remember { mutableStateOf(false) }
        var sending by remember { mutableStateOf(false) }
        AlertDialog(onDismissRequest = { link = false }, title = { Text("Телемост или Jazz") },
            text = { Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (connected) Text(if (remoteOnly) "Отключить встречу? Микрофон телефона останется выключенным."
                    else "Отключить встречу и вернуться к микрофону телефона?")
                else {
                Text("SmartStudent войдёт с ПК без камеры и микрофона. Получи согласие на расшифровку и захват экрана. " +
                    if (remoteOnly) "Микрофон телефона выключен." else "До подключения слушает телефон.")
                OutlinedTextField(url, { url = it; error = false }, singleLine = true,
                    label = { Text("Ссылка на встречу") }, isError = error)
                }
                if (error) Text("Проверь ссылку и связь с ПК", color = MaterialTheme.colorScheme.error)
            } }, confirmButton = { TextButton(enabled = !sending && (connected || url.isNotBlank()), onClick = {
                sending = true
                scope.launch {
                    try {
                        api.telemost(session, if (connected) "stop" else url.trim())
                        link = false
                    } catch (e: CancellationException) { throw e }
                    catch (_: Exception) { error = true }
                    finally { sending = false }
                }
            }) { Text(if (connected) "Отключить" else "Подключиться") } }, dismissButton = { TextButton({ link = false }) { Text("Закрыть") } })
    }
    if (viewer && images != null && live in 1..images.length()) {
        val page = if (preview in 1..images.length()) preview else live
        AlertDialog(onDismissRequest = { viewer = false },
            title = { Text("$title · $page/${images.length()}", fontSize = 16.sp, maxLines = 2, overflow = TextOverflow.Ellipsis) },
            text = { key(page) { AnswerPicture(api, session, images.getString(page - 1)) } },
            confirmButton = { Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                TextButton({ preview = page - 1 }, enabled = page > 1) { Text("Назад") }
                TextButton({ preview = 0 }) { Text("Сейчас · $live") }
                TextButton({ preview = page + 1 }, enabled = page < images.length()) { Text("Далее") }
            } })
    }
}
