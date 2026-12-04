package site.astrakeys.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class KeyboardAreaMapperTest {
    private val area = KeyboardArea(
        left = 0.10f,
        top = 0.50f,
        right = 0.90f,
        bottom = 0.90f
    )

    @Test
    fun mapsAll61ChromaticKeysFromC2ThroughC7() {
        val positions = KeyboardAreaMapper.fromArea(area)

        assertEquals(61, positions.size)
        assertTrue((36..96).all { it in positions })
        assertTrue(positions.values.all {
            it.x in area.left..area.right && it.y in area.top..area.bottom
        })
    }

    @Test
    fun placesBlackKeysBetweenWhiteKeysAndAboveThem() {
        val positions = KeyboardAreaMapper.fromArea(area)

        assertTrue(positions.getValue(36).x < positions.getValue(37).x)
        assertTrue(positions.getValue(37).x < positions.getValue(38).x)
        assertTrue(positions.getValue(37).y < positions.getValue(36).y)
        assertTrue(positions.getValue(37).y < positions.getValue(38).y)
    }

    @Test
    fun keepsWhiteKeyCentersEvenlySpacedAcrossTheSelectedWidth() {
        val positions = KeyboardAreaMapper.fromArea(area)
        val whitePitches = (36..96).filter { it % 12 in setOf(0, 2, 4, 5, 7, 9, 11) }
        val whiteXs = whitePitches.map { positions.getValue(it).x }

        assertEquals(36, whiteXs.size)
        val gaps = whiteXs.zipWithNext { a, b -> b - a }
        val firstGap = gaps.first()
        assertTrue(gaps.all { kotlin.math.abs(it - firstGap) < 0.00001f })
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsAnAreaThatIsTooSmall() {
        KeyboardAreaMapper.fromArea(
            KeyboardArea(0.4f, 0.4f, 0.45f, 0.42f)
        )
    }
}
