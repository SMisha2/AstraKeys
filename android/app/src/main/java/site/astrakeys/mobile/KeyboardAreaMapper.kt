package site.astrakeys.mobile

/**
 * Normalized rectangle selected by the user around a five-octave C2-C7 keyboard.
 * Coordinates are relative to the full display, not the current app window.
 */
internal data class KeyboardArea(
    val left: Float,
    val top: Float,
    val right: Float,
    val bottom: Float
)

/**
 * Builds a conventional five-octave piano layout from one selected rectangle.
 *
 * The mapper does not inspect another app's pixels or window contents. It uses
 * the known white/black key pattern and the rectangle the user selected.
 */
internal object KeyboardAreaMapper {
    private val whitePitchClasses = setOf(0, 2, 4, 5, 7, 9, 11)

    fun fromArea(area: KeyboardArea): Map<Int, KeyPosition> {
        require(
            area.left.isFinite() && area.top.isFinite() &&
                area.right.isFinite() && area.bottom.isFinite()
        ) { "Keyboard area coordinates must be finite." }
        require(area.left in 0f..1f && area.top in 0f..1f &&
            area.right in 0f..1f && area.bottom in 0f..1f
        ) { "Keyboard area must be normalized to the screen." }

        val width = area.right - area.left
        val height = area.bottom - area.top
        require(width >= 0.08f && height >= 0.03f) {
            "Select the full keyboard area from C2 to C7."
        }

        val positions = linkedMapOf<Int, KeyPosition>()
        var whiteIndex = 0
        for (pitch in 36..96) {
            val pitchClass = pitch % 12
            val point = if (pitchClass in whitePitchClasses) {
                val x = area.left + ((whiteIndex + 0.5f) / 36f) * width
                whiteIndex += 1
                KeyPosition(x, area.top + height * 0.80f)
            } else {
                // Black keys sit halfway between adjacent white-key centers.
                val x = area.left + (whiteIndex / 36f) * width
                KeyPosition(x, area.top + height * 0.46f)
            }
            positions[pitch] = point
        }
        check(whiteIndex == 36) { "Unexpected white-key count for C2-C7." }
        return positions
    }
}
