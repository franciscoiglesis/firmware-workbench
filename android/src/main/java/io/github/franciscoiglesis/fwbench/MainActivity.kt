package io.github.franciscoiglesis.fwbench

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.core.view.doOnPreDraw
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.launch

private val light = lightColorScheme(
    primary = Color(0xff00694F), onPrimary = Color.White,
    secondaryContainer = Color(0xffC5F4E1), onSecondaryContainer = Color(0xff003C2C),
    background = Color(0xffF7F9F8), surface = Color(0xffF7F9F8),
    surfaceContainer = Color.White, onSurface = Color(0xff102A30),
    onSurfaceVariant = Color(0xff46595C), outlineVariant = Color(0xffCFDAD7)
)
private val dark = darkColorScheme(
    primary = Color(0xff66E2B6), onPrimary = Color(0xff003C30),
    secondaryContainer = Color(0xff16483D), onSecondaryContainer = Color(0xff9FFAD9),
    background = Color(0xff0D171C), surface = Color(0xff0D171C),
    surfaceContainer = Color(0xff17262C), onSurface = Color(0xffEBF3F2),
    onSurfaceVariant = Color(0xffB0C4C4), outlineVariant = Color(0xff32494B)
)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            MaterialTheme(colorScheme = if (isSystemInDarkTheme()) dark else light) {
                Workspace(application as Workbench)
            }
        }
    }

    override fun onResume() {
        super.onResume()
        (application as Workbench).refresh()
    }
}


@Composable
private fun Workspace(app: Workbench) {
    var path by rememberSaveable { mutableStateOf<List<Page>>(listOf(Page.Home)) }
    val page = path.last()
    val holder = rememberSaveableStateHolder()
    val go: (Page) -> Unit = { path = navigate(path, it) }
    val back: () -> Unit = { go(path.getOrElse(path.lastIndex - 1) { Page.Home }) }
    BackHandler(path.size > 1, back)
    Scaffold(
        modifier = Modifier.imePadding(),
        topBar = {
            Row(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.background)
                .statusBarsPadding().padding(12.dp, 6.dp),
                verticalAlignment = Alignment.CenterVertically) {
                if (page == Page.Home) {
                    Image(painterResource(R.drawable.chip), null,
                        Modifier.padding(6.dp).size(32.dp).clip(RoundedCornerShape(7.dp)))
                } else {
                    IconButton(onClick = back) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back")
                    }
                }
                Column(Modifier.weight(1f).padding(start = 4.dp)) {
                    if (page in listOf(Page.Firmware, Page.Programmer, Page.Upload, Page.Settings)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            path.dropLast(1).forEachIndexed { index, parent ->
                                if (index > 0) Text(" / ", color = MaterialTheme.colorScheme.outline)
                                TextButton({ go(parent) }, contentPadding = PaddingValues(0.dp)) {
                                    Text(parent.name, style = MaterialTheme.typography.labelMedium)
                                }
                            }
                        }
                    }
                    Text(if (page == Page.Home) "Firmware Workbench" else page.name,
                        style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                }
                if (page != Page.Settings) IconButton(onClick = { go(Page.Settings) }) {
                    Icon(Icons.Default.Settings, "Settings")
                }
            }
        },
        bottomBar = {
            Column {
                app.active?.let { ActiveOperation(it) }
                NavigationBar(containerColor = MaterialTheme.colorScheme.surfaceContainer) {
                    for ((destination, icon) in listOf(Page.Home to Icons.Default.Home,
                        Page.Serial to Icons.Default.PlayArrow, Page.History to Icons.AutoMirrored.Filled.List)) {
                        NavigationBarItem(selected = page == destination,
                            onClick = { go(destination) }, icon = { Icon(icon, null) },
                            label = { Text(destination.name) })
                    }
                }
            }
        }
    ) { padding ->
        holder.SaveableStateProvider(page.name) {
            Column(Modifier.padding(padding).fillMaxSize().verticalScroll(rememberPageScroll())
                .padding(horizontal = 20.dp, vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp)) {
                if (app.message.isNotBlank()) {
                    val colors = MaterialTheme.colorScheme
                    Row(Modifier.fillMaxWidth().background(
                        if (app.failed) colors.errorContainer else colors.secondaryContainer,
                        RoundedCornerShape(12.dp)), verticalAlignment = Alignment.CenterVertically) {
                        Text(app.message, Modifier.padding(12.dp).weight(1f),
                            style = MaterialTheme.typography.bodyMedium,
                            color = if (app.failed) colors.onErrorContainer else colors.onSecondaryContainer)
                        IconButton(onClick = { app.report("") }) { Icon(Icons.Default.Close, "Dismiss") }
                    }
                }
                when (page) {
                    Page.Home -> Home(app, go)
                    Page.Firmware -> FirmwareScreen(app)
                    Page.Programmer -> ProgrammerScreen(app)
                    Page.Upload -> UploadScreen(app)
                    Page.Serial -> SerialScreen(app)
                    Page.History -> HistoryScreen(app)
                    Page.Settings -> SettingsScreen(app)
                }
                Spacer(Modifier.height(8.dp))
            }
        }
    }
}

@Composable
private fun rememberPageScroll(): ScrollState {
    val scroll = rememberScrollState()
    val view = LocalView.current
    val scope = rememberCoroutineScope()
    // The first measure can clamp the saved position before system bar insets arrive.
    DisposableEffect(view, scroll) {
        val restored = scroll.value
        val callback = view.doOnPreDraw {
            if (scroll.value < restored) scope.launch { scroll.scrollTo(restored) }
        }
        onDispose { callback.removeListener() }
    }
    return scroll
}

@Composable
private fun ActiveOperation(job: Operation) {
    val status by job.status.collectAsStateWithLifecycle()
    var confirm by remember(job) { mutableStateOf(false) }
    var stopping by remember(job) { mutableStateOf(job.stopping.get()) }
    fun stop() {
        job.stopping.set(true)
        stopping = true
        confirm = false
    }
    Surface(color = Color(0xff102A30), contentColor = Color.White) {
        Row(Modifier.fillMaxWidth().padding(14.dp, 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(job.label, style = MaterialTheme.typography.labelLarge)
                Text(if (stopping) "Stopping…" else status, style = MaterialTheme.typography.bodySmall)
            }
            Button(enabled = !stopping, onClick = {
                if (job.action == Action.Upload) confirm = true else stop()
            }, colors = ButtonDefaults.buttonColors(containerColor = Color(0xffFFCDC7),
                contentColor = Color(0xff521C16))) { Text("Stop") }
        }
    }
    if (confirm) Confirm("Stop programming?", "The current page will finish first. Firmware may be incomplete.",
        "Stop", { confirm = false }, ::stop)
}

@Composable
fun Confirm(title: String, detail: String, button: String, cancel: () -> Unit, accept: () -> Unit) {
    AlertDialog(onDismissRequest = cancel, title = { Text(title) },
        text = { Text(detail, Modifier.verticalScroll(rememberScrollState())) },
        dismissButton = { TextButton(onClick = cancel) { Text("Cancel") } },
        confirmButton = { Button(onClick = accept) { Text(button) } })
}

@Composable
fun Section(label: String) {
    Text(label.uppercase(), color = MaterialTheme.colorScheme.primary,
        style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
}

@Composable
fun Note(text: String) {
    Text(text, style = MaterialTheme.typography.bodyMedium,
        color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
fun Panel(content: @Composable ColumnScope.() -> Unit) {
    Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp),
        color = MaterialTheme.colorScheme.surfaceContainer,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)) {
        Column(Modifier.fillMaxWidth(), content = content)
    }
}

@Composable
fun Field(label: String, value: String, enabled: Boolean = true, onClick: (() -> Unit)? = null) {
    val click = if (onClick != null) Modifier.clickable(enabled = enabled, onClick = onClick) else Modifier
    Row(Modifier.fillMaxWidth().then(click).heightIn(min = 56.dp).padding(14.dp, 12.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(label, style = MaterialTheme.typography.labelLarge)
            Text(value, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (onClick != null && enabled) Text("›", style = MaterialTheme.typography.headlineSmall,
            color = MaterialTheme.colorScheme.primary)
    }
}

@Composable
fun Primary(title: String, enabled: Boolean = true, onClick: () -> Unit) {
    Button(onClick, Modifier.fillMaxWidth().heightIn(min = 52.dp), enabled = enabled,
        shape = RoundedCornerShape(12.dp)) { Text(title) }
}

@Composable
private fun Home(app: Workbench, go: (Page) -> Unit) {
    val file = app.firmware
    Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp),
        color = Color(0xff102A30), contentColor = Color.White) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("WORKSPACE   /   USB", color = Color(0xff79E7C0),
                style = MaterialTheme.typography.labelMedium, fontFamily = FontFamily.Monospace)
            Text(file?.name ?: "Select firmware", style = MaterialTheme.typography.headlineSmall,
                fontWeight = FontWeight.SemiBold)
            Text(if (file == null) "Open a HEX file or a Workbench package."
                else "${file.size} bytes · ${file.sha.take(12)}", style = MaterialTheme.typography.bodyMedium)
            Button({ go(Page.Firmware) }, colors = ButtonDefaults.buttonColors(
                containerColor = Color(0xff74E4BB), contentColor = Color(0xff06382C))) {
                Text(if (file == null) "Choose file" else "Firmware details")
            }
        }
    }
    Section("Connections")
    Panel {
        Field("Programmer", app.programmer?.label ?: "Select USB port") { go(Page.Programmer) }
        HorizontalDivider()
        Field("Target", "${app.mcu.ifBlank { "Select MCU" }} · ${app.protocol}") { go(Page.Programmer) }
        HorizontalDivider()
        Field("Serial monitor", app.uart?.label ?: "${app.baud} baud · 8N1") { go(Page.Serial) }
    }
    Primary("Review upload", file != null && app.compatible && app.programmer != null && !app.busy) {
        go(Page.Upload)
    }
    Note(when {
        app.ports.isEmpty() -> "No supported USB port detected. Connect an adapter using USB OTG."
        else -> "${app.ports.size} USB ports available"
    })
}
