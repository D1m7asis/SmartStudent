package ru.smartstudent.app

import org.junit.Assert.*
import org.junit.Test

class TranscriptProjectionTest {
    @Test fun overlappingRevisionsCollapseButLaterRepeatsRemain() {
        val result = projectTranscript(listOf(
            TranscriptLine("partial", "Мы тянули время и ждали…", false, 1.0, 3.0),
            TranscriptLine("final", "Мы тянули время и ждали результата.", true, 1.2, 4.0),
            TranscriptLine("duplicate", "Мы тянули время и ждали результата.", true, 1.4, 4.0),
            TranscriptLine("later", "Мы тянули время и ждали результата.", true, 10.0, 13.0)))
        assertEquals(2, result.size)
        assertEquals("partial", result.first().id)
        assertTrue(result.first().final)
        assertEquals("later", result.last().id)
        val short = projectTranscript(listOf(
            TranscriptLine("short", "Но если…", false, 20.0, 21.0),
            TranscriptLine("long", "Но если вытерпеть эти полчаса", true, 20.3, 24.0)))
        assertEquals(1, short.size)
        assertTrue(short.first().final)
    }

    @Test fun unrelatedSimultaneousSegmentsArePreserved() {
        val result = projectTranscript(listOf(
            TranscriptLine("a", "Первый вопрос", true, 1.0, 3.0),
            TranscriptLine("b", "Совсем другая фраза", false, 1.5, 3.5)))
        assertEquals(2, result.size)
    }

    @Test fun longLectureKeepsOrderAndAllLines() {
        val input = (0 until 10000).map { n -> TranscriptLine("line-$n", "Фрагмент $n", true, n * 5.0, n * 5.0 + 4) }
        val result = projectTranscript(input)
        assertEquals(10000, result.size)
        assertEquals("line-9999", result.last().id)
    }
}
