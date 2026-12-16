package ru.smartstudent.app

data class TranscriptLine(val id: String, val text: String, val final: Boolean,
    val start: Double, val end: Double)

private fun normalizedTranscript(text: String) = text.lowercase().replace('ё', 'е')
    .replace(Regex("[^\\p{L}\\p{N}]+"), " ").trim()

/** Collapse overlapping ASR revisions; preserve genuine repetitions at later timestamps. */
fun projectTranscript(lines: List<TranscriptLine>): List<TranscriptLine> {
    val result = mutableListOf<TranscriptLine>()
    val texts = mutableListOf<String>()
    val identities = mutableMapOf<String, Int>()
    lines.forEach { line ->
        val text = normalizedTranscript(line.text)
        var index = identities[line.id] ?: -1
        if (index < 0) for (candidate in result.lastIndex downTo maxOf(0, result.size - 12)) {
            val old = result[candidate]
            val overlap = minOf(old.end, line.end) - maxOf(old.start, line.start) > 0.15 || kotlin.math.abs(old.start - line.start) < 0.2
            if (!overlap) continue
            val previous = texts[candidate]
            if (previous == text || ((minOf(previous.length, text.length) >= 12 || (!old.final && minOf(previous.length, text.length) >= 2)) &&
                (previous.startsWith(text) || text.startsWith(previous)))) {
                index = candidate; break
            }
        }
        if (index < 0) {
            identities[line.id] = result.size; result.add(line); texts.add(text)
        } else {
            identities[line.id] = index
            if (!result[index].final || line.final) { result[index] = line.copy(id = result[index].id); texts[index] = text }
        }
    }
    return result
}
