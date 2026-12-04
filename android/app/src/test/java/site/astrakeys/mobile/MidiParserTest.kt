package site.astrakeys.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MidiParserTest {
    @Test
    fun parsesOneNoteAndConvertsTicksToMilliseconds() {
        val midi = midiFile(
            track(
                0, 0x90, 60, 100,
                0x83, 0x60, 0x80, 60, 0,
                0, 0xFF, 0x2F, 0
            )
        )
        val notes = MidiParser.parse(midi)
        assertEquals(1, notes.size)
        assertEquals(60, notes.single().pitch)
        assertEquals(100, notes.single().velocity)
        assertEquals(500L, notes.single().durationMs)
    }

    @Test
    fun appliesTempoChanges() {
        val midi = midiFile(
            track(
                0, 0xFF, 0x51, 3, 0x07, 0xA1, 0x20, // 500000 us/beat
                0, 0x90, 60, 100,
                0x83, 0x60, 0xFF, 0x51, 3, 0x03, 0xD0, 0x90, // 250000 us/beat
                0x83, 0x60, 0x80, 60, 0,
                0, 0xFF, 0x2F, 0
            )
        )
        val notes = MidiParser.parse(midi)
        assertEquals(750L, notes.single().durationMs)
    }

    @Test
    fun noteOnVelocityZeroIsNoteOff() {
        val midi = midiFile(
            track(
                0, 0x90, 60, 100,
                0x83, 0x60, 0x90, 60, 0,
                0, 0xFF, 0x2F, 0
            )
        )
        val notes = MidiParser.parse(midi)
        assertEquals(1, notes.size)
        assertEquals(500L, notes.single().durationMs)
    }

    private fun midiFile(vararg tracks: ByteArray): ByteArray {
        val out = ByteArrayOutputStreamCompat()
        out.ascii("MThd")
        out.int32(6)
        out.int16(1)
        out.int16(tracks.size)
        out.int16(480)
        tracks.forEach {
            out.ascii("MTrk")
            out.int32(it.size)
            out.bytes(it)
        }
        return out.toByteArray()
    }

    private fun track(vararg bytes: Int): ByteArray = ByteArray(bytes.size) { bytes[it].toByte() }

    private class ByteArrayOutputStreamCompat {
        private val out = java.io.ByteArrayOutputStream()
        fun ascii(value: String) = out.write(value.toByteArray(Charsets.US_ASCII))
        fun int16(value: Int) { out.write(value shr 8); out.write(value) }
        fun int32(value: Int) {
            out.write(value shr 24); out.write(value shr 16); out.write(value shr 8); out.write(value)
        }
        fun bytes(value: ByteArray) = out.write(value)
        fun toByteArray(): ByteArray = out.toByteArray()
    }
}
