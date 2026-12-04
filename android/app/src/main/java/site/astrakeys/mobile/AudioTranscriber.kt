package site.astrakeys.mobile

import android.content.Context
import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.net.Uri
import android.os.Build
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.nio.ByteOrder
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.ln
import kotlin.math.log2
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Fully offline first-pass polyphonic transcription.
 *
 * This lightweight spectral transcription is intended as an import fallback,
 * not as a replacement for a trained piano transcription model. It detects
 * stable spectral peaks and groups them into note events. The UI clearly marks
 * audio-derived notes as approximate.
 */
object AudioTranscriber {
    private const val TARGET_RATE = 22_050
    private const val MAX_SECONDS = 120
    private const val FFT_SIZE = 4096
    private const val HOP_SIZE = 512

    suspend fun transcribe(context: Context, uri: Uri): List<NoteEvent> =
        withContext(Dispatchers.IO) {
            val decoded = decode(context, uri)
            val mono = resampleMono(decoded.samples, decoded.sampleRate, TARGET_RATE)
            require(mono.size >= FFT_SIZE) { "В аудиофайле слишком мало звука для распознавания." }
            spectralNotes(mono)
        }

    private data class DecodedAudio(val samples: FloatArray, val sampleRate: Int)

    private fun decode(context: Context, uri: Uri): DecodedAudio {
        val extractor = MediaExtractor()
        var codec: MediaCodec? = null
        try {
            extractor.setDataSource(context, uri, null)
            var audioTrack = -1
            var inputFormat: MediaFormat? = null
            for (index in 0 until extractor.trackCount) {
                val format = extractor.getTrackFormat(index)
                if (format.getString(MediaFormat.KEY_MIME)?.startsWith("audio/") == true) {
                    audioTrack = index
                    inputFormat = format
                    break
                }
            }
            require(audioTrack >= 0 && inputFormat != null) {
                "В выбранном файле не найдена аудиодорожка."
            }
            val mime = inputFormat.getString(MediaFormat.KEY_MIME)
                ?: error("Неизвестный аудиоформат.")
            extractor.selectTrack(audioTrack)
            codec = MediaCodec.createDecoderByType(mime)
            codec.configure(inputFormat, null, null, 0)
            codec.start()

            val info = MediaCodec.BufferInfo()
            val output = ArrayList<Float>(TARGET_RATE * 20)
            var inputEnded = false
            var outputEnded = false
            var outputRate = inputFormat.getIntegerOrDefault(MediaFormat.KEY_SAMPLE_RATE, TARGET_RATE)
            var outputChannels = inputFormat.getIntegerOrDefault(MediaFormat.KEY_CHANNEL_COUNT, 1)
            var outputEncoding = 2 // AudioFormat.ENCODING_PCM_16BIT

            while (!outputEnded && output.size < outputRate * MAX_SECONDS) {
                if (!inputEnded) {
                    val inputIndex = codec.dequeueInputBuffer(10_000)
                    if (inputIndex >= 0) {
                        val inputBuffer = codec.getInputBuffer(inputIndex)
                            ?: error("Не удалось получить аудиобуфер декодера.")
                        inputBuffer.clear()
                        val size = extractor.readSampleData(inputBuffer, 0)
                        if (size < 0) {
                            codec.queueInputBuffer(
                                inputIndex, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM
                            )
                            inputEnded = true
                        } else {
                            codec.queueInputBuffer(
                                inputIndex, 0, size, extractor.sampleTime,
                                0
                            )
                            extractor.advance()
                        }
                    }
                }

                val outputIndex = codec.dequeueOutputBuffer(info, 10_000)
                when {
                    outputIndex == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> {
                        val format = codec.outputFormat
                        outputRate = format.getIntegerOrDefault(MediaFormat.KEY_SAMPLE_RATE, outputRate)
                        outputChannels = format.getIntegerOrDefault(MediaFormat.KEY_CHANNEL_COUNT, outputChannels)
                        outputEncoding = if (
                            Build.VERSION.SDK_INT >= Build.VERSION_CODES.N &&
                            format.containsKey(MediaFormat.KEY_PCM_ENCODING)
                        ) format.getInteger(MediaFormat.KEY_PCM_ENCODING) else 2
                    }
                    outputIndex >= 0 -> {
                        if (info.size > 0) {
                            val buffer = codec.getOutputBuffer(outputIndex)
                                ?: error("Декодер вернул пустой аудиобуфер.")
                            buffer.position(info.offset)
                            buffer.limit(info.offset + info.size)
                            buffer.order(ByteOrder.LITTLE_ENDIAN)
                            val channels = max(1, outputChannels)
                            if (outputEncoding == 4) {
                                while (buffer.remaining() >= 4 * channels && output.size < outputRate * MAX_SECONDS) {
                                    var mixed = 0f
                                    repeat(channels) { mixed += buffer.float }
                                    output.add(mixed / channels)
                                }
                            } else {
                                while (buffer.remaining() >= 2 * channels && output.size < outputRate * MAX_SECONDS) {
                                    var mixed = 0f
                                    repeat(channels) { mixed += buffer.short / 32768f }
                                    output.add(mixed / channels)
                                }
                            }
                        }
                        if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) {
                            outputEnded = true
                        }
                        codec.releaseOutputBuffer(outputIndex, false)
                    }
                }
            }
            require(output.isNotEmpty()) { "Не удалось декодировать аудио." }
            return DecodedAudio(output.toFloatArray(), outputRate)
        } finally {
            runCatching { codec?.stop() }
            runCatching { codec?.release() }
            runCatching { extractor.release() }
        }
    }

    private fun MediaFormat.getIntegerOrDefault(key: String, fallback: Int): Int =
        if (containsKey(key)) getInteger(key) else fallback

    internal fun resampleMono(input: FloatArray, sourceRate: Int, targetRate: Int): FloatArray {
        require(sourceRate > 0 && targetRate > 0) { "Некорректная частота аудио." }
        if (input.isEmpty()) return FloatArray(0)
        if (sourceRate == targetRate) return input

        // Preserve the real sample count. Do not pad short audio to FFT_SIZE:
        // the analyser must report that the file is too short, not invent silence.
        val outputSize = (input.size.toDouble() * targetRate / sourceRate)
            .roundToInt()
            .coerceAtLeast(1)
        return FloatArray(outputSize) { index ->
            val sourcePosition = index.toDouble() * sourceRate / targetRate
            val left = sourcePosition.toInt().coerceIn(0, input.lastIndex)
            val right = min(input.lastIndex, left + 1)
            val fraction = (sourcePosition - left).toFloat()
            input[left] * (1f - fraction) + input[right] * fraction
        }
    }

    private fun spectralNotes(samples: FloatArray): List<NoteEvent> {
        val window = FloatArray(FFT_SIZE) { index ->
            (0.5 - 0.5 * cos(2.0 * PI * index / (FFT_SIZE - 1))).toFloat()
        }
        val frames = mutableListOf<Pair<Long, Map<Int, Float>>>()
        var frameStart = 0
        while (frameStart + FFT_SIZE <= samples.size) {
            val real = DoubleArray(FFT_SIZE)
            val imaginary = DoubleArray(FFT_SIZE)
            var rms = 0.0
            for (i in 0 until FFT_SIZE) {
                val value = samples[frameStart + i].toDouble()
                rms += value * value
                real[i] = value * window[i]
            }
            rms = sqrt(rms / FFT_SIZE)
            if (rms > 0.003) {
                fft(real, imaginary)
                val peaks = findPeaks(real, imaginary, rms)
                if (peaks.isNotEmpty()) {
                    frames += (frameStart * 1000L / TARGET_RATE) to peaks
                }
            } else {
                frames += (frameStart * 1000L / TARGET_RATE) to emptyMap()
            }
            frameStart += HOP_SIZE
        }

        val active = mutableMapOf<Int, MutableList<Pair<Long, Float>>>()
        val previous = mutableSetOf<Int>()
        frames.forEach { (time, peaks) ->
            val present = peaks.keys
            for (pitch in present) {
                active.getOrPut(pitch) { mutableListOf() }.add(time to (peaks[pitch] ?: 0f))
            }
            // Keep gaps in each pitch stream implicit; the segmentation pass
            // below closes a note when a consecutive frame is missing.
            previous.clear()
            previous.addAll(present)
        }

        val result = mutableListOf<NoteEvent>()
        for ((pitch, points) in active) {
            if (points.isEmpty()) continue
            var start = points.first().first
            var last = start
            var magnitude = points.first().second
            var count = 1
            fun flush(end: Long) {
                val duration = end - start + HOP_SIZE * 1000L / TARGET_RATE
                if (duration >= 70L) {
                    val mean = magnitude / max(1, count)
                    val velocity = (45 + (mean * 160).roundToInt()).coerceIn(35, 120)
                    result += NoteEvent(start, duration.coerceAtLeast(35L), pitch, velocity)
                }
            }
            for (index in 1 until points.size) {
                val point = points[index]
                if (point.first - last > HOP_SIZE * 1000L / TARGET_RATE * 2.2) {
                    flush(last)
                    start = point.first
                    magnitude = point.second
                    count = 1
                } else {
                    magnitude += point.second
                    count++
                }
                last = point.first
            }
            flush(last)
        }
        return result.sortedWith(compareBy<NoteEvent> { it.startMs }.thenBy { it.pitch })
    }

    private fun findPeaks(real: DoubleArray, imaginary: DoubleArray, rms: Double): Map<Int, Float> {
        val magnitudes = DoubleArray(FFT_SIZE / 2) { index ->
            sqrt(real[index] * real[index] + imaginary[index] * imaginary[index])
        }
        val maximum = magnitudes.maxOrNull() ?: return emptyMap()
        if (maximum <= 0.0) return emptyMap()
        val threshold = max(maximum * 0.16, rms * FFT_SIZE * 0.025)
        val candidates = mutableListOf<Pair<Int, Double>>()
        val minBin = (65.4 * FFT_SIZE / TARGET_RATE).roundToInt().coerceAtLeast(2)
        val maxBin = (2093.0 * FFT_SIZE / TARGET_RATE).roundToInt().coerceAtMost(magnitudes.lastIndex - 1)
        for (bin in minBin..maxBin) {
            val value = magnitudes[bin]
            if (value < threshold || value <= magnitudes[bin - 1] || value < magnitudes[bin + 1]) continue
            val left = magnitudes[bin - 1]
            val right = magnitudes[bin + 1]
            val denominator = left - 2.0 * value + right
            val offset = if (abs(denominator) > 1e-12) 0.5 * (left - right) / denominator else 0.0
            val frequency = (bin + offset) * TARGET_RATE / FFT_SIZE
            if (frequency <= 0.0) continue
            val pitch = (69.0 + 12.0 * log2(frequency / 440.0)).roundToInt()
            if (pitch !in 36..96) continue
            val expected = 440.0 * 2.0.pow((pitch - 69) / 12.0)
            val cents = abs(1200.0 * ln(frequency / expected) / ln(2.0))
            if (cents <= 48.0) candidates += pitch to value
        }
        if (candidates.isEmpty()) return emptyMap()
        val sorted = candidates.sortedByDescending { it.second }
        val selected = mutableMapOf<Int, Float>()
        for ((pitch, magnitude) in sorted) {
            if (selected.containsKey(pitch)) continue
            val likelyHarmonic = listOf(12, 19, 24).any { interval ->
                val lower = pitch - interval
                (selected[lower] ?: 0f) > magnitude.toFloat() * 0.35f
            }
            if (!likelyHarmonic) selected[pitch] = magnitude.toFloat()
            if (selected.size >= 7) break
        }
        return selected
    }

    private fun fft(real: DoubleArray, imaginary: DoubleArray) {
        val n = real.size
        var j = 0
        for (i in 1 until n) {
            var bit = n shr 1
            while (j and bit != 0) {
                j = j xor bit
                bit = bit shr 1
            }
            j = j xor bit
            if (i < j) {
                val realValue = real[i]; real[i] = real[j]; real[j] = realValue
                val imaginaryValue = imaginary[i]; imaginary[i] = imaginary[j]; imaginary[j] = imaginaryValue
            }
        }
        var length = 2
        while (length <= n) {
            val angle = -2.0 * PI / length
            val wLengthReal = cos(angle)
            val wLengthImaginary = sin(angle)
            var offset = 0
            while (offset < n) {
                var wReal = 1.0
                var wImaginary = 0.0
                for (k in 0 until length / 2) {
                    val even = offset + k
                    val odd = even + length / 2
                    val oddReal = real[odd] * wReal - imaginary[odd] * wImaginary
                    val oddImaginary = real[odd] * wImaginary + imaginary[odd] * wReal
                    real[odd] = real[even] - oddReal
                    imaginary[odd] = imaginary[even] - oddImaginary
                    real[even] += oddReal
                    imaginary[even] += oddImaginary
                    val nextWReal = wReal * wLengthReal - wImaginary * wLengthImaginary
                    wImaginary = wReal * wLengthImaginary + wImaginary * wLengthReal
                    wReal = nextWReal
                }
                offset += length
            }
            length = length shl 1
        }
    }
}
