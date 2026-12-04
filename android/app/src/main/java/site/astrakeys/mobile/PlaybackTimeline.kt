package site.astrakeys.mobile

import kotlin.math.max
import kotlin.math.roundToLong

internal data class TimedTouchNote(
    val id: Int,
    val pitch: Int,
    val startMs: Long,
    val endMs: Long
)

internal data class TouchStrokeSlice(
    val noteId: Int,
    val pitch: Int,
    val startOffsetMs: Long,
    val durationMs: Long,
    val isContinuation: Boolean,
    val willContinue: Boolean
)

internal data class TouchGestureSlice(
    val startMs: Long,
    val endMs: Long,
    val strokes: List<TouchStrokeSlice>
)

internal data class PlaybackPlan(
    val segments: List<TouchGestureSlice>,
    val omittedNotes: Int
)

/**
 * Splits a song into AccessibilityService gestures without rounding note
 * onsets to a fixed grid. Notes crossing a segment boundary are represented
 * as continued strokes, so their touch remains down between gestures.
 */
internal object PlaybackTimeline {
    fun build(
        events: List<NoteEvent>,
        speed: Float,
        maxGestureDurationMs: Long = 55_000L,
        maxStrokes: Int = 20
    ): PlaybackPlan {
        require(maxGestureDurationMs > 0) { "Gesture duration must be positive." }
        require(maxStrokes > 0) { "Stroke limit must be positive." }

        val safeSpeed = speed.coerceIn(0.1f, 5f).toDouble()
        val notes = events.mapIndexedNotNull { index, event ->
            val sourceStart = event.startMs.coerceAtLeast(0L)
            val sourceDuration = event.durationMs.coerceAtLeast(1L)
            val sourceEnd = if (Long.MAX_VALUE - sourceStart < sourceDuration) {
                Long.MAX_VALUE
            } else {
                sourceStart + sourceDuration
            }
            val start = (sourceStart / safeSpeed).roundToLong().coerceAtLeast(0L)
            val end = max(start + 1L, (sourceEnd / safeSpeed).roundToLong())
            TimedTouchNote(
                id = index,
                pitch = event.pitch.coerceIn(0, 127),
                startMs = start,
                endMs = end
            )
        }.sortedWith(compareBy<TimedTouchNote> { it.startMs }.thenBy { it.pitch }.thenBy { it.id })

        if (notes.isEmpty()) return PlaybackPlan(emptyList(), 0)

        val songEnd = notes.maxOf { it.endMs }
        val includedIds = mutableSetOf<Int>()
        val droppedIds = mutableSetOf<Int>()
        val result = mutableListOf<TouchGestureSlice>()
        var cursor = 0L

        while (cursor < songEnd) {
            val active = notes.filter {
                it.id in includedIds && it.startMs < cursor && it.endMs > cursor
            }
            val hardEnd = minOf(songEnd, cursor + maxGestureDurationMs)
            val capacity = (maxStrokes - active.size).coerceAtLeast(0)
            val startGroups = notes.asSequence()
                .filter {
                    it.id !in includedIds &&
                        it.id !in droppedIds &&
                        it.startMs >= cursor &&
                        it.startMs < hardEnd
                }
                .groupBy { it.startMs }
                .toSortedMap()

            val accepted = mutableListOf<TimedTouchNote>()
            var segmentEnd = hardEnd
            var available = capacity

            for ((groupStart, group) in startGroups) {
                if (group.size <= available) {
                    accepted += group
                    includedIds += group.map { it.id }
                    available -= group.size
                } else if (groupStart > cursor) {
                    // Start a new gesture at this onset so earlier notes can
                    // finish and release stroke slots before this chord begins.
                    segmentEnd = groupStart
                    break
                } else {
                    // A simultaneous chord larger than Android's stroke
                    // capacity cannot be sent as one touch gesture. Keep the
                    // notes that fit and report the rest instead of shifting
                    // their timing or silently truncating them.
                    val fitting = group.take(available)
                    accepted += fitting
                    includedIds += fitting.map { it.id }
                    group.drop(fitting.size).forEach { droppedIds += it.id }
                    available = 0
                }
            }

            if (segmentEnd <= cursor) {
                // Defensive forward-progress guard for malformed/extreme MIDI.
                segmentEnd = minOf(songEnd, cursor + maxGestureDurationMs)
            }

            val activeAndNew = (active + accepted).distinctBy { it.id }
            val strokes = activeAndNew.mapNotNull { note ->
                val effectiveStart = max(note.startMs, cursor)
                val effectiveEnd = minOf(note.endMs, segmentEnd)
                if (effectiveEnd <= effectiveStart) return@mapNotNull null
                TouchStrokeSlice(
                    noteId = note.id,
                    pitch = note.pitch,
                    startOffsetMs = effectiveStart - cursor,
                    durationMs = (effectiveEnd - effectiveStart).coerceAtLeast(1L),
                    isContinuation = note.startMs < cursor,
                    willContinue = note.endMs > segmentEnd
                )
            }

            if (strokes.isNotEmpty()) {
                result += TouchGestureSlice(cursor, segmentEnd, strokes)
            }
            cursor = segmentEnd
        }

        return PlaybackPlan(result, droppedIds.size)
    }
}
