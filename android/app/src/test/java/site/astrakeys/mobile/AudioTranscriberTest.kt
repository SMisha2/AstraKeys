package site.astrakeys.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Test

class AudioTranscriberTest {
    @Test
    fun resamplingDoesNotPadShortFilesToFftWindow() {
        val input = FloatArray(220)
        val output = AudioTranscriber.resampleMono(input, 44_100, 22_050)

        assertEquals(110, output.size)
    }

    @Test
    fun resamplingPreservesEmptyAudioAsEmpty() {
        val output = AudioTranscriber.resampleMono(FloatArray(0), 44_100, 22_050)

        assertEquals(0, output.size)
    }

    @Test
    fun sameSampleRateDoesNotResample() {
        val input = floatArrayOf(0.1f, -0.2f, 0.3f)

        val output = AudioTranscriber.resampleMono(input, 22_050, 22_050)

        assertSame(input, output)
    }
}
