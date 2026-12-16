package ru.smartstudent.app

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import org.json.JSONObject

data class LectureView(val session: String = "", val running: Boolean = false,
    val status: String = "Готов к лекции", val events: List<JSONObject> = emptyList(), val cursor: Long = 0,
    val stopping: Boolean = false, val overlay: Boolean = false,
    val requesting: Boolean = false, val requestError: String = "", val remoteOnly: Boolean = false) {
    val hasSpeech get() = events.any { it.optString("type") == "transcript" &&
        it.optJSONObject("payload")?.optString("text")?.isNotBlank() == true }
}

/** Keep the latest version in its original position, including old persisted events. */
fun coalesceEvents(events: List<JSONObject>): List<JSONObject> {
    val result = linkedMapOf<String, JSONObject>()
    events.forEach { event ->
        val key = event.optString("type") + ":" + event.optString("id")
        val previous = result[key]
        if (previous == null || event.optLong("seq") >= previous.optLong("seq")) result[key] = event
    }
    return result.values.toList()
}

fun questionCards(events: List<JSONObject>, live: Boolean): List<JSONObject> = coalesceEvents(events)
    .filter { it.optString("type") in listOf("question", "answer", "answer_error", "answer_cancelled") &&
        (!live || it.optJSONObject("payload")?.optBoolean("historical") != true) }
    .groupBy { it.optString("id") }.values.map { group ->
        // Cancellation of cloud enrichment must not hide an already useful local answer.
        group.lastOrNull { it.optString("type") == "answer" } ?:
            group.lastOrNull { it.optString("type") in listOf("answer_error", "answer_cancelled") } ?: group.last()
    }

object LectureState {
    val view = MutableStateFlow(LectureView())
    suspend fun answerNow(api: Api): Boolean {
        val current = view.value
        if (!current.running || current.requesting || !current.hasSpeech) return false
        if (!view.compareAndSet(current, current.copy(requesting = true, requestError = ""))) return false
        var error = ""
        try {
            api.call("/sessions/${current.session}/answer-now", "POST")
            return view.value.session == current.session && view.value.running
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            error = "Нет подтверждения от ПК. Проверьте связь и список ответов."
            return false
        } finally {
            view.update { if (it.session == current.session) it.copy(requesting = false, requestError = error) else it }
        }
    }

    fun status(text: String) { view.update { it.copy(status = text) } }
    fun event(event: JSONObject) {
        val type = event.optString("type")
        val payload = event.optJSONObject("payload") ?: JSONObject()
        if (type == "status") status(payload.optString("message"))
        if (!event.has("id")) return
        view.update { state ->
            val events = coalesceEvents(state.events + event)
            state.copy(events = events.takeLast(1500), cursor = maxOf(state.cursor, event.optLong("seq")),
                running = if (type == "ended") false else state.running)
        }
    }
}
