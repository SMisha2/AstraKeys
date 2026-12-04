package site.astrakeys.mobile

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Color
import android.graphics.Path
import android.graphics.PointF
import android.graphics.RectF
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
import android.widget.ScrollView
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
    // Playback scheduling and Android gesture callbacks must use separate queues.
    // Removing a scheduled segment must never remove an in-flight gesture callback.
    private val handler = Handler(Looper.getMainLooper())
    private val gestureHandler = Handler(Looper.getMainLooper())
    private var scheduledSegment: Runnable? = null
    private var playbackGeneration = 0L
    private var stoppingPlayback = false
    private var windowManager: WindowManager? = null
    private var floatingPanel: View? = null
    private var playlistPopup: View? = null
    private var trackButton: TextView? = null
    private var areaSelector: View? = null
    private var mappingMarker: TextView? = null
    private var markerParams: WindowManager.LayoutParams? = null
    private var mappingPitch = 60
    private var mappingPedal = false
    private val playing = AtomicBoolean(false)
    private var pedalMode = false
    private var playbackSegments: List<TouchGestureSlice> = emptyList()
    private var playbackPositions = JSONObject()
    private var playbackEpochMs = 0L
    private var gestureInFlight = false
    private var stopRequested = false
    private var carriedStrokes = emptyMap<Int, GestureDescription.StrokeDescription>()

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        windowManager = getSystemService(WINDOW_SERVICE) as WindowManager
        // Playback only dispatches user-configured gestures. It does not need
        // accessibility events from other apps or access to their window content.
        runCatching {
            serviceInfo = serviceInfo.apply {
                eventTypes = 0
                packageNames = arrayOf(packageName)
            }
        }.onFailure {
            android.util.Log.w("AstraKeys", "Could not narrow accessibility event filters", it)
        }
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) = Unit

    override fun onInterrupt() {
        stopPlayback()
    }

    override fun onDestroy() {
        stopPlayback()
        removeMappingMarker()
        removePlaylistPicker()
        removeKeyboardAreaSelector()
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
        val songs = panelText("♫", 16f).apply {
            contentDescription = "Выбрать песню"
            setOnClickListener { togglePlaylistPicker() }
        }
        trackButton = songs
        updateTrackButton()
        val play = panelText("▶", 16f).apply { setOnClickListener { startPlayback() } }
        val stop = panelText("■", 16f).apply { setOnClickListener { stopPlayback() } }
        val pedal = panelText(if (pedalMode) "PEDAL ●" else "PEDAL", 11f).apply {
            alpha = if (pedalMode) 1f else 0.7f
            setOnClickListener {
                setPedalMode(!pedalMode)
                text = if (pedalMode) "PEDAL ●" else "PEDAL"
                alpha = if (pedalMode) 1f else 0.7f
            }
        }
        val map = panelText("AREA", 10f).apply {
            contentDescription = "Выделить область пианино"
            setOnClickListener { showKeyboardAreaSelector() }
        }
        val close = panelText("×", 18f).apply { setOnClickListener { removeFloatingControls() } }
        listOf(handle, songs, play, stop, pedal, map, close).forEach { root.addView(it) }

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
        removePlaylistPicker()
        removeKeyboardAreaSelector()
        val panel = floatingPanel ?: return
        floatingPanel = null
        trackButton = null
        runCatching { windowManager?.removeView(panel) }
    }

    private fun updateTrackButton() {
        val selected = MobileStore.selectedTrackId(this)
        val track = MobileStore.loadPlaylist(this).firstOrNull { it.id == selected }
            ?: MobileStore.loadPlaylist(this).firstOrNull()
        trackButton?.text = "♫"
        trackButton?.contentDescription = track?.let { "Выбрано: ${it.title}. Нажмите, чтобы сменить песню" }
            ?: "Плейлист пуст. Нажмите, чтобы выбрать песню"
    }

    private fun togglePlaylistPicker() {
        if (playlistPopup != null) {
            removePlaylistPicker()
            return
        }
        val manager = windowManager ?: return
        val tracks = MobileStore.loadPlaylist(this)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(10), dp(10), dp(10), dp(10))
            background = GradientDrawable().apply {
                setColor(Color.rgb(22, 24, 43))
                cornerRadius = dp(18).toFloat()
                setStroke(dp(1), Color.rgb(95, 96, 155))
            }
        }
        val heading = panelText("ВЫБЕРИ ПЕСНЮ", 11f).apply {
            setTextColor(Color.rgb(117, 215, 232))
            isClickable = false
        }
        container.addView(heading)
        if (tracks.isEmpty()) {
            val empty = panelText("Плейлист пуст", 12f)
            container.addView(empty)
        } else {
            val scroll = ScrollView(this)
            val list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            val selectedId = MobileStore.selectedTrackId(this)
            tracks.forEach { track ->
                val row = TextView(this).apply {
                    text = (if (track.id == selectedId) "✓  " else "") + track.title +
                        " · ${track.events.size} нот · ${track.sourceType}"
                    textSize = 12f
                    setTextColor(Color.WHITE)
                    setPadding(dp(12), dp(10), dp(12), dp(10))
                    isClickable = true
                    background = GradientDrawable().apply {
                        setColor(if (track.id == selectedId) Color.rgb(58, 55, 104) else Color.rgb(35, 40, 62))
                        cornerRadius = dp(12).toFloat()
                    }
                    setOnClickListener { selectPlaylistTrack(track.id) }
                }
                val spacer = View(this).apply { layoutParams = LinearLayout.LayoutParams(1, dp(5)) }
                list.addView(row, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
                list.addView(spacer)
            }
            scroll.addView(list)
            container.addView(scroll, LinearLayout.LayoutParams(dp(280), dp(280)))
        }
        val close = panelText("Закрыть", 11f).apply { setOnClickListener { removePlaylistPicker() } }
        container.addView(close)
        val params = WindowManager.LayoutParams(
            dp(300),
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.END
            x = dp(12)
            y = dp(148)
        }
        playlistPopup = container
        runCatching { manager.addView(container, params) }
            .onFailure {
                playlistPopup = null
                android.util.Log.e("AstraKeys", "Could not show playlist picker", it)
                Toast.makeText(this, "Не удалось открыть список песен", Toast.LENGTH_SHORT).show()
            }
    }

    private fun selectPlaylistTrack(trackId: String) {
        val track = MobileStore.loadPlaylist(this).firstOrNull { it.id == trackId } ?: return
        if (playing.get() || gestureInFlight || carriedStrokes.isNotEmpty()) stopPlayback()
        MobileStore.setSelectedTrackId(this, track.id)
        MobileStore.saveTransport(
            this,
            track,
            MobileStore.speed(this),
            MobileStore.pedalMode(this),
            MobileStore.loadLayout(this)
        )
        updateTrackButton()
        removePlaylistPicker()
        Toast.makeText(this, "Выбрано: ${track.title}", Toast.LENGTH_SHORT).show()
    }

    private fun removePlaylistPicker() {
        val popup = playlistPopup ?: return
        playlistPopup = null
        runCatching { windowManager?.removeView(popup) }
    }

    fun showMappingMarker(startPitch: Int = 60, targetPedal: Boolean = false) {
        if (mappingMarker != null) return
        mappingPitch = startPitch.coerceIn(36, 96)
        mappingPedal = targetPedal
        val manager = windowManager ?: return
        val marker = TextView(this).apply {
            text = if (mappingPedal) "PEDAL\nПЕРЕТАЩИ" else pitchName(mappingPitch) + "\nПЕРЕТАЩИ"
            textSize = 12f
            gravity = Gravity.CENTER
            setTextColor(Color.WHITE)
            setPadding(dp(12), dp(8), dp(12), dp(8))
            background = GradientDrawable().apply {
                setColor(0xCC7168D9.toInt())
                cornerRadius = dp(15).toFloat()
                setStroke(dp(2), Color.WHITE)
            }
            contentDescription = if (mappingPedal) "Перетащите метку на кнопку педали" else "Перетащите метку на клавишу " + pitchName(mappingPitch)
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

    fun showKeyboardAreaSelector() {
        if (areaSelector != null) return
        val manager = windowManager ?: return
        val selector = KeyboardAreaSelectorView(
            context = this,
            onAreaSelected = { rect ->
                val location = IntArray(2)
                areaSelector?.getLocationOnScreen(location)
                applyKeyboardArea(rect, location[0], location[1])
                removeKeyboardAreaSelector()
            },
            onCancel = { removeKeyboardAreaSelector() }
        )
        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
            PixelFormat.TRANSLUCENT
        )
        areaSelector = selector
        runCatching { manager.addView(selector, params) }
            .onFailure {
                areaSelector = null
                android.util.Log.e("AstraKeys", "Could not show keyboard area selector", it)
                Toast.makeText(this, "Не удалось открыть выделение области", Toast.LENGTH_SHORT).show()
            }
    }

    private fun removeKeyboardAreaSelector() {
        val selector = areaSelector ?: return
        areaSelector = null
        runCatching { windowManager?.removeView(selector) }
    }

    private fun applyKeyboardArea(rect: RectF, offsetX: Int, offsetY: Int) {
        val screenWidth = resources.displayMetrics.widthPixels.toFloat().coerceAtLeast(1f)
        val screenHeight = resources.displayMetrics.heightPixels.toFloat().coerceAtLeast(1f)
        val area = KeyboardArea(
            left = ((rect.left + offsetX) / screenWidth).coerceIn(0f, 1f),
            top = ((rect.top + offsetY) / screenHeight).coerceIn(0f, 1f),
            right = ((rect.right + offsetX) / screenWidth).coerceIn(0f, 1f),
            bottom = ((rect.bottom + offsetY) / screenHeight).coerceIn(0f, 1f)
        )
        val positions = runCatching { KeyboardAreaMapper.fromArea(area) }.getOrElse {
            Toast.makeText(this, "Область слишком маленькая. Выдели все клавиши от C2 до C7.", Toast.LENGTH_LONG).show()
            return
        }
        val old = MobileStore.loadLayout(this)
        MobileStore.saveLayout(this, old.copy(positions = positions))

        // Keep the transport snapshot in sync without changing the selected track or pedal.
        val prefs = getSharedPreferences("astrakeys_android", MODE_PRIVATE)
        val transport = runCatching {
            JSONObject(prefs.getString("current_transport", "{}") ?: "{}")
        }.getOrDefault(JSONObject())
        val positionsJson = JSONObject()
        positions.forEach { (pitch, point) ->
            positionsJson.put(
                pitch.toString(),
                org.json.JSONArray().put(point.x.toDouble()).put(point.y.toDouble())
            )
        }
        transport.put("positions", positionsJson)
        prefs.edit().putString("current_transport", transport.toString()).apply()
        Toast.makeText(this, "Готово: автоматически настроены 61 клавиша C2–C7", Toast.LENGTH_LONG).show()
    }

    private fun showMappingButtons() {
        val root = floatingPanel as? LinearLayout ?: return
        if (root.findViewWithTag<View>("mapping-controls") != null) return
        val controls = LinearLayout(this).apply {
            tag = "mapping-controls"
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        if (!mappingPedal) {
            val previous = panelText("‹", 18f).apply {
                setOnClickListener { mappingPitch = (mappingPitch - 1).coerceAtLeast(36); refreshMarker() }
            }
            val next = panelText("›", 18f).apply {
                setOnClickListener { mappingPitch = (mappingPitch + 1).coerceAtMost(96); refreshMarker() }
            }
            controls.addView(previous)
            controls.addView(next)
        }
        val save = panelText("✓", 18f).apply { setOnClickListener { saveMappingPoint() } }
        val close = panelText("×", 18f).apply { setOnClickListener { removeMappingMarker() } }
        controls.addView(save)
        controls.addView(close)
        root.addView(controls, root.childCount - 1)
    }

    private fun refreshMarker() {
        mappingMarker?.text = if (mappingPedal) "PEDAL\nПЕРЕТАЩИ" else pitchName(mappingPitch) + "\nПЕРЕТАЩИ"
        mappingMarker?.contentDescription = if (mappingPedal) {
            "Перетащите метку на кнопку педали"
        } else {
            "Перетащите метку на клавишу " + pitchName(mappingPitch)
        }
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
        val updatedLayout = if (mappingPedal) {
            old.copy(pedalPosition = point)
        } else {
            old.copy(positions = old.positions + (mappingPitch to point))
        }
        MobileStore.saveLayout(this, updatedLayout)
        // Keep the prepared playback snapshot in sync with newly calibrated coordinates.
        val prefs = getSharedPreferences("astrakeys_android", MODE_PRIVATE)
        val transport = runCatching {
            JSONObject(prefs.getString("current_transport", "{}") ?: "{}")
        }.getOrDefault(JSONObject())
        val transportPositions = transport.optJSONObject("positions") ?: JSONObject()
        if (mappingPedal) {
            transport.put("pedalPosition", org.json.JSONArray().put(point.x.toDouble()).put(point.y.toDouble()))
        } else {
            transportPositions.put(mappingPitch.toString(), org.json.JSONArray().put(point.x.toDouble()).put(point.y.toDouble()))
            transport.put("positions", transportPositions)
        }
        prefs.edit().putString("current_transport", transport.toString()).apply()
        Toast.makeText(
            this,
            if (mappingPedal) "Координата педали сохранена" else "Сохранено: " + pitchName(mappingPitch),
            Toast.LENGTH_SHORT
        ).show()
        if (!mappingPedal && mappingPitch < 96) {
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
        mappingPedal = false
        runCatching { windowManager?.removeView(marker) }
        val root = floatingPanel as? LinearLayout
        root?.findViewWithTag<View>("mapping-controls")?.let { controls ->
            root.removeView(controls)
        }
    }

    fun isPlaybackActive(): Boolean =
        playing.get() || gestureInFlight || scheduledSegment != null || stoppingPlayback

    fun startPlayback(): Boolean {
        if (stoppingPlayback || gestureInFlight) {
            Toast.makeText(this, "Завершаю предыдущие касания. Повтори запуск через мгновение.", Toast.LENGTH_SHORT).show()
            return false
        }
        if (!playing.compareAndSet(false, true)) return false
        try {
            playbackGeneration += 1L
            val session = playbackGeneration
            cancelScheduledSegment()
            val transport = readTransport() ?: run {
                playing.set(false)
                Toast.makeText(this, "Сначала выберите песню в AstraKeys", Toast.LENGTH_SHORT).show()
                return false
            }
            val events = transport.optJSONArray("events")
            if (events == null || events.length() == 0) {
                playing.set(false)
                Toast.makeText(this, "В плейлисте нет нот", Toast.LENGTH_SHORT).show()
                return false
            }

            val speed = transport.optDouble("speed", 1.0).toFloat().coerceIn(0.1f, 5f)
            val requestedPedalMode = transport.optBoolean("pedalMode", pedalMode)
            val pedalPoint = pedalPoint(transport)
            pedalMode = requestedPedalMode && pedalPoint != null
            if (requestedPedalMode && pedalPoint == null) {
                Toast.makeText(this, "Педаль не откалибрована — играю без неё", Toast.LENGTH_LONG).show()
            }
            playbackPositions = transport.optJSONObject("positions") ?: JSONObject()
            val noteEvents = buildList {
                for (index in 0 until events.length()) {
                    val note = events.optJSONObject(index) ?: continue
                    add(
                        NoteEvent(
                            startMs = note.optLong("startMs").coerceAtLeast(0L),
                            durationMs = note.optLong("durationMs", 100L).coerceIn(1L, Long.MAX_VALUE),
                            pitch = note.optInt("pitch").coerceIn(0, 127),
                            velocity = note.optInt("velocity", 90).coerceIn(1, 127)
                        )
                    )
                }
            }

            val platformStrokeLimit = GestureDescription.getMaxStrokeCount()
            val noteStrokeLimit = (platformStrokeLimit - if (pedalPoint != null) 1 else 0).coerceAtLeast(1)
            val plan = PlaybackTimeline.build(
                events = noteEvents,
                speed = speed,
                maxGestureDurationMs = minOf(5_000L, GestureDescription.getMaxGestureDuration()),
                maxStrokes = noteStrokeLimit
            )
            if (plan.segments.isEmpty()) {
                playing.set(false)
                Toast.makeText(this, "В плейлисте нет проигрываемых нот", Toast.LENGTH_SHORT).show()
                return false
            }
            if (plan.omittedNotes > 0) {
                Toast.makeText(
                    this,
                    "Пропущено нот из слишком больших одновременных аккордов: ${plan.omittedNotes}",
                    Toast.LENGTH_LONG
                ).show()
            }

            playbackSegments = plan.segments
            playbackEpochMs = SystemClock.elapsedRealtime()
            gestureInFlight = false
            stopRequested = false
            carriedStrokes = emptyMap()
            android.util.Log.i(
                "AstraKeys",
                "Playback prepared: notes=${noteEvents.size}, segments=${plan.segments.size}, speed=$speed"
            )
            return dispatchPlaybackSegment(0, emptyMap(), session)
        } catch (error: Exception) {
            android.util.Log.e("AstraKeys", "Playback startup failed; stopping safely", error)
            cancelScheduledSegment()
            playing.set(false)
            gestureInFlight = false
            stopRequested = false
            stoppingPlayback = false
            carriedStrokes = emptyMap()
            Toast.makeText(
                this,
                "Не удалось запустить проигрывание. Проверь файл и раскладку.",
                Toast.LENGTH_LONG
            ).show()
            return false
        }
    }

    private fun dispatchPlaybackSegment(
        index: Int,
        previousStrokes: Map<Int, GestureDescription.StrokeDescription>,
        session: Long
    ): Boolean {
        if (session != playbackGeneration || !playing.get()) {
            releaseCarriedStrokes(previousStrokes)
            carriedStrokes = emptyMap()
            return false
        }
        if (index !in playbackSegments.indices) {
            playing.set(false)
            releaseCarriedStrokes(previousStrokes)
            carriedStrokes = emptyMap()
            return false
        }

        val segment = playbackSegments[index]
        android.util.Log.i(
            "AstraKeys",
            "Dispatching segment ${index + 1}/${playbackSegments.size}: strokes=${segment.strokes.size}"
        )
        val targetElapsed = playbackEpochMs + segment.startMs
        val delay = targetElapsed - SystemClock.elapsedRealtime()
        if (delay > 0L) {
            scheduleSegment(delay) { dispatchPlaybackSegment(index, previousStrokes, session) }
            return true
        }

        val nextStrokes = mutableMapOf<Int, GestureDescription.StrokeDescription>()
        val gesture = try {
            val builder = GestureDescription.Builder()
            for (slice in segment.strokes) {
                val point = pointForPitch(slice.pitch)
                val path = Path().apply { moveTo(point.x, point.y) }
                val stroke = if (slice.isContinuation) {
                    val previous = previousStrokes[slice.noteId]
                        ?: throw IllegalStateException("Missing continued stroke for note ${slice.noteId}")
                    previous.continueStroke(
                        path,
                        slice.startOffsetMs,
                        slice.durationMs,
                        slice.willContinue
                    )
                } else {
                    GestureDescription.StrokeDescription(
                        path,
                        slice.startOffsetMs,
                        slice.durationMs,
                        slice.willContinue
                    )
                }
                builder.addStroke(stroke)
                if (slice.willContinue) nextStrokes[slice.noteId] = stroke
            }

            val pedalPoint = pedalPoint(readTransport())
            val pedalId = PEDAL_STROKE_ID
            val pedalWasHeld = previousStrokes[pedalId]
            if (pedalMode && pedalPoint != null) {
                val pedalPath = Path().apply { moveTo(pedalPoint.x, pedalPoint.y) }
                val willContinue = index < playbackSegments.lastIndex
                val pedalStroke = if (pedalWasHeld != null) {
                    pedalWasHeld.continueStroke(
                        pedalPath,
                        0L,
                        (segment.endMs - segment.startMs).coerceAtLeast(1L),
                        willContinue
                    )
                } else {
                    GestureDescription.StrokeDescription(
                        pedalPath,
                        0L,
                        (segment.endMs - segment.startMs).coerceAtLeast(1L),
                        willContinue
                    )
                }
                builder.addStroke(pedalStroke)
                if (willContinue) nextStrokes[pedalId] = pedalStroke
            } else if (pedalWasHeld != null) {
                // Release a previously held external pedal at the next segment boundary.
                builder.addStroke(pedalWasHeld.continueStroke(pedalWasHeld.path, 0L, 30L, false))
            }
            builder.build()
        } catch (error: Exception) {
            android.util.Log.e("AstraKeys", "Could not build playback gesture; stopping safely", error)
            playing.set(false)
            gestureInFlight = false
            stoppingPlayback = true
            carriedStrokes = emptyMap()
            Toast.makeText(this, "Не удалось подготовить касания. Проигрывание остановлено.", Toast.LENGTH_LONG).show()
            releaseCarriedStrokes(previousStrokes) { stoppingPlayback = false }
            return false
        }
        gestureInFlight = true
        val accepted = runCatching {
            dispatchGesture(
            gesture,
            object : GestureResultCallback() {
                override fun onCompleted(gestureDescription: GestureDescription?) {
                    gestureInFlight = false
                    carriedStrokes = nextStrokes
                    if (session != playbackGeneration || !playing.get() || stopRequested) {
                        stopRequested = false
                        playing.set(false)
                        carriedStrokes = emptyMap()
                        releaseCarriedStrokes(nextStrokes) { stoppingPlayback = false }
                        return
                    }
                    val nextIndex = index + 1
                    if (nextIndex > playbackSegments.lastIndex) {
                        playing.set(false)
                        stoppingPlayback = true
                        carriedStrokes = emptyMap()
                        releaseCarriedStrokes(nextStrokes) { stoppingPlayback = false }
                        return
                    }
                    val nextSegment = playbackSegments[nextIndex]
                    val nextTarget = playbackEpochMs + nextSegment.startMs
                    val wait = (nextTarget - SystemClock.elapsedRealtime()).coerceAtLeast(0L)
                    scheduleSegment(wait) {
                        dispatchPlaybackSegment(nextIndex, nextStrokes, session)
                    }
                }

                override fun onCancelled(gestureDescription: GestureDescription?) {
                    gestureInFlight = false
                    stopRequested = false
                    carriedStrokes = emptyMap()
                    playing.set(false)
                    stoppingPlayback = false
                    cancelScheduledSegment()
                    if (session == playbackGeneration) {
                        Toast.makeText(this@PianoAccessService, "Проигрывание прервано системой или касанием", Toast.LENGTH_SHORT).show()
                    }
                }
            },
            gestureHandler
            )
        }.onFailure {
            android.util.Log.e("AstraKeys", "Android rejected playback gesture with an exception", it)
        }.getOrDefault(false)
        if (!accepted) {
            gestureInFlight = false
            playing.set(false)
            stoppingPlayback = true
            carriedStrokes = emptyMap()
            releaseCarriedStrokes(previousStrokes) { stoppingPlayback = false }
            Toast.makeText(this, "Android не принял жест проигрывания", Toast.LENGTH_SHORT).show()
        }
        return accepted
    }

    private fun pedalPoint(transport: JSONObject?): PointF? {
        val raw = transport?.optJSONArray("pedalPosition") ?: return null
        if (raw.length() < 2) return null
        val normalizedX = raw.optDouble(0, Double.NaN)
        val normalizedY = raw.optDouble(1, Double.NaN)
        if (!normalizedX.isFinite() || !normalizedY.isFinite()) return null

        val width = resources.displayMetrics.widthPixels.coerceAtLeast(1).toFloat()
        val height = resources.displayMetrics.heightPixels.coerceAtLeast(1).toFloat()
        return PointF(
            normalizedX.toFloat().coerceIn(0.005f, 0.995f) * width,
            normalizedY.toFloat().coerceIn(0.005f, 0.995f) * height
        )
    }

    private fun pointForPitch(pitch: Int): PointF {
        val raw = playbackPositions.optJSONArray(pitch.toString())
        val storedX = raw?.takeIf { it.length() >= 2 }?.optDouble(0, Double.NaN)
        val storedY = raw?.takeIf { it.length() >= 2 }?.optDouble(1, Double.NaN)
        val fallbackX = 0.08f + (pitch - 36).coerceIn(0, 60) / 60f * 0.84f
        val x = storedX?.takeIf { it.isFinite() }?.toFloat() ?: fallbackX
        val y = storedY?.takeIf { it.isFinite() }?.toFloat() ?: 0.84f
        val width = resources.displayMetrics.widthPixels.coerceAtLeast(1).toFloat()
        val height = resources.displayMetrics.heightPixels.coerceAtLeast(1).toFloat()
        return PointF(
            x.coerceIn(0.005f, 0.995f) * width,
            y.coerceIn(0.005f, 0.995f) * height
        )
    }

    private fun scheduleSegment(delayMs: Long, action: () -> Unit) {
        cancelScheduledSegment()
        val task = Runnable {
            scheduledSegment = null
            try {
                action()
            } catch (error: Exception) {
                android.util.Log.e("AstraKeys", "Scheduled playback segment failed; stopping safely", error)
                stopPlayback()
                Toast.makeText(
                    this,
                    "Проигрывание остановлено из-за ошибки. Проверь файл и раскладку.",
                    Toast.LENGTH_LONG
                ).show()
            }
        }
        scheduledSegment = task
        handler.postDelayed(task, delayMs.coerceAtLeast(0L))
    }

    private fun cancelScheduledSegment() {
        scheduledSegment?.let(handler::removeCallbacks)
        scheduledSegment = null
    }

    private fun releaseCarriedStrokes(
        strokes: Map<Int, GestureDescription.StrokeDescription>,
        onFinished: (() -> Unit)? = null
    ) {
        if (strokes.isEmpty()) {
            onFinished?.invoke()
            return
        }
        val builder = GestureDescription.Builder()
        var added = 0
        strokes.values.forEach { stroke ->
            runCatching {
                // A continued stroke is the supported Android mechanism for lifting
                // a pointer that was intentionally held across gesture segments.
                builder.addStroke(stroke.continueStroke(stroke.path, 0L, 30L, false))
                added += 1
            }.onFailure {
                android.util.Log.w("AstraKeys", "Could not continue a held stroke for release", it)
            }
        }
        if (added == 0) {
            onFinished?.invoke()
            return
        }
        val callback = object : GestureResultCallback() {
            override fun onCompleted(gestureDescription: GestureDescription?) {
                onFinished?.invoke()
            }

            override fun onCancelled(gestureDescription: GestureDescription?) {
                onFinished?.invoke()
            }
        }
        runCatching {
            val accepted = dispatchGesture(builder.build(), callback, gestureHandler)
            if (!accepted) onFinished?.invoke()
        }.onFailure {
            android.util.Log.e("AstraKeys", "Failed to release held touches", it)
            onFinished?.invoke()
        }
    }

    fun stopPlayback() {
        val hadSession = playing.get() || gestureInFlight ||
            carriedStrokes.isNotEmpty() || scheduledSegment != null
        if (!hadSession) return

        playing.set(false)
        playbackGeneration += 1L
        cancelScheduledSegment()
        stoppingPlayback = true

        if (gestureInFlight) {
            // Do not remove the callback queue: onCompleted must run so the
            // continued pointers can be released safely after the active segment.
            stopRequested = true
        } else {
            val strokesToRelease = carriedStrokes
            carriedStrokes = emptyMap()
            stopRequested = false
            releaseCarriedStrokes(strokesToRelease) {
                stoppingPlayback = false
            }
        }
    }

    fun setPedalMode(enabled: Boolean) {
        if (enabled && pedalPoint(readTransport()) == null) {
            pedalMode = false
            Toast.makeText(this, "Сначала настрой координату педали во вкладке «Клавиши».", Toast.LENGTH_LONG).show()
            return
        }
        pedalMode = enabled
    }

    private fun readTransport(): JSONObject? {
        val prefs = getSharedPreferences("astrakeys_android", MODE_PRIVATE)
        val raw = prefs.getString("current_transport", null) ?: return null
        return runCatching { JSONObject(raw) }.getOrNull()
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
        private const val PEDAL_STROKE_ID = -1

        @Volatile
        var instance: PianoAccessService? = null
            private set
    }
}
