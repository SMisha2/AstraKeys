package site.astrakeys.mobile

import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

data class NoteEvent(
    val startMs: Long,
    val durationMs: Long,
    val pitch: Int,
    val velocity: Int = 90
)

data class PlaylistTrack(
    val id: String = UUID.randomUUID().toString(),
    val title: String,
    val sourceName: String,
    val sourceType: String,
    val events: List<NoteEvent>,
    val durationMs: Long,
    val transcriptionNote: String = ""
)

data class KeyPosition(val x: Float, val y: Float)

data class KeyboardLayout(
    val id: String = UUID.randomUUID().toString(),
    val name: String,
    val positions: Map<Int, KeyPosition>,
    val pedalPosition: KeyPosition? = null
) {
    companion object {
        fun default(): KeyboardLayout {
            val positions = (36..96).associate { pitch ->
                val x = 0.08f + ((pitch - 36).toFloat() / 60f) * 0.84f
                pitch to KeyPosition(x, 0.84f)
            }
            return KeyboardLayout(name = "Экранное пианино", positions = positions)
        }
    }
}

object MobileStore {
    private const val PREFS = "astrakeys_android"
    private const val PLAYLIST = "playlist_json"
    private const val LAYOUT = "layout_json"
    private const val SELECTED = "selected_track"
    private const val SPEED = "playback_speed"
    private const val PEDAL_MODE = "pedal_mode"

    fun savePlaylist(context: android.content.Context, tracks: List<PlaylistTrack>) {
        val array = JSONArray()
        tracks.forEach { track ->
            val item = JSONObject()
                .put("id", track.id)
                .put("title", track.title)
                .put("sourceName", track.sourceName)
                .put("sourceType", track.sourceType)
                .put("durationMs", track.durationMs)
                .put("transcriptionNote", track.transcriptionNote)
            val events = JSONArray()
            track.events.forEach { note ->
                events.put(
                    JSONObject()
                        .put("startMs", note.startMs)
                        .put("durationMs", note.durationMs)
                        .put("pitch", note.pitch)
                        .put("velocity", note.velocity)
                )
            }
            item.put("events", events)
            array.put(item)
        }
        prefs(context).edit().putString(PLAYLIST, array.toString()).apply()
    }

    fun loadPlaylist(context: android.content.Context): List<PlaylistTrack> {
        val raw = prefs(context).getString(PLAYLIST, null) ?: return emptyList()
        return runCatching {
            val array = JSONArray(raw)
            buildList {
                for (i in 0 until array.length()) {
                    val item = array.getJSONObject(i)
                    val notes = item.optJSONArray("events") ?: JSONArray()
                    val events = buildList {
                        for (j in 0 until notes.length()) {
                            val note = notes.getJSONObject(j)
                            add(
                                NoteEvent(
                                    startMs = note.optLong("startMs"),
                                    durationMs = note.optLong("durationMs", 120L).coerceAtLeast(1L),
                                    pitch = note.optInt("pitch").coerceIn(0, 127),
                                    velocity = note.optInt("velocity", 90).coerceIn(1, 127)
                                )
                            )
                        }
                    }
                    add(
                        PlaylistTrack(
                            id = item.optString("id", UUID.randomUUID().toString()),
                            title = item.optString("title", "Без названия"),
                            sourceName = item.optString("sourceName", ""),
                            sourceType = item.optString("sourceType", "MIDI"),
                            events = events,
                            durationMs = item.optLong("durationMs"),
                            transcriptionNote = item.optString("transcriptionNote", "")
                        )
                    )
                }
            }
        }.getOrDefault(emptyList())
    }

    fun saveLayout(context: android.content.Context, layout: KeyboardLayout) {
        val positions = JSONObject()
        layout.positions.forEach { (pitch, point) ->
            positions.put(pitch.toString(), JSONArray().put(point.x.toDouble()).put(point.y.toDouble()))
        }
        val pedal = layout.pedalPosition?.let {
            JSONArray().put(it.x.toDouble()).put(it.y.toDouble())
        } ?: JSONObject.NULL
        val value = JSONObject().put("id", layout.id).put("name", layout.name)
            .put("positions", positions)
            .put("pedalPosition", pedal)
        prefs(context).edit().putString(LAYOUT, value.toString()).apply()
    }

    fun loadLayout(context: android.content.Context): KeyboardLayout {
        val raw = prefs(context).getString(LAYOUT, null) ?: return KeyboardLayout.default()
        return runCatching {
            val json = JSONObject(raw)
            val positionsJson = json.optJSONObject("positions") ?: JSONObject()
            val positions = buildMap {
                val keys = positionsJson.keys()
                while (keys.hasNext()) {
                    val key = keys.next()
                    val point = positionsJson.optJSONArray(key) ?: continue
                    if (point.length() < 2) continue
                    val pitch = key.toIntOrNull() ?: continue
                    put(
                        pitch,
                        KeyPosition(
                            point.optDouble(0).toFloat().coerceIn(0f, 1f),
                            point.optDouble(1).toFloat().coerceIn(0f, 1f)
                        )
                    )
                }
            }
            val pedalArray = json.optJSONArray("pedalPosition")
            val pedal = if (pedalArray != null && pedalArray.length() >= 2) {
                KeyPosition(
                    pedalArray.optDouble(0).toFloat().coerceIn(0f, 1f),
                    pedalArray.optDouble(1).toFloat().coerceIn(0f, 1f)
                )
            } else {
                null
            }
            KeyboardLayout(
                id = json.optString("id", UUID.randomUUID().toString()),
                name = json.optString("name", "Экранное пианино"),
                positions = positions.ifEmpty { KeyboardLayout.default().positions },
                pedalPosition = pedal
            )
        }.getOrDefault(KeyboardLayout.default())
    }

    fun saveTransport(context: android.content.Context, track: PlaylistTrack, speed: Float, pedalMode: Boolean, layout: KeyboardLayout) {
        val current = JSONObject()
        val events = JSONArray()
        track.events.forEach {
            events.put(JSONObject().put("startMs", it.startMs).put("durationMs", it.durationMs)
                .put("pitch", it.pitch).put("velocity", it.velocity))
        }
        val positions = JSONObject()
        layout.positions.forEach { (pitch, point) ->
            positions.put(pitch.toString(), JSONArray().put(point.x.toDouble()).put(point.y.toDouble()))
        }
        current.put("events", events)
        current.put("positions", positions)
        val pedal = layout.pedalPosition?.let {
            JSONArray().put(it.x.toDouble()).put(it.y.toDouble())
        } ?: JSONObject.NULL
        current.put("pedalPosition", pedal)
        current.put("speed", speed.toDouble())
        current.put("pedalMode", pedalMode)
        prefs(context).edit().putString("current_transport", current.toString()).apply()
    }

    fun selectedTrackId(context: android.content.Context): String? =
        prefs(context).getString(SELECTED, null)

    fun setSelectedTrackId(context: android.content.Context, id: String?) {
        prefs(context).edit().putString(SELECTED, id).apply()
    }

    fun speed(context: android.content.Context): Float =
        prefs(context).getFloat(SPEED, 1f).coerceIn(0.1f, 5f)

    fun setSpeed(context: android.content.Context, value: Float) {
        prefs(context).edit().putFloat(SPEED, value.coerceIn(0.1f, 5f)).apply()
    }

    fun pedalMode(context: android.content.Context): Boolean =
        prefs(context).getBoolean(PEDAL_MODE, false)

    fun setPedalMode(context: android.content.Context, value: Boolean) {
        prefs(context).edit().putBoolean(PEDAL_MODE, value).apply()
    }

    private fun prefs(context: android.content.Context) =
        context.getSharedPreferences(PREFS, android.content.Context.MODE_PRIVATE)
}
