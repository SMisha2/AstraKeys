package site.astrakeys.mobile

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Path
import android.graphics.PointF
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.view.accessibility.AccessibilityEvent
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.max
import kotlin.math.min

/**
 * User-enabled touch bridge for the on-screen piano.
 *
 * The service never inspects window contents. It only sends gestures to
 * user-configured normalized screen coordinates. Enable it manually in
 * Android Accessibility settings, then use the floating transport panel.
 */
class PianoAccessService : AccessibilityService() {
    private val handler = Handler(Looper.getMainLooper())
    private var windowManager: WindowManager? = null
    private var floatingPanel: View? = null
    private val playing = AtomicBoolean(false)
    private var pedalMode = false

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        windowManager = getSystemService(WINDOW_SERVICE) as WindowManager
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) = Unit

    override fun onInterrupt() {
        stopPlayback()
    }

    override fun onDestroy() {
        stopPlayback()
        removeFloatingControls()
        if (instance === this) instance = null
        super.onDestroy()
    }

    fun showFloatingControls() {
        if (floatingPanel != null) return
        val manager = windowManager ?: return
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(10), dp(8), dp(10), dp(8))
            background = GradientDrawable().apply {
                setColor(Color.rgb(22, 24, 43))
                cornerRadius = dp(24).toFloat()
                setStroke(dp(1), Color.rgb(95, 96, 155))
            }
        }
        val handle = TextView(this).apply {
            text = "✦"
            textSize = 18f
            setTextColor(Color.rgb(180, 176, 255))
            setPadding(dp(4), 0, dp(8), 0)
            contentDescription = "Переместить панель AstraKeys"
        }
        val play = panelButton("▶") { startPlayback() }
        val stop = panelButton("■") { stopPlayback() }
        val pedal = panelButton("PEDAL") {
            pedalMode = !pedalMode
            it.text = if (pedalMode) "PEDAL ●" else "PEDAL"
            it.alpha = if (pedalMode) 1f else 0.7f
        }
        val close = panelButton("×") { removeFloatingControls() }
        root.addView(handle)
        root.addView(play)
        root.addView(stop)
        root.addView(pedal)
        root.addView(close)

        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            android.graphics.PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.END
            x = dp(14)
            y = dp(90)
        }
        handle.setOnTouchListener(PanelDragListener(params, manager))
        floatingPanel = root
        runCatching { manager.addView(root, params) }
            .onFailure {
                floatingPanel = null
                android.util.Log.e("AstraKeys", "Could not add accessibility controls", it)
            }
    }

    fun removeFloatingControls() {
        val panel = floatingPanel ?: return
        floatingPanel = null
        runCatching { windowManager?.removeView(panel) }
    }

    fun startPlayback() {
        if (!playing.compareAndSet(false, true)) return
        val transport = readTransport() ?: run {
            playing.set(false)
            return
        }
        val events = transport.optJSONArray("events")
        if (events == null || events.length() == 0) {
            playing.set(false)
            return
        }
        val positions = transport.optJSONObject("positions") ?: JSONObject()
        val speed = transport.optDouble("speed", 1.0).toFloat().coerceIn(0.1f, 5f)
        pedalMode = transport.optBoolean("pedalMode", pedalMode)

        data class Item(val start: Long, val duration: Long, val pitch: Int)
        val items = buildList {
            for (index in 0 until events.length()) {
                val note = events.optJSONObject(index) ?: continue
                add(
                    Item(
                        note.optLong("startMs").coerceAtLeast(0),
                        note.optLong("durationMs", 100).coerceIn(1, 10_000),
                        note.optInt("pitch").coerceIn(0, 127)
                    )
                )
            }
        }.sortedBy { it.start }

        val groups = items.groupBy { it.start / 8L }.toList().sortedBy { it.first }
        val startedAt = SystemClock.elapsedRealtime()
        groups.forEach { (bucket, chord) ->
            if (!playing.get()) return@forEach
            val songMs = bucket * 8L
            val delayMs = max(0L, (songMs / speed).toLong() - (SystemClock.elapsedRealtime() - startedAt))
            handler.postDelayed({
                if (playing.get()) {
                    val points = chord.mapNotNull { item ->
                        val raw = positions.optJSONArray(item.pitch.toString())
                        if (raw != null && raw.length() >= 2) {
                            PointF(
                                raw.optDouble(0).toFloat().coerceIn(0f, 1f) * resources.displayMetrics.widthPixels,
                                raw.optDouble(1).toFloat().coerceIn(0f, 1f) * resources.displayMetrics.heightPixels
                            )
                        } else {
                            val x = 0.08f + (item.pitch - 36).coerceIn(0, 60) / 60f * 0.84f
                            PointF(x * resources.displayMetrics.widthPixels, 0.84f * resources.displayMetrics.heightPixels)
                        }
                    }
                    dispatchChordTap(points)
                }
            }, delayMs)
        }
        val lastMs = items.maxOfOrNull { it.start } ?: 0L
        val finishDelay = (lastMs / speed).toLong() + 500L
        handler.postDelayed({ playing.set(false) }, finishDelay)
    }

    fun stopPlayback() {
        playing.set(false)
        handler.removeCallbacksAndMessages(null)
    }

    private fun readTransport(): JSONObject? {
        val prefs = getSharedPreferences("astrakeys_android", MODE_PRIVATE)
        val raw = prefs.getString("current_transport", null) ?: return null
        return runCatching { JSONObject(raw) }.getOrNull()
    }

    private fun dispatchChordTap(points: List<PointF>) {
        if (points.isEmpty()) return
        val builder = GestureDescription.Builder()
        points.take(10).forEach { point ->
            val path = Path().apply {
                moveTo(point.x, point.y)
                lineTo(point.x + 0.5f, point.y + 0.5f)
            }
            builder.addStroke(
                GestureDescription.StrokeDescription(path, 0, if (pedalMode) 75L else 45L)
            )
        }
        dispatchGesture(builder.build(), null, handler)
    }

    private fun panelButton(label: String, action: (TextView) -> Unit): TextView =
        TextView(this).apply {
            text = label
            textSize = if (label == "PEDAL") 11f else 16f
            gravity = Gravity.CENTER
            setTextColor(Color.WHITE)
            alpha = 0.82f
            setPadding(dp(9), dp(8), dp(9), dp(8))
            setOnClickListener { action(this) }
        }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    private class PanelDragListener(
        private val params: WindowManager.LayoutParams,
        private val manager: WindowManager
    ) : View.OnTouchListener {
        private var startX = 0
        private var startY = 0
        private var touchX = 0f
        private var touchY = 0f

        override fun onTouch(view: View, event: MotionEvent): Boolean {
            when (event.action) {
                MotionEvent.ACTION_DOWN -> {
                    startX = params.x
                    startY = params.y
                    touchX = event.rawX
                    touchY = event.rawY
                    return true
                }
                MotionEvent.ACTION_MOVE -> {
                    params.x = startX - (event.rawX - touchX).toInt()
                    params.y = startY + (event.rawY - touchY).toInt()
                    runCatching { manager.updateViewLayout(view.rootView, params) }
                    return true
                }
                MotionEvent.ACTION_UP -> return true
            }
            return false
        }
    }

    companion object {
        @Volatile
        var instance: PianoAccessService? = null
            private set
    }
}
