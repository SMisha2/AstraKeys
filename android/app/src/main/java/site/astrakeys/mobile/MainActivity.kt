package site.astrakeys.mobile

import android.content.Context
import android.content.Intent
import android.database.Cursor
import android.net.Uri
import android.provider.OpenableColumns
import android.provider.Settings
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.FolderOpen
import androidx.compose.material.icons.filled.LibraryMusic
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material.icons.filled.Tune
import androidx.compose.material3.Button
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Divider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import java.util.Locale
import kotlin.math.roundToInt

private val Night = Color(0xFF0B0D18)
private val Panel = Color(0xFF171B2D)
private val PanelRaised = Color(0xFF202641)
private val Violet = Color(0xFF9A8CFF)
private val Cyan = Color(0xFF75D7E8)
private val Muted = Color(0xFF9BA4BC)
private val SoftWhite = Color(0xFFF4F3FF)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: android.os.Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            val vm: AndroidAppViewModel = viewModel()
            val importLauncher = rememberLauncherForActivityResult(
                ActivityResultContracts.OpenMultipleDocuments()
            ) { uris -> if (uris.isNotEmpty()) vm.importUris(this, uris) }
            AstraKeysAndroidApp(
                vm = vm,
                onImport = { importLauncher.launch(arrayOf("audio/*", "application/octet-stream")) }
            )
        }
    }
}

class AndroidAppViewModel : ViewModel() {
    var playlist by mutableStateOf<List<PlaylistTrack>>(emptyList())
        private set
    var selectedId by mutableStateOf<String?>(null)
        private set
    var speed by mutableFloatStateOf(1f)
        private set
    var pedalMode by mutableStateOf(false)
        private set
    var pedalPressed by mutableStateOf(false)
        private set
    var isImporting by mutableStateOf(false)
        private set
    var importStatus by mutableStateOf("")
        private set
    var layout by mutableStateOf(KeyboardLayout.default())
        private set
    var selectedPitch by mutableIntStateOf(60)
        private set
    var isPlaying by mutableStateOf(false)
        private set
    private var loaded = false
    private val editedPitches = mutableSetOf<Int>()

    val selectedTrack: PlaylistTrack?
        get() = playlist.firstOrNull { it.id == selectedId } ?: playlist.firstOrNull()

    fun load(context: Context) {
        if (loaded) return
        loaded = true
        playlist = MobileStore.loadPlaylist(context)
        selectedId = MobileStore.selectedTrackId(context)
            ?.takeIf { id -> playlist.any { it.id == id } } ?: playlist.firstOrNull()?.id
        speed = MobileStore.speed(context)
        pedalMode = MobileStore.pedalMode(context)
        pedalPressed = pedalMode
        layout = MobileStore.loadLayout(context)
        persistTransport(context)
    }

    fun selectTrack(context: Context, id: String) {
        selectedId = id
        MobileStore.setSelectedTrackId(context, id)
        persistTransport(context)
    }

    fun deleteTrack(context: Context, id: String) {
        playlist = playlist.filterNot { it.id == id }
        if (selectedId == id) selectedId = playlist.firstOrNull()?.id
        MobileStore.setSelectedTrackId(context, selectedId)
        MobileStore.savePlaylist(context, playlist)
        persistTransport(context)
    }

    fun setSpeed(context: Context, value: Float) {
        speed = value.coerceIn(0.1f, 5f)
        MobileStore.setSpeed(context, speed)
        persistTransport(context)
    }

    fun setPedalMode(context: Context, value: Boolean) {
        if (value && MobileStore.loadLayout(context).pedalPosition == null) {
            pedalMode = false
            pedalPressed = false
            MobileStore.setPedalMode(context, false)
            persistTransport(context)
            Toast.makeText(context, "Сначала настрой координату педали во вкладке «Клавиши».", Toast.LENGTH_LONG).show()
            return
        }
        pedalMode = value
        pedalPressed = value
        MobileStore.setPedalMode(context, value)
        PianoAccessService.instance?.setPedalMode(value)
        persistTransport(context)
    }

    fun togglePedalPressed(value: Boolean) {
        pedalPressed = value
        PianoAccessService.instance?.setPedalMode(value)
    }

    fun reloadLayout(context: Context) {
        layout = MobileStore.loadLayout(context)
        editedPitches.clear()
    }

    fun selectPitch(value: Int) {
        selectedPitch = value.coerceIn(36, 96)
    }

    fun moveSelected(point: KeyPosition) {
        editedPitches += selectedPitch
        layout = layout.copy(
            positions = layout.positions + (selectedPitch to KeyPosition(
                point.x.coerceIn(0f, 1f),
                point.y.coerceIn(0f, 1f)
            ))
        )
    }

    fun renameLayout(value: String) {
        layout = layout.copy(name = value.take(40))
    }

    private fun persistEditedLayout(context: Context) {
        val stored = MobileStore.loadLayout(context)
        val mergedPositions = stored.positions.toMutableMap()
        editedPitches.forEach { pitch ->
            layout.positions[pitch]?.let { mergedPositions[pitch] = it }
        }
        layout = layout.copy(
            positions = mergedPositions,
            pedalPosition = layout.pedalPosition ?: stored.pedalPosition
        )
        editedPitches.clear()
        MobileStore.saveLayout(context, layout)
        persistTransport(context)
    }

    fun saveLayout(context: Context) {
        persistEditedLayout(context)
        Toast.makeText(context, "Раскладка сохранена", Toast.LENGTH_SHORT).show()
    }

    fun startPlayback(context: Context) {
        val track = selectedTrack ?: run {
            Toast.makeText(context, "Сначала добавь песню", Toast.LENGTH_SHORT).show()
            return
        }
        persistTransport(context)
        val service = PianoAccessService.instance
        if (service == null) {
            Toast.makeText(
                context,
                "Сначала включи службу AstraKeys в настройках доступности Android",
                Toast.LENGTH_LONG
            ).show()
            openAccessibilityAppInfo(context)
            return
        }
        isPlaying = service.startPlayback()
    }

    fun refreshPlaybackState() {
        val active = PianoAccessService.instance?.isPlaybackActive() ?: false
        if (isPlaying != active) isPlaying = active
    }

    fun stopPlayback() {
        PianoAccessService.instance?.stopPlayback()
        isPlaying = false
    }

    fun showControls(context: Context) {
        val service = PianoAccessService.instance
        if (service == null) {
            Toast.makeText(context, "Сначала включи службу AstraKeys в настройках доступности", Toast.LENGTH_LONG).show()
            openAccessibilityAppInfo(context)
            return
        }
        persistTransport(context)
        service.showFloatingControls()
    }

    fun startAreaMapping(context: Context) {
        val service = PianoAccessService.instance
        if (service == null) {
            Toast.makeText(context, "Сначала включи службу AstraKeys в настройках доступности", Toast.LENGTH_LONG).show()
            openAccessibilityAppInfo(context)
            return
        }
        persistEditedLayout(context)
        service.showFloatingControls()
        service.showKeyboardAreaSelector()
    }

    fun startMapping(context: Context) {
        val service = PianoAccessService.instance
        if (service == null) {
            Toast.makeText(context, "Сначала включи службу AstraKeys в настройках доступности", Toast.LENGTH_LONG).show()
            openAccessibilityAppInfo(context)
            return
        }
        persistEditedLayout(context)
        service.showFloatingControls()
        service.showMappingMarker(selectedPitch)
    }

    fun startPedalMapping(context: Context) {
        val service = PianoAccessService.instance
        if (service == null) {
            Toast.makeText(context, "Сначала включи службу AstraKeys в настройках доступности", Toast.LENGTH_LONG).show()
            openAccessibilityAppInfo(context)
            return
        }
        persistEditedLayout(context)
        service.showFloatingControls()
        service.showMappingMarker(selectedPitch, targetPedal = true)
    }

    fun importUris(context: Context, uris: List<Uri>) {
        viewModelScope.launch {
            isImporting = true
            importStatus = "Добавляю файлы…"
            val imported = mutableListOf<PlaylistTrack>()
            val errors = mutableListOf<String>()
            uris.forEachIndexed { index, uri ->
                importStatus = "Обработка ${index + 1} из ${uris.size}…"
                try {
                    runCatching {
                        context.contentResolver.takePersistableUriPermission(
                            uri,
                            Intent.FLAG_GRANT_READ_URI_PERMISSION
                        )
                    }
                    val name = queryDisplayName(context, uri)
                    val extension = name.substringAfterLast('.', "").lowercase(Locale.ROOT)
                    val track = withContext(Dispatchers.IO) {
                        val isMidi = extension in setOf("mid", "midi", "kar") ||
                            context.contentResolver.getType(uri)?.contains("midi", true) == true
                        val events = if (isMidi) {
                            MidiParser.parse(
                                context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                                    ?: error("Не удалось прочитать файл.")
                            )
                        } else {
                            AudioTranscriber.transcribe(context, uri)
                        }
                        require(events.isNotEmpty()) { "В файле не удалось найти ноты." }
                        val duration = events.maxOf { it.startMs + it.durationMs }
                        PlaylistTrack(
                            title = name.substringBeforeLast('.', name).ifBlank { "Без названия" },
                            sourceName = name,
                            sourceType = if (isMidi) "MIDI" else "АУДИО → НОТЫ",
                            events = events,
                            durationMs = duration,
                            transcriptionNote = if (isMidi) "MIDI распознан без потери исходных нот." else
                                "Офлайн-распознавание по спектру. Проверь ноты: результат может требовать правки."
                        )
                    }
                    imported += track
                } catch (error: Exception) {
                    errors += "${queryDisplayName(context, uri)}: ${error.message ?: "ошибка импорта"}"
                }
            }
            playlist = (playlist + imported).distinctBy { it.sourceName to it.durationMs }
            if (selectedId == null) selectedId = playlist.firstOrNull()?.id
            MobileStore.savePlaylist(context, playlist)
            MobileStore.setSelectedTrackId(context, selectedId)
            persistTransport(context)
            isImporting = false
            importStatus = when {
                imported.isNotEmpty() && errors.isEmpty() -> "Добавлено: ${imported.size}"
                imported.isNotEmpty() -> "Добавлено: ${imported.size}, ошибок: ${errors.size}"
                else -> errors.firstOrNull() ?: "Не удалось импортировать файлы."
            }
            Toast.makeText(context, importStatus, Toast.LENGTH_LONG).show()
        }
    }

    private fun persistTransport(context: Context) {
        val track = selectedTrack ?: return
        MobileStore.saveTransport(context, track, speed, pedalMode, layout)
    }

    private fun queryDisplayName(context: Context, uri: Uri): String {
        var name = uri.lastPathSegment?.substringAfterLast('/') ?: "Импортированный файл"
        val cursor: Cursor? = context.contentResolver.query(
            uri,
            arrayOf(OpenableColumns.DISPLAY_NAME),
            null,
            null,
            null
        )
        cursor?.use {
            if (it.moveToFirst()) name = it.getString(0) ?: name
        }
        return name
    }
}

private fun openAccessibilityAppInfo(context: Context) {
    Toast.makeText(
        context,
        "Шаг 1: разреши ограниченные настройки (Android 13+, если пункт есть). Затем включи AstraKeys в специальных возможностях.",
        Toast.LENGTH_LONG
    ).show()
    val intent = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
        data = Uri.parse("package:${context.packageName}")
    }
    runCatching { context.startActivity(intent) }
        .onFailure {
            Toast.makeText(context, "Не удалось открыть настройки AstraKeys.", Toast.LENGTH_LONG).show()
        }
}

private enum class AppTab(val title: String) {
    PLAYER("Плеер"),
    LAYOUT("Клавиши"),
    SETTINGS("Настройки")
}

@Composable
private fun AstraKeysAndroidApp(vm: AndroidAppViewModel, onImport: () -> Unit) {
    val context = LocalContext.current
    LaunchedEffect(Unit) { vm.load(context) }
    LaunchedEffect(vm) {
        while (true) {
            vm.refreshPlaybackState()
            delay(100L)
        }
    }
    var tab by remember { mutableStateOf(AppTab.PLAYER) }

    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Violet,
            secondary = Cyan,
            background = Night,
            surface = Panel,
            onBackground = SoftWhite,
            onSurface = SoftWhite
        )
    ) {
        Surface(modifier = Modifier.fillMaxSize(), color = Night) {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .background(
                        Brush.verticalGradient(
                            listOf(Color(0xFF15192B), Night, Color(0xFF0A1020))
                        )
                    )
            ) {
                Header()
                Box(modifier = Modifier.weight(1f)) {
                    when (tab) {
                        AppTab.PLAYER -> PlayerScreen(vm, onImport)
                        AppTab.LAYOUT -> LayoutScreen(vm)
                        AppTab.SETTINGS -> SettingsScreen(vm)
                    }
                }
                NavigationBar(
                    containerColor = Color(0xFF111526),
                    windowInsets = WindowInsets.navigationBars
                ) {
                    NavigationBarItem(
                        selected = tab == AppTab.PLAYER,
                        onClick = { tab = AppTab.PLAYER },
                        icon = { Icon(Icons.Filled.LibraryMusic, null) },
                        label = { Text("Плеер") }
                    )
                    NavigationBarItem(
                        selected = tab == AppTab.LAYOUT,
                        onClick = { tab = AppTab.LAYOUT },
                        icon = { Icon(Icons.Filled.Tune, null) },
                        label = { Text("Клавиши") }
                    )
                    NavigationBarItem(
                        selected = tab == AppTab.SETTINGS,
                        onClick = { tab = AppTab.SETTINGS },
                        icon = { Icon(Icons.Filled.Settings, null) },
                        label = { Text("Настройки") }
                    )
                }
            }
        }
    }
}

@Composable
private fun Header() {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(start = 22.dp, end = 22.dp, top = 20.dp, bottom = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(
            modifier = Modifier
                .size(42.dp)
                .clip(RoundedCornerShape(14.dp))
                .background(Brush.linearGradient(listOf(Violet, Color(0xFF5C7BEF)))),
            contentAlignment = Alignment.Center
        ) {
            Icon(Icons.Filled.MusicNote, null, tint = Color.White, modifier = Modifier.size(25.dp))
        }
        Spacer(Modifier.width(12.dp))
        Column {
            Text("AstraKeys", color = SoftWhite, fontSize = 22.sp, fontWeight = FontWeight.Bold)
            Text("MOBILE STUDIO", color = Muted, fontSize = 9.sp, letterSpacing = 2.2.sp)
        }
        Spacer(Modifier.weight(1f))
        Box(
            modifier = Modifier
                .clip(CircleShape)
                .background(Color(0xFF243148))
                .padding(horizontal = 11.dp, vertical = 7.dp)
        ) {
            Text("BETA", color = Cyan, fontSize = 10.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.2.sp)
        }
    }
}

@Composable
private fun PlayerScreen(vm: AndroidAppViewModel, onImport: () -> Unit) {
    val context = LocalContext.current
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        Card(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(26.dp),
            colors = CardDefaults.cardColors(containerColor = Panel)
        ) {
            Column(modifier = Modifier.padding(18.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("СЕЙЧАС ИГРАЕТ", color = Cyan, fontSize = 10.sp, letterSpacing = 1.6.sp, fontWeight = FontWeight.Bold)
                        Spacer(Modifier.height(6.dp))
                        Text(
                            vm.selectedTrack?.title ?: "Твой плейлист пуст",
                            color = SoftWhite,
                            fontSize = 21.sp,
                            fontWeight = FontWeight.SemiBold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                        Text(
                            vm.selectedTrack?.let { "${it.events.size} нот · ${formatDuration(it.durationMs)}" }
                                ?: "Добавь MIDI, MP3 или WAV",
                            color = Muted,
                            fontSize = 12.sp
                        )
                    }
                    Box(
                        modifier = Modifier
                            .size(54.dp)
                            .clip(RoundedCornerShape(18.dp))
                            .background(Brush.linearGradient(listOf(Color(0xFF6D69D8), Color(0xFF378BAA)))),
                        contentAlignment = Alignment.Center
                    ) {
                        Icon(Icons.Filled.MusicNote, null, tint = Color.White, modifier = Modifier.size(28.dp))
                    }
                }
                Spacer(Modifier.height(18.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Button(
                        onClick = { if (vm.isPlaying) vm.stopPlayback() else vm.startPlayback(context) },
                        modifier = Modifier.weight(1f).height(50.dp),
                        shape = RoundedCornerShape(16.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = Violet, contentColor = Color.White)
                    ) {
                        Icon(if (vm.isPlaying) Icons.Filled.Stop else Icons.Filled.PlayArrow, null)
                        Spacer(Modifier.width(7.dp))
                        Text(if (vm.isPlaying) "Остановить" else "Играть", fontWeight = FontWeight.Bold)
                    }
                    OutlinedButton(
                        onClick = { vm.showControls(context) },
                        modifier = Modifier.height(50.dp),
                        shape = RoundedCornerShape(16.dp)
                    ) {
                        Text("Панель")
                    }
                }
            }
        }

        Card(
            colors = CardDefaults.cardColors(containerColor = Panel),
            shape = RoundedCornerShape(22.dp),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(Modifier.padding(17.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("РЕЖИМ ИГРЫ", color = Muted, fontSize = 10.sp, letterSpacing = 1.4.sp)
                        Text(if (vm.pedalMode) "С педалью" else "Без педали", color = SoftWhite, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                    }
                    Switch(
                        checked = vm.pedalMode,
                        onCheckedChange = { vm.setPedalMode(context, it) }
                    )
                }
                if (!vm.pedalMode) {
                    Divider(color = Color(0xFF2C344B))
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("Скорость", color = SoftWhite, fontWeight = FontWeight.Medium)
                        Spacer(Modifier.weight(1f))
                        Text(String.format(Locale.US, "%.2fx", vm.speed), color = Cyan, fontSize = 20.sp, fontWeight = FontWeight.Bold)
                    }
                    Slider(
                        value = vm.speed,
                        onValueChange = { vm.setSpeed(context, it) },
                        valueRange = 0.1f..5f,
                        colors = androidx.compose.material3.SliderDefaults.colors(
                            thumbColor = Cyan,
                            activeTrackColor = Violet,
                            inactiveTrackColor = PanelRaised
                        )
                    )
                    Row(horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                        Text("0.1×", color = Muted, fontSize = 11.sp)
                        Text("1×", color = Muted, fontSize = 11.sp)
                        Text("5×", color = Muted, fontSize = 11.sp)
                    }
                } else {
                    Text(
                        "Сначала откалибруй клавишу педали во вкладке «Клавиши». Затем кнопка PEDAL на плавающей панели будет удерживать её в игре.",
                        color = Muted,
                        fontSize = 12.sp
                    )
                    Button(
                        onClick = { vm.togglePedalPressed(!vm.pedalPressed) },
                        modifier = Modifier.fillMaxWidth().height(46.dp),
                        shape = RoundedCornerShape(14.dp),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = if (vm.pedalPressed) Color(0xFF327C88) else PanelRaised
                        )
                    ) {
                        Text(if (vm.pedalPressed) "Педаль нажата" else "Педаль", color = Color.White, fontWeight = FontWeight.Bold)
                    }
                }
            }
        }

        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Мой плейлист", color = SoftWhite, fontSize = 19.sp, fontWeight = FontWeight.Bold)
                Text("${vm.playlist.size} композиций", color = Muted, fontSize = 11.sp)
            }
            OutlinedButton(onClick = onImport, shape = RoundedCornerShape(14.dp)) {
                Icon(Icons.Filled.FolderOpen, null, modifier = Modifier.size(17.dp))
                Spacer(Modifier.width(6.dp))
                Text("Импорт")
            }
        }

        if (vm.isImporting) {
            Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(16.dp)) {
                Text(vm.importStatus, color = Cyan, modifier = Modifier.padding(14.dp), fontSize = 13.sp)
            }
        } else if (vm.importStatus.isNotBlank()) {
            Text(vm.importStatus, color = Muted, fontSize = 11.sp)
        }

        if (vm.playlist.isEmpty()) {
            Card(
                colors = CardDefaults.cardColors(containerColor = Color(0xFF141A2A)),
                shape = RoundedCornerShape(20.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(
                    Modifier.fillMaxWidth().padding(24.dp),
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Icon(Icons.Filled.LibraryMusic, null, tint = Violet, modifier = Modifier.size(34.dp))
                    Spacer(Modifier.height(10.dp))
                    Text("Здесь появятся твои песни", color = SoftWhite, fontWeight = FontWeight.SemiBold)
                    Text("Добавь .mid, .midi, .mp3 или .wav — импорт начнётся автоматически.", color = Muted, fontSize = 12.sp)
                }
            }
        } else {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                vm.playlist.forEach { track ->
                    PlaylistRow(
                        track = track,
                        selected = track.id == vm.selectedTrack?.id,
                        onClick = { vm.selectTrack(context, track.id) },
                        onDelete = { vm.deleteTrack(context, track.id) }
                    )
                }
            }
        }
        Spacer(Modifier.height(12.dp))
    }
}

@Composable
private fun PlaylistRow(
    track: PlaylistTrack,
    selected: Boolean,
    onClick: () -> Unit,
    onDelete: () -> Unit
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(16.dp))
            .background(if (selected) Color(0xFF292746) else Panel)
            .border(1.dp, if (selected) Violet.copy(alpha = 0.65f) else Color.Transparent, RoundedCornerShape(16.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 13.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(
            Modifier.size(38.dp).clip(RoundedCornerShape(12.dp)).background(PanelRaised),
            contentAlignment = Alignment.Center
        ) {
            Icon(Icons.Filled.MusicNote, null, tint = if (selected) Cyan else Muted)
        }
        Spacer(Modifier.width(11.dp))
        Column(Modifier.weight(1f)) {
            Text(track.title, color = SoftWhite, fontWeight = FontWeight.Medium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text("${track.sourceType} · ${track.events.size} нот · ${formatDuration(track.durationMs)}", color = Muted, fontSize = 10.sp)
        }
        Text("×", color = Muted, fontSize = 22.sp, modifier = Modifier.clickable(onClick = onDelete).padding(horizontal = 8.dp))
    }
}

@Composable
private fun LayoutScreen(vm: AndroidAppViewModel) {
    val context = LocalContext.current
    LaunchedEffect(Unit) { vm.reloadLayout(context) }
    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        Text("Экранная раскладка", color = SoftWhite, fontSize = 23.sp, fontWeight = FontWeight.Bold)
        Text(
            "Один раз выдели прямоугольником всю клавиатуру от C2 до C7. AstraKeys автоматически рассчитает координаты белых и чёрных клавиш — по одной клавише настраивать не нужно.",
            color = Muted,
            fontSize = 13.sp
        )
        Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(22.dp)) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedTextField(
                    value = vm.layout.name,
                    onValueChange = vm::renameLayout,
                    label = { Text("Название раскладки") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                Text("Выбрана клавиша: ${pitchName(vm.selectedPitch)}", color = Cyan, fontWeight = FontWeight.Bold)
                Slider(
                    value = vm.selectedPitch.toFloat(),
                    onValueChange = { vm.selectPitch(it.roundToInt()) },
                    valueRange = 36f..96f,
                    steps = 59,
                    colors = androidx.compose.material3.SliderDefaults.colors(thumbColor = Cyan, activeTrackColor = Violet)
                )
                val point = vm.layout.positions[vm.selectedPitch] ?: KeyPosition(0.5f, 0.8f)
                Text("Калибровка внутри редактора", color = SoftWhite, fontWeight = FontWeight.SemiBold)
                PositionBoard(point = point, onMove = vm::moveSelected)
                Text("Для точной настройки поверх игры нажми «Калибровать на экране». Метка будет перемещаться поверх другого приложения.", color = Muted, fontSize = 11.sp)
                Button(
                    onClick = { vm.startAreaMapping(context) },
                    modifier = Modifier.fillMaxWidth().height(48.dp),
                    shape = RoundedCornerShape(15.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = Violet)
                ) {
                    Text("Выделить область пианино", color = Color.White, fontWeight = FontWeight.Bold)
                }
                OutlinedButton(
                    onClick = { vm.startMapping(context) },
                    modifier = Modifier.fillMaxWidth().height(44.dp),
                    shape = RoundedCornerShape(14.dp)
                ) {
                    Text("Точная настройка вручную")
                }
                OutlinedButton(
                    onClick = { vm.startPedalMapping(context) },
                    modifier = Modifier.fillMaxWidth().height(46.dp),
                    shape = RoundedCornerShape(15.dp)
                ) {
                    Text(if (vm.layout.pedalPosition == null) "Настроить координату педали" else "Изменить координату педали")
                }
                OutlinedButton(
                    onClick = { vm.saveLayout(context) },
                    modifier = Modifier.fillMaxWidth().height(46.dp),
                    shape = RoundedCornerShape(15.dp)
                ) {
                    Text("Сохранить раскладку")
                }
                Text("Авторасчёт рассчитан на видимый диапазон C2–C7 (5 октав). Выделяй всю ширину клавиш; педаль настраивается отдельно.", color = Muted, fontSize = 11.sp)
            }
        }
    }
}

@Composable
private fun PositionBoard(point: KeyPosition, onMove: (KeyPosition) -> Unit) {
    BoxWithConstraints(
        modifier = Modifier.fillMaxWidth().height(190.dp)
            .clip(RoundedCornerShape(16.dp))
            .background(Color(0xFF101629))
            .border(1.dp, Color(0xFF37405D), RoundedCornerShape(16.dp))
    ) {
        val widthPx = constraints.maxWidth.toFloat().coerceAtLeast(1f)
        val heightPx = constraints.maxHeight.toFloat().coerceAtLeast(1f)
        Canvas(
            modifier = Modifier.fillMaxSize().pointerInput(point) {
                detectDragGestures { change, drag ->
                    change.consume()
                    onMove(
                        KeyPosition(
                            (point.x + drag.x / size.width).coerceIn(0f, 1f),
                            (point.y + drag.y / size.height).coerceIn(0f, 1f)
                        )
                    )
                }
            }
        ) {
            val verticalLines = 12
            for (i in 0..verticalLines) {
                val x = size.width * i / verticalLines
                drawLine(Color(0xFF29314A), Offset(x, 0f), Offset(x, size.height), 1.dp.toPx())
            }
            drawLine(Color(0xFF29314A), Offset(0f, size.height * 0.5f), Offset(size.width, size.height * 0.5f), 1.dp.toPx())
            val center = Offset(point.x * widthPx, point.y * heightPx)
            drawCircle(Violet.copy(alpha = 0.22f), radius = 23.dp.toPx(), center = center)
            drawCircle(Cyan, radius = 8.dp.toPx(), center = center)
            drawCircle(Color.White, radius = 3.dp.toPx(), center = center)
        }
        Text("Перетащи точку", color = Muted, fontSize = 10.sp, modifier = Modifier.align(Alignment.TopStart).padding(10.dp))
    }
}

@Composable
private fun SettingsScreen(vm: AndroidAppViewModel) {
    val context = LocalContext.current
    var showAccessibilityDisclosure by remember { mutableStateOf(false) }
    var serviceConnected by remember { mutableStateOf(PianoAccessService.instance != null) }

    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        Text("Настройки", color = SoftWhite, fontSize = 23.sp, fontWeight = FontWeight.Bold)
        Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(22.dp)) {
            Column(Modifier.padding(17.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text("Управление поверх игры", color = SoftWhite, fontWeight = FontWeight.Bold)
                Text(
                    "Для управления экранным пианино нужна служба специальных возможностей. Она отправляет касания только по настроенным тобой координатам и не читает содержимое экрана.",
                    color = Muted,
                    fontSize = 12.sp
                )
                Text(
                    if (serviceConnected) "Служба AstraKeys подключена" else "Служба AstraKeys пока не подключена",
                    color = if (serviceConnected) Cyan else Muted,
                    fontSize = 12.sp,
                    fontWeight = FontWeight.SemiBold
                )
                Button(
                    onClick = { showAccessibilityDisclosure = true },
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = Violet)
                ) {
                    Text("Настроить управление", color = Color.White)
                }
                OutlinedButton(
                    onClick = {
                        context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
                    },
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp)
                ) {
                    Text("Шаг 2 · Настройки доступности")
                }
                OutlinedButton(
                    onClick = { serviceConnected = PianoAccessService.instance != null },
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp)
                ) {
                    Text("Проверить подключение")
                }
                Text(
                    "Порядок включения:\n1. Открой сведения о приложении кнопкой выше.\n2. На Android 13+ открой меню ⋮ и выбери «Разрешить ограниченные настройки», если Android это попросит.\n3. Вернись сюда, открой настройки специальных возможностей и включи AstraKeys.\n4. Вернись в приложение и проверь подключение. Названия пунктов могут отличаться у разных производителей.",
                    color = SoftWhite,
                    fontSize = 12.sp
                )
                OutlinedButton(
                    onClick = { vm.showControls(context) },
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp)
                ) {
                    Text("Показать плавающую панель")
                }
            }
        }
        Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(22.dp)) {
            Column(Modifier.padding(17.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Импорт и распознавание", color = SoftWhite, fontWeight = FontWeight.Bold)
                Text("MIDI/KAR разбираются локально с сохранением темпа, длительностей и CC64. MP3/WAV автоматически декодируются на устройстве и анализируются офлайн. Для аудио это предварительный спектральный результат, не студийная транскрипция.", color = Muted, fontSize = 12.sp)
                Text("Файлы не отправляются на сервер.", color = Cyan, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
            }
        }
        Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(22.dp)) {
            Column(Modifier.padding(17.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("AstraKeys Mobile", color = SoftWhite, fontWeight = FontWeight.Bold)
                Text("Android prototype · 0.1.0", color = Muted, fontSize = 12.sp)
                Text("Бесплатно. Без аккаунта, подписки и платного API.", color = Cyan, fontSize = 12.sp)
            }
        }
    }

    if (showAccessibilityDisclosure) {
        AlertDialog(
            onDismissRequest = { showAccessibilityDisclosure = false },
            title = { Text("Перед включением управления") },
            text = {
                Column(
                    modifier = Modifier
                        .heightIn(max = 280.dp)
                        .verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    Text(
                        "AstraKeys нужна эта служба, чтобы нажимать клавиши экранного пианино в других приложениях."
                    )
                    Text(
                        "Служба отправляет касания только по координатам, которые ты сам настроил. Доступ к содержимому экрана отключён: приложение не читает текст, уведомления или пароли и не отправляет их на сервер."
                    )
                    Text(
                        "Это специальное разрешение даёт приложению возможность управлять касаниями в других приложениях. Включай его только для AstraKeys и только если доверяешь установленному APK."
                    )
                }
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        showAccessibilityDisclosure = false
                        openAccessibilityAppInfo(context)
                    }
                ) {
                    Text("Понятно, продолжить")
                }
            },
            dismissButton = {
                TextButton(onClick = { showAccessibilityDisclosure = false }) {
                    Text("Отмена")
                }
            }
        )
    }
}

private fun formatDuration(ms: Long): String {
    val seconds = (ms.coerceAtLeast(0) / 1000).toInt()
    return String.format(Locale.US, "%d:%02d", seconds / 60, seconds % 60)
}

private fun pitchName(pitch: Int): String {
    val names = listOf("C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B")
    return names[pitch.mod(12)] + (pitch / 12 - 1)
}
