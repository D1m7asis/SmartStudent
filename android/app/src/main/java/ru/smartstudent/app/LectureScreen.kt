package ru.smartstudent.app

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.interaction.collectIsDraggedAsState
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import org.json.JSONObject

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun LectureScreen(lecture: LectureView, canStart: Boolean, api: Api, onStart: () -> Unit, onMeeting: (String) -> Unit,
    onQuestion: suspend (String) -> Boolean, onAnswerNow: suspend () -> Boolean,
    onOverlay: () -> Unit) {
    val events = remember(lecture.events) { coalesceEvents(lecture.events) }
    val transcript = remember(events) {
        projectTranscript(events.filter { it.optString("type") == "transcript" }.map { event ->
            val p = event.optJSONObject("payload") ?: JSONObject()
            TranscriptLine(event.optString("id"), p.optString("text"), p.optBoolean("final"),
                p.optDouble("start", 0.0), p.optDouble("end", 0.0))
        })
    }
    val questions = remember(events, lecture.running) { questionCards(events, lecture.running) }
    val preparation = events.lastOrNull { it.optString("type") == "preparation" }?.optJSONObject("payload")
    val summary = events.lastOrNull { it.optString("type") == "ended" }?.optJSONObject("payload")
    val list = rememberLazyListState()
    val dragged by list.interactionSource.collectIsDraggedAsState()
    var follow by remember(lecture.session) { mutableStateOf(lecture.running) }
    var sheet by remember(lecture.session) { mutableStateOf(false) }
    var predictions by remember(lecture.session) { mutableStateOf(false) }
    var readQuestions by remember(lecture.session) { mutableStateOf(emptySet<String>()) }
    var manual by remember(lecture.session) { mutableStateOf("") }
    var submitting by remember(lecture.session) { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    val ids = questions.map { "${it.optString("id")}:${if (it.optString("type") == "answer") "answer" else "question"}" }.toSet()
    val unread = (ids - readQuestions).size
    val viewportHeight by remember { derivedStateOf { list.layoutInfo.viewportSize.height } }
    LaunchedEffect(dragged) { if (dragged) follow = false }
    LaunchedEffect(list.isScrollInProgress, list.canScrollForward) {
        if (!list.isScrollInProgress && !list.canScrollForward && lecture.running) follow = true
    }
    LaunchedEffect(transcript.lastOrNull(), summary?.toString(), follow, viewportHeight) {
        if (follow) {
            withFrameNanos { }
            if (list.layoutInfo.totalItemsCount > 0) {
                list.scrollToItem(list.layoutInfo.totalItemsCount - 1)
                if (lecture.running && list.canScrollForward) {
                    list.layoutInfo.visibleItemsInfo.lastOrNull()?.let { list.scrollBy(it.size.toFloat()) }
                }
            }
        }
    }
    LaunchedEffect(sheet, ids) { if (sheet) readQuestions = ids }
    val colors = MaterialTheme.colorScheme
    var editing by remember(lecture.session) { mutableStateOf(false) }
    var latest by remember(lecture.session) { mutableIntStateOf(0) }
    fun showLatest() {
        latest++
        predictions = false
        sheet = true
    }
    fun requestAnswer() {
        focus.clearFocus()
        editing = false
        scope.launch {
            if (onAnswerNow()) showLatest()
        }
    }
    if (!lecture.running && events.isEmpty()) {
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(vertical = 16.dp),
            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
            var link by rememberMeetingLink()
            val enabled = canStart && !lecture.stopping
            val valid = meetingPattern.matches(link.trim())
            val jazz = link.trim().startsWith("https://salutejazz.ru/")
            MicArtwork(Modifier.fillMaxWidth().height(112.dp))
            Text("Новая лекция", fontSize = 32.sp, lineHeight = 38.sp, letterSpacing = (-1).sp, fontWeight = FontWeight.Black)
            Text("Вставь ссылку на Телемост или SaluteJazz. Я зайду с компьютера без камеры и микрофона.",
                modifier = Modifier.padding(top = 8.dp, start = 12.dp, end = 18.dp, bottom = 18.dp),
                style = MaterialTheme.typography.bodyMedium, color = colors.onSurfaceVariant, textAlign = TextAlign.Center)
            OutlinedTextField(link, { link = it }, Modifier.fillMaxWidth(), singleLine = true,
                textStyle = MaterialTheme.typography.bodySmall.copy(fontSize = 13.sp),
                label = { Text("Ссылка на встречу") }, shape = RoundedCornerShape(15.dp),
                placeholder = { Text("Телемост или SaluteJazz", fontSize = 14.sp) },
                keyboardOptions = KeyboardOptions(keyboardType = androidx.compose.ui.text.input.KeyboardType.Uri, imeAction = ImeAction.Done),
                trailingIcon = { if (link.isNotEmpty()) IconButton(onClick = { link = "" },
                    modifier = Modifier.semantics { contentDescription = "Очистить ссылку" }) { Glyph(Mark.Close, 18) } })
            if (link.isNotBlank() && !valid) Text("Нужна ссылка Телемоста или SaluteJazz", color = colors.error,
                style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 6.dp))
            Spacer(Modifier.height(12.dp))
            ActionButton(when {
                !canStart -> "Подключаюсь…"
                jazz -> "Начать через Jazz"
                else -> "Начать через Телемост"
            }, Mark.Window,
                enabled && valid, Modifier.fillMaxWidth()) { focus.clearFocus(); onMeeting(link.trim()) }
            OutlinedButton(onClick = onStart, enabled = enabled, shape = RoundedCornerShape(15.dp),
                modifier = Modifier.fillMaxWidth().padding(top = 10.dp).heightIn(min = 48.dp)) {
                Glyph(Mark.Mic, 18)
                Spacer(Modifier.width(8.dp))
                Text("Начать с микрофона телефона")
            }
            Text(if (lecture.status != "Готов к лекции") lecture.status else "Сначала спроси, можно ли расшифровывать речь и сохранять кадры встречи.",
                style = MaterialTheme.typography.bodySmall, color = colors.onSurfaceVariant,
                modifier = Modifier.padding(top = 14.dp), textAlign = TextAlign.Center)
        }
        return
    }
    Column(Modifier.fillMaxSize()) {
        if (!editing || !lecture.running) Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            if (!follow && list.canScrollForward) {
                TextButton(onClick = { follow = true }, contentPadding = PaddingValues(horizontal = 8.dp)) { Text("↓ Вниз") }
                Spacer(Modifier.weight(1f))
            } else {
                Glyph(Mark.Wave, 18, if (lecture.running) colors.tertiary else colors.primary)
                Text(if (lecture.running) "Текст лекции" else "Запись", Modifier.weight(1f).padding(start = 7.dp),
                    fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
            }
            Button(onClick = { focus.clearFocus(); editing = false; predictions = false; sheet = true }, shape = RoundedCornerShape(12.dp),
                colors = ButtonDefaults.buttonColors(containerColor = colors.primaryContainer, contentColor = colors.onPrimaryContainer),
                contentPadding = PaddingValues(horizontal = 12.dp)) {
                Glyph(Mark.Bubble, 16)
                Spacer(Modifier.width(6.dp))
                Text(if (unread > 0) "Ответы · +$unread" else "Ответы · ${questions.size}", fontSize = 13.sp)
            }
            if (lecture.running) IconToggleButton(lecture.overlay, { onOverlay() },
                Modifier.semantics { contentDescription = "Окно поверх приложений" }) {
                Glyph(Mark.Window, 22, if (lecture.overlay) colors.tertiary else colors.onSurfaceVariant)
            }
        }
        if (lecture.running && !editing) {
            Telemost(lecture.session, events, api, lecture.remoteOnly)
            if (lecture.remoteOnly) TextButton(onClick = onStart, enabled = canStart, modifier = Modifier.fillMaxWidth()) {
                Glyph(Mark.Mic, 16)
                Spacer(Modifier.width(6.dp))
                Text("Перейти на микрофон телефона")
            }
        }
        if (!lecture.running) Text(lecture.status, color = colors.onSurfaceVariant,
            style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(bottom = 6.dp))
        Box(Modifier.weight(1f).fillMaxWidth()) {
            LazyColumn(state = list, modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(10.dp),
                contentPadding = PaddingValues(top = 4.dp, bottom = 10.dp)) {
                if (transcript.isEmpty()) item(key = "empty-transcript") {
                    EmptyMessage(Mark.Mic, if (lecture.running) "Жду речь" else "Нет расшифровки",
                        if (lecture.running) "Первые фразы появятся здесь автоматически." else "Сохранённые вопросы можно открыть в ответах.")
                }
                items(transcript, key = { "transcript:${it.id}" }) { line ->
                    val current = lecture.running && line == transcript.lastOrNull()
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("%02d:%02d".format(line.start.toInt() / 60, line.start.toInt() % 60),
                            fontFamily = FontFamily.Monospace, fontSize = 11.sp, lineHeight = 16.sp, letterSpacing = 0.sp,
                            modifier = Modifier.padding(top = 2.dp).widthIn(min = 37.dp),
                            color = if (current) colors.tertiary else colors.outline)
                        Text(line.text, modifier = Modifier.weight(1f), fontSize = 14.sp, lineHeight = 19.sp, letterSpacing = 0.sp,
                            color = if (line.final) colors.onSurface else colors.onSurfaceVariant)
                    }
                }
                items(events.filter { it.optString("type") == "gap" }, key = { "gap:${it.optString("id")}" }) { event ->
                    Text(event.optJSONObject("payload")?.optString("text") ?: "Пропуск аудио",
                        style = MaterialTheme.typography.bodySmall, color = colors.error)
                }
                if (summary != null) item(key = "summary") {
                    Surface(Modifier.fillMaxWidth(), RoundedCornerShape(16.dp), colors.surfaceContainer) {
                        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text("Конспект", fontWeight = FontWeight.Bold, color = colors.primary)
                            AnswerText(if (summary.optBoolean("summarizing")) "Готовится на компьютере. Текст уже сохранён." else summary.optString("summary"), size = 14)
                        }
                    }
                }
            }
            if (list.canScrollBackward) Box(Modifier.fillMaxWidth().height(9.dp)
                .background(Brush.verticalGradient(listOf(colors.surface, colors.surface.copy(alpha = 0f)))))
        }
        if (lecture.running) {
            if (lecture.requestError.isNotEmpty()) Text(lecture.requestError, color = colors.error, style = MaterialTheme.typography.bodySmall)
            if (editing) {
                val requester = remember { FocusRequester() }
                LaunchedEffect(Unit) { requester.requestFocus() }
                fun send() {
                    if (manual.isNotBlank() && !submitting) scope.launch {
                        submitting = true
                        try {
                            if (onQuestion(manual.trim())) {
                                manual = ""
                                if (editing) {
                                    focus.clearFocus()
                                    editing = false
                                    showLatest()
                                }
                            }
                        } finally { submitting = false }
                    }
                }
                OutlinedTextField(manual, { manual = it }, Modifier.fillMaxWidth().focusRequester(requester),
                    textStyle = MaterialTheme.typography.bodyMedium, label = { Text("Уточнить вопрос") },
                    maxLines = 3, readOnly = submitting, shape = RoundedCornerShape(15.dp),
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(onSend = { send() }),
                    trailingIcon = {
                        IconButton(enabled = manual.isNotBlank() && !submitting, onClick = { send() },
                            modifier = Modifier.semantics { contentDescription = "Отправить вопрос" }) {
                            if (submitting) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                            else Glyph(Mark.Send, 22)
                        }
                    })
            }
            Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ActionButton(if (lecture.requesting) "Отправляю…" else "Ответить сейчас", Mark.Spark,
                    lecture.hasSpeech && !lecture.requesting, Modifier.weight(1f), ::requestAnswer)
                FilledTonalButton(onClick = { editing = !editing; if (!editing) focus.clearFocus() },
                    shape = RoundedCornerShape(15.dp), modifier = Modifier.heightIn(min = 48.dp),
                    contentPadding = PaddingValues(horizontal = 12.dp)) {
                    Glyph(if (editing) Mark.Close else Mark.Pen, 16)
                    Spacer(Modifier.width(6.dp))
                    Text(if (editing) "Закрыть" else "Уточнить", fontSize = 13.sp)
                }
            }
        } else ActionButton(if (lecture.stopping) "Сохраняю…" else "Новая лекция", Mark.Wave,
            canStart && !lecture.stopping, Modifier.fillMaxWidth().padding(vertical = 8.dp)) {
            LectureState.view.value = LectureView()
        }
    }
    if (sheet) ModalBottomSheet(onDismissRequest = { sheet = false },
        containerColor = colors.surface, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        dragHandle = { Box(Modifier.padding(top = 10.dp, bottom = 2.dp).size(36.dp, 4.dp)
            .background(colors.outlineVariant, RoundedCornerShape(2.dp))) }) {
        Column(Modifier.fillMaxSize().padding(horizontal = 14.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                TextButton(onClick = { predictions = false }, contentPadding = PaddingValues(horizontal = 6.dp)) {
                    Text("Ответы · ${questions.size}", fontSize = 16.sp, fontWeight = FontWeight.Bold,
                        color = if (predictions) colors.onSurfaceVariant else colors.primary)
                }
                if (preparation != null) TextButton(onClick = { predictions = true },
                    contentPadding = PaddingValues(horizontal = 6.dp)) {
                    Text("Прогноз", fontSize = 14.sp, color = if (predictions) colors.primary else colors.onSurfaceVariant)
                }
                Spacer(Modifier.weight(1f))
                TextButton(onClick = { sheet = false }, contentPadding = PaddingValues(horizontal = 4.dp)) {
                    Text("Свернуть", fontSize = 13.sp, color = colors.onSurfaceVariant)
                    Glyph(Mark.Down, tint = colors.onSurfaceVariant)
                }
            }
            if (lecture.running && lecture.status != "Слушаю лекцию") {
                Text(lecture.status, color = statusColor(lecture.status), style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.padding(start = 6.dp, bottom = 8.dp))
            }
            Box(Modifier.weight(1f)) {
                if (predictions && preparation != null) LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    item { Text(preparation.optString("topic").ifBlank { "Могут спросить" }, style = MaterialTheme.typography.titleMedium) }
                    items(preparation.optJSONArray("questions")?.objects() ?: emptyList()) { q ->
                        Surface(Modifier.fillMaxWidth(), RoundedCornerShape(16.dp), colors.surfaceContainerLow) {
                            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text(q.optString("question"), fontWeight = FontWeight.SemiBold, color = colors.primary,
                                    style = MaterialTheme.typography.bodyMedium)
                                AnswerText(q.optJSONObject("answer")?.optString("short") ?: "", size = 14)
                            }
                        }
                    }
                } else key(latest) { AnswerList(questions, api, lecture.session) }
            }
            if (lecture.running) {
                if (lecture.requestError.isNotEmpty()) Text(lecture.requestError, color = colors.error, style = MaterialTheme.typography.bodySmall)
                ActionButton(if (lecture.requesting) "Отправляю…" else "Ответить сейчас", Mark.Spark,
                    lecture.hasSpeech && !lecture.requesting, Modifier.fillMaxWidth().padding(vertical = 8.dp), ::requestAnswer)
            }
        }
    }
}

@Composable
private fun AnswerList(questions: List<JSONObject>, api: Api, session: String) {
    val list = rememberLazyListState()
    val dragging by list.interactionSource.collectIsDraggedAsState()
    var follow by remember { mutableStateOf(true) }
    var expanded by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    val viewportHeight by remember { derivedStateOf { list.layoutInfo.viewportSize.height } }
    val lastHeight by remember { derivedStateOf {
        val info = list.layoutInfo
        info.visibleItemsInfo.lastOrNull()?.takeIf { it.index == info.totalItemsCount - 1 }?.size
    } }
    LaunchedEffect(dragging) { if (dragging) follow = false }
    LaunchedEffect(questions.lastOrNull()?.toString(), follow, lastHeight, viewportHeight) {
        if (follow && questions.isNotEmpty()) {
            withFrameNanos { }
            list.scrollToItem(questions.lastIndex)
        }
    }
    val colors = MaterialTheme.colorScheme
    Box(Modifier.fillMaxSize()) {
        LazyColumn(state = list, verticalArrangement = Arrangement.spacedBy(8.dp),
            contentPadding = PaddingValues(bottom = 8.dp), modifier = Modifier.fillMaxSize()) {
            if (questions.isEmpty()) item {
                EmptyMessage(Mark.Bubble, "Пока нет ответов", "Когда в лекции прозвучит вопрос, ответ появится здесь.")
            }
            items(questions, key = { it.optString("id") }) { event ->
                val p = event.optJSONObject("payload") ?: JSONObject()
                val id = event.optString("id")
                val short = p.optString("short", p.optString("message", "Ищу ответ…"))
                val explanation = p.optString("explanation").trim()
                val details = explanation.isNotEmpty() && explanation != short.trim()
                val open = expanded == id
                val toggle = if (details) Modifier.clickable(onClickLabel = if (open) "Скрыть объяснение" else "Показать объяснение") {
                    expanded = if (open) "" else id
                    follow = false
                } else Modifier
                Surface(modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp), color = colors.surfaceContainerLow) {
                    Column(toggle.padding(horizontal = 14.dp, vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (p.optString("question").isNotBlank()) Row(verticalAlignment = Alignment.CenterVertically) {
                            AnswerText(p.optString("question"), Modifier.weight(1f), size = 14, color = colors.primary, bold = true)
                            if (details) Box(Modifier.padding(start = 8.dp).rotate(if (open) 180f else 0f)) {
                                Glyph(Mark.Down, 18, colors.primary)
                            }
                        }
                        AnswerText(short)
                        if (event.optString("type") == "question") LinearProgressIndicator(Modifier.fillMaxWidth())
                        if (open && details) AnswerText(explanation, size = 14, color = colors.onSurfaceVariant)
                        if (p.optBoolean("image")) AnswerPicture(api, session, id)
                        val example = p.optString("example").trim()
                        if (example.isNotEmpty() && example != short.trim()) Box {
                            Box(Modifier.matchParentSize()) {
                                Box(Modifier.width(2.dp).fillMaxHeight().background(colors.tertiary, RoundedCornerShape(2.dp)))
                            }
                            AnswerText(example, Modifier.padding(start = 10.dp), size = 13, color = colors.onSurfaceVariant)
                        }
                        if (p.optString("limitation").isNotBlank()) AnswerText(p.optString("limitation"), size = 12, color = colors.error)
                    }
                }
            }
        }
        if (!follow && list.canScrollForward && questions.isNotEmpty()) SmallFloatingActionButton(onClick = {
            follow = true
            scope.launch { list.animateScrollToItem(questions.lastIndex) }
        }, modifier = Modifier.align(Alignment.BottomEnd).padding(8.dp)) { Text("↓ К новым", Modifier.padding(horizontal = 12.dp)) }
    }
}
