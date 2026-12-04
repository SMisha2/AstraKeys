package site.astrakeys.mobile

import java.io.ByteArrayOutputStream
import java.util.ArrayDeque
import kotlin.math.max

/**
 * Small Standard MIDI File reader. It supports format 0/1, PPQ timing,
 * tempo changes, running status, note-on/off and sustain CC64.
 * SMPTE division and exotic system-exclusive playback are intentionally out
 * of scope for the first Android companion build.
 */
object MidiParser {
    private data class RawEvent(
        val tick: Long,
        val track: Int,
        val order: Int,
        val type: Int,
        val channel: Int = 0,
        val a: Int = 0,
        val b: Int = 0
    )

    private data class ActiveNote(val startMs: Long, val velocity: Int, val pitch: Int)

    fun parse(data: ByteArray): List<NoteEvent> {
        val reader = Reader(data)
        require(reader.readAscii(4) == "MThd") { "Это не Standard MIDI файл." }
        val headerLength = reader.readInt32()
        require(headerLength >= 6) { "Повреждён заголовок MIDI." }
        val format = reader.readUInt16()
        require(format in 0..1) { "Поддерживаются MIDI Format 0 и 1." }
        val trackCount = reader.readUInt16()
        val division = reader.readUInt16()
        require(division and 0x8000 == 0 && division > 0) {
            "SMPTE-время в MIDI пока не поддерживается."
        }
        reader.skip(headerLength - 6)

        val raw = mutableListOf<RawEvent>()
        repeat(trackCount) { trackIndex ->
            require(reader.readAscii(4) == "MTrk") { "Не найден MIDI track chunk." }
            val length = reader.readInt32()
            require(length >= 0 && length <= reader.remaining()) { "Повреждён MIDI track chunk." }
            val end = reader.position + length
            var tick = 0L
            var runningStatus = 0
            var order = 0
            while (reader.position < end) {
                tick += reader.readVlq(end)
                var status = reader.readU8(end)
                if (status < 0x80) {
                    require(runningStatus in 0x80..0xEF) { "Некорректный MIDI running status." }
                    reader.position--
                    status = runningStatus
                } else if (status in 0x80..0xEF) {
                    runningStatus = status
                }

                when (status) {
                    0xFF -> {
                        val metaType = reader.readU8(end)
                        val size = reader.readVlq(end)
                        require(reader.position.toLong() + size <= end.toLong()) { "Повреждён MIDI meta event." }
                        if (metaType == 0x51 && size == 3L) {
                            val tempo = (reader.readU8(end) shl 16) or
                                (reader.readU8(end) shl 8) or reader.readU8(end)
                            if (tempo > 0) raw += RawEvent(tick, trackIndex, order++, 3, a = tempo)
                        } else {
                            reader.skip(size.toInt())
                        }
                        if (metaType == 0x2F) reader.position = end
                    }
                    0xF0, 0xF7 -> {
                        val size = reader.readVlq(end)
                        require(reader.position.toLong() + size <= end.toLong()) { "Повреждён MIDI SysEx event." }
                        reader.skip(size.toInt())
                    }
                    else -> {
                        require(status in 0x80..0xEF) { "Неподдерживаемый MIDI status." }
                        val command = status and 0xF0
                        val channel = status and 0x0F
                        val first = reader.readU8(end)
                        val second = if (command == 0xC0 || command == 0xD0) 0 else reader.readU8(end)
                        when (command) {
                            0x80 -> raw += RawEvent(tick, trackIndex, order++, 0, channel, first, 0)
                            0x90 -> raw += RawEvent(
                                tick, trackIndex, order++, if (second == 0) 0 else 1,
                                channel, first, second
                            )
                            0xB0 -> if (first == 64) {
                                raw += RawEvent(tick, trackIndex, order++, 2, channel, first, second)
                            }
                        }
                    }
                }
            }
        }

        val sorted = raw.sortedWith(
            compareBy<RawEvent> { it.tick }
                .thenBy { if (it.type == 3) -1 else it.track }
                .thenBy { it.order }
        )
        var currentTick = 0L
        var currentMs = 0.0
        var tempoUs = 500_000
        val active = mutableMapOf<Pair<Int, Int>, ArrayDeque<ActiveNote>>()
        val sustainDown = mutableSetOf<Int>()
        val sustained = mutableMapOf<Int, MutableList<ActiveNote>>()
        val result = mutableListOf<NoteEvent>()

        fun finish(note: ActiveNote, endMs: Long) {
            val duration = max(35L, endMs - note.startMs)
            result += NoteEvent(note.startMs, duration, note.pitch, note.velocity.coerceIn(1, 127))
        }

        sorted.forEach { event ->
            val delta = event.tick - currentTick
            if (delta > 0) currentMs += delta * tempoUs.toDouble() / division / 1000.0
            currentTick = event.tick
            val now = currentMs.toLong()

            when (event.type) {
                3 -> tempoUs = event.a
                1 -> {
                    val key = event.channel to event.a
                    active.getOrPut(key) { ArrayDeque() }.addLast(
                        ActiveNote(now, event.b.coerceAtLeast(1), event.a)
                    )
                }
                0 -> {
                    val key = event.channel to event.a
                    val note = active[key]?.pollFirst()
                    if (active[key]?.isEmpty() == true) active.remove(key)
                    if (note != null) {
                        if (event.channel in sustainDown) {
                            sustained.getOrPut(event.channel) { mutableListOf() }.add(note)
                        } else {
                            finish(note, now)
                        }
                    }
                }
                2 -> {
                    if (event.b >= 64) {
                        sustainDown += event.channel
                    } else {
                        sustainDown -= event.channel
                        sustained.remove(event.channel)?.forEach { finish(it, now) }
                    }
                }
            }
        }

        val endMs = currentMs.toLong()
        active.values.flatten().forEach { finish(it, max(endMs, it.startMs + 120L)) }
        sustained.values.flatten().forEach { finish(it, max(endMs, it.startMs + 120L)) }
        return result.sortedWith(compareBy<NoteEvent> { it.startMs }.thenBy { it.pitch })
    }

    private class Reader(private val data: ByteArray) {
        var position: Int = 0

        fun remaining(): Int = data.size - position

        fun readAscii(count: Int): String {
            require(count >= 0 && position + count <= data.size) { "Неожиданный конец MIDI." }
            val value = String(data, position, count, Charsets.US_ASCII)
            position += count
            return value
        }

        fun readU8(end: Int = data.size): Int {
            require(position < end && position < data.size) { "Неожиданный конец MIDI." }
            return data[position++].toInt() and 0xFF
        }

        fun readUInt16(): Int = (readU8() shl 8) or readU8()

        fun readInt32(): Int =
            (readU8() shl 24) or (readU8() shl 16) or (readU8() shl 8) or readU8()

        fun readVlq(end: Int = data.size): Long {
            var value = 0L
            repeat(4) {
                val next = readU8(end)
                value = (value shl 7) or (next and 0x7F).toLong()
                if (next and 0x80 == 0) return value
            }
            throw IllegalArgumentException("Слишком длинное MIDI VLQ значение.")
        }

        fun skip(count: Int) {
            require(count >= 0 && position + count <= data.size) { "Неожиданный конец MIDI." }
            position += count
        }
    }
}
