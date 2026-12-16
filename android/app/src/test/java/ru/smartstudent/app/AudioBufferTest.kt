package ru.smartstudent.app

import org.junit.Assert.*
import org.junit.Test
import java.nio.ByteBuffer
import java.nio.ByteOrder

class AudioBufferTest {
    @Test fun reconnectReplaysOnlyUnacknowledgedAudio() {
        val buffer = AudioBuffer(12)
        for (i in 0L..4L) buffer.add(AudioPacket(i, i * 250, ByteArray(4)))
        assertEquals(listOf(2L, 3L, 4L), buffer.pending(-1).map { it.sequence })
        buffer.acknowledge(3)
        assertEquals(listOf(4L), buffer.pending(3).map { it.sequence })
        assertEquals(4, buffer.sizeBytes())
    }
    @Test fun packetUsesDocumentedLittleEndianHeader() {
        val bytes = AudioPacket(7, 250, byteArrayOf(1, 2)).wire()
        val wire = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        assertEquals(7L, wire.long)
        assertEquals(250L, wire.long)
        assertEquals(18, bytes.size)
    }
}
