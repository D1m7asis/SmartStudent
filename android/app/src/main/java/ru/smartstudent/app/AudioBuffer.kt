package ru.smartstudent.app

import java.nio.ByteBuffer
import java.nio.ByteOrder

data class AudioPacket(val sequence: Long, val timestampMs: Long, val pcm: ByteArray) {
    fun wire(): ByteArray = ByteBuffer.allocate(16 + pcm.size).order(ByteOrder.LITTLE_ENDIAN)
        .putLong(sequence).putLong(timestampMs).put(pcm).array()
}

/** Bounded unacknowledged PCM; replay only after server's READY cursor. */
class AudioBuffer(private val maxBytes: Int = 16000 * 2 * 60) {
    private val packets = ArrayDeque<AudioPacket>()
    private var bytes = 0
    @Synchronized fun add(packet: AudioPacket) {
        packets.addLast(packet)
        bytes += packet.pcm.size
        while (bytes > maxBytes && packets.isNotEmpty()) bytes -= packets.removeFirst().pcm.size
    }
    @Synchronized fun acknowledge(sequence: Long) {
        while (packets.isNotEmpty() && packets.first().sequence <= sequence) bytes -= packets.removeFirst().pcm.size
    }
    @Synchronized fun pending(after: Long): List<AudioPacket> = packets.filter { it.sequence > after }
    @Synchronized fun sizeBytes(): Int = bytes
}
