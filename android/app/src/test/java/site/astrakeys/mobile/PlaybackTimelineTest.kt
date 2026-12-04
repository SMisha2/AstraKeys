package site.astrakeys.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PlaybackTimelineTest {
    @Test
    fun keepsMillisecondOnsetsAndIndividualNoteDurations() {
        val plan = PlaybackTimeline.build(
            listOf(NoteEvent(startMs = 17, durationMs = 115, pitch = 60)),
            speed = 1f
        )

        val stroke = plan.segments.single().strokes.single()
        assertEquals(17L, stroke.startOffsetMs)
        assertEquals(115L, stroke.durationMs)
        assertFalse(stroke.isContinuation)
        assertFalse(stroke.willContinue)
    }

    @Test
    fun scalesBothStartAndDurationWithPlaybackSpeed() {
        val plan = PlaybackTimeline.build(
            listOf(NoteEvent(startMs = 100, durationMs = 600, pitch = 64)),
            speed = 2f
        )

        val stroke = plan.segments.single().strokes.single()
        assertEquals(50L, stroke.startOffsetMs)
        assertEquals(300L, stroke.durationMs)
    }

    @Test
    fun continuesLongHeldNotesAcrossGestureBoundaries() {
        val plan = PlaybackTimeline.build(
            listOf(
                NoteEvent(startMs = 0, durationMs = 1_600, pitch = 60),
                NoteEvent(startMs = 500, durationMs = 300, pitch = 64)
            ),
            speed = 1f,
            maxGestureDurationMs = 1_000,
            maxStrokes = 20
        )

        assertEquals(2, plan.segments.size)
        val firstNote = plan.segments.first().strokes.first { it.pitch == 60 }
        assertTrue(firstNote.willContinue)
        val continued = plan.segments.last().strokes.single()
        assertEquals(60, continued.pitch)
        assertTrue(continued.isContinuation)
        assertFalse(continued.willContinue)
        assertEquals(600L, continued.durationMs)
    }

    @Test
    fun reportsNotesThatExceedAndroidStrokeCapacityInsteadOfShiftingThem() {
        val chord = (0 until 24).map { pitch ->
            NoteEvent(startMs = 0, durationMs = 250, pitch = 36 + pitch)
        }

        val plan = PlaybackTimeline.build(chord, speed = 1f, maxStrokes = 20)

        assertEquals(20, plan.segments.single().strokes.size)
        assertEquals(4, plan.omittedNotes)
    }

    @Test
    fun splitsDensePassagesWithoutRoundingNoteTimings() {
        val events = (0 until 40).map { index ->
            NoteEvent(startMs = index * 30L, durationMs = 90, pitch = 48 + (index % 12))
        }

        val plan = PlaybackTimeline.build(
            events,
            speed = 1f,
            maxGestureDurationMs = 1_000,
            maxStrokes = 20
        )

        assertTrue(plan.segments.size > 1)
        assertEquals(0, plan.omittedNotes)
        assertEquals(40, plan.segments.sumOf { it.strokes.count { stroke -> !stroke.isContinuation } })
        assertTrue(plan.segments.all { it.strokes.size <= 20 })
        assertEquals(30L, plan.segments.first().strokes.first { !it.isContinuation && it.pitch == 49 }.startOffsetMs)
    }

    @Test
    fun usesNormalSpeedWhenTheRequestedSpeedIsNotFinite() {
        val plan = PlaybackTimeline.build(
            listOf(NoteEvent(startMs = 25, durationMs = 125, pitch = 60)),
            speed = Float.NaN
        )

        val stroke = plan.segments.single().strokes.single()
        assertEquals(25L, stroke.startOffsetMs)
        assertEquals(125L, stroke.durationMs)
    }

    @Test
    fun discardsNotesStartingBeyondTheSupportedPlaybackWindow() {
        val plan = PlaybackTimeline.build(
            listOf(NoteEvent(startMs = Long.MAX_VALUE, durationMs = 100, pitch = 60)),
            speed = 1f
        )

        assertTrue(plan.segments.isEmpty())
        assertEquals(0, plan.omittedNotes)
    }

    @Test
    fun capsExtremeNoteDurationsWithoutOverflowingTheTimeline() {
        val plan = PlaybackTimeline.build(
            listOf(NoteEvent(startMs = 0, durationMs = Long.MAX_VALUE, pitch = 60)),
            speed = 1f,
            maxGestureDurationMs = Long.MAX_VALUE
        )

        val stroke = plan.segments.single().strokes.single()
        assertEquals(MAX_PLAYBACK_DURATION_MS, stroke.durationMs)
        assertEquals(MAX_PLAYBACK_DURATION_MS, plan.segments.single().endMs)
    }

}
