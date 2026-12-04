package site.astrakeys.mobile

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Color
import android.graphics.Path
import android.graphics.PointF
import android.graphics.PixelFormat
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.max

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
    private var mappingMarker: TextView? = null
    private var markerParams: WindowManager.LayoutParams? = null
    private var mappingPitch = 60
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
        removeMappingMarker()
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
        val handle = panelText("✦", 18f)
        val play = panelText("▶", 16f).apply { setOnClickListener { startPlayback() } }
        val stop = panelText("■", 16f).apply { setOnClickListener { stopPlayback() } }
        val pedal = panelText("PEDAL", 11f).apply {
            setOnClickListener {
                pedalMode = !pedalMode
                text = if (pedalMode) "PEDAL ●" else "PEDAL"
                alpha = if (pedalMode) 1f else 0.7f
            }
        }
        val map = panelText("MAP", 11f).apply { setOnClickListener { showMappingMarker() } }
        val close = panelText("×", 18f).apply { setOnClickListener { removeFloatingControls() } }
        listOf(handle, play, stop, pedal, map, close).forEach { root.addView(it) }

        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.END
            x = dp(14)
            y = dp(90)
        }
        handle.setOnTouchListener(PanelDragListener(params, manager, root))
        floatingPanel = root
        runCatching { manager.addView(root, params) }
            .onFailure {
                floatingPanel = null
                android.util.Log.e("AstraKeys", "Could not add accessibility controls", it)
            }
    }

    fun removeFloatingControls() {
        removeMappingMarker()
        val panel = floatingPanel ?: return
        floatingPanel = null
        runCatching { windowManager?.removeView(panel) }
    }

    fun showMappingMarker(startPitch: Int = 60) {
        if (mappingMarker != null) return
        mappingPitch = startPitch.coerceIn(36, 96)
        val manager = windowManager ?: return
        val marker = TextView(this).apply {
            text = pitchName(mappingPitch) + "\nПЕРЕТАЩИ"
            textSize = 12f
            gravity = Gravity.CENTER
            setTextColor(Color.WHITE)
            setPadding(dp(12), dp(8), dp(12), dp(8))
            background = GradientDrawable().apply {
                setColor(0xCC7168D9.toInt())
                cornerRadius = dp(15).toFloat()
                setStroke(dp(2), Color.WHITE)
            }
            contentDescription = "Перетащите метку на клавишу " + pitchName(mappingPitch)
        }
        val width = resources.displayMetrics.widthPixels
        val height = resources.displayMetrics.heightPixels
        val params = WindowManager.LayoutParams(
            dp(92),
            dp(64),
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = max(dp(8), width / 2 - dp(46))
            y = (height * 0.72f).toInt()
        }
        marker.setOnTouchListener(PanelDragListener(params, manager, marker))
        mappingMarker = marker
        markerParams = params
        runCatching { manager.addView(marker, params) }
            .onFailure {
                mappingMarker = null
                markerParams = null
                Toast.makeText(this, "Не удалось показать метку", Toast.LENGTH_SHORT).show()
            }
        showMappingButtons()
    }

    private fun showMappingButtons() {
        val root = floatingPanel as? LinearLayout ?: return
        if (root.findViewWithTag<View>("mapping-controls") != null) return
        val controls = LinearLayout(this).apply {
            tag = "mapping-controls"
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val previous = panelText("‹", 18f).apply {
            setOnClickListener { mappingPitch = (mappingPitch - 1).coerceAtLeast(36); refreshMarker() }
        }
        val next = panelText("›", 18f).apply {
            setOnClickListener { mappingPitch = (mappingPitch + 1).coerceAtMost(96); refreshMarker() }
        }
        val save = panelText("✓", 18f).apply { setOnClickListener { saveMappingPoint() } }
        val close = panelText("×", 18f).apply { setOnClickListener { removeMappingMarker() } }
        listOf(previous, next, save, close).forEach { controls.addView(it) }
        root.addView(controls, root.childCount - 1)
    }

    private fun refreshMarker() {
        mappingMarker?.text = pitchName(mappingPitch) + "\nПЕРЕТАЩИ"
        mappingMarker?.contentDescription = "Перетащите метку на клавишу " + pitchName(mappingPitch)
    }

    private fun saveMappingPoint() {
        val params = markerParams ?: return
        val marker = mappingMarker ?: return
        val width = resources.displayMetrics.widthPixels.toFloat().coerceAtLeast(1f)
        val height = resources.displayMetrics.heightPixels.toFloat().coerceAtLeast(1f)
        val point = KeyPosition(
            ((params.x + dp(46)) / width).coerceIn(0f, 1f),
            ((params.y + dp(32)) / height).coerceIn(0f, 1f)
        )
        val old = MobileStore.loadLayout(this)
        MobileStore.saveLayout(
            this,
            old.copy(positions = old.positions + (mappingPitch to point))
        )
        // Keep the prepared playback snapshot in sync with newly calibrated coordinates.
        val prefs = getSharedPreferences("astrakeys_android", MODE_PRIVATE)
        val transport = runCatching {
            JSONObject(prefs.getString("current_transport", "{}") ?: "{}")
        }.getOrDefault(JSONObject())
        val transportPositions = transport.optJSONObject("positions") ?: JSONObject()
        transportPositions.put(mappingPitch.toString(), org.json.JSONArray().put(point.x.toDouble()).put(point.y.toDouble()))
        transport.put("positions", transportPositions)
        prefs.edit().putString("current_transport", transport.toString()).apply()
        Toast.makeText(this, "Сохранено: " + pitchName(mappingPitch), Toast.LENGTH_SHORT).show()
        if (mappingPitch < 96) {
            mappingPitch++
            refreshMarker()
        } else {
            removeMappingMarker()
        }
    }

    private fun removeMappingMarker() {
        val marker = mappingMarker ?: return
        mappingMarker = null
        markerParams = null
        runCatching { windowManager?.removeView(marker) }
        val root = floatingPanel as? LinearLayout
        root?.findViewWithTag<View>("mapping-controls")?.let { controls ->
            root.removeView(controls)
        }
    }

    fun startPlayback() {
        if (!playing.compareAndSet(false, true)) return
        val transport = readTransport() ?: run {
            playing.set(false)
            Toast.makeText(this, "Сначала выберите песню в AstraKeys", Toast.LENGTH_SHORT).show()
            return
        }
        val events = transport.optJSONArray("events")
        if (events == null || events.length() == 0) {
            playing.set(false)
            Toast.makeText(this, "В плейлисте нет нот", Toast.LENGTH_SHORT).show()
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
        handler.postDelayed({ playing.set(false) }, (lastMs / speed).toLong() + 500L)
    }

    fun stopPlayback() {
        playing.set(false)
        handler.removeCallbacksAndMessages(null)
    }

    fun setPedalMode(enabled: Boolean) {
        pedalMode = enabled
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

    private fun panelText(label: String, size: Float): TextView =
        TextView(this).apply {
            text = label
            textSize = size
            gravity = Gravity.CENTER
            setTextColor(Color.WHITE)
            alpha = 0.86f
            setPadding(dp(9), dp(8), dp(9), dp(8))
            minWidth = dp(34)
        }

    private fun pitchName(pitch: Int): String {
        val names = listOf("C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B")
        return names[pitch.mod(12)] + (pitch / 12 - 1)
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    private class PanelDragListener(
        private val params: WindowManager.LayoutParams,
        private val manager: WindowManager,
        private val targetView: View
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
                    params.x = startX + (event.rawX - touchX).toInt()
                    params.y = startY + (event.rawY - touchY).toInt()
                    runCatching { manager.updateViewLayout(targetView, params) }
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
