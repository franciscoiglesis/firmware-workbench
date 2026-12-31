package io.github.franciscoiglesis.fwbench

import androidx.compose.ui.res.stringResource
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
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.platform.LocalDensity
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
    private val edition by lazy { distribution(this) }

    override fun onDestroy() {
        edition.close()
        super.onDestroy()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            MaterialTheme(colorScheme = if (isSystemInDarkTheme()) dark else light) {
                Workspace(application as Workbench, edition)
            }
        }
    }

    override fun onResume() {
        super.onResume()
        (application as Workbench).refresh()
        edition.restore()
    }
}


@Composable
private fun Workspace(app: Workbench, edition: Distribution) {
    var path by rememberSaveable { mutableStateOf<List<Page>>(listOf(Page.Home)) }
    val page = path.last()
    val holder = rememberSaveableStateHolder()
    val go: (Page) -> Unit = { path = navigate(path, it) }
    val back: () -> Unit = { go(path.getOrElse(path.lastIndex - 1) { Page.Home }) }
    BackHandler(path.size > 1, back)
    val size = LocalWindowInfo.current.containerSize
    val density = LocalDensity.current
    val ime = WindowInsets.ime.getBottom(density) > 0
    val banner = with(density) {
        bannerFits(page, app.busy, ime, size.width.toDp().value.toInt(), size.height.toDp().value.toInt())
    }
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
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, stringResource(R.string.back))
                    }
                }
                Column(Modifier.weight(1f).padding(start = 4.dp)) {
                    if (page in listOf(Page.Firmware, Page.Programmer, Page.Upload, Page.Settings)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            path.dropLast(1).forEachIndexed { index, parent ->
                                if (index > 0) Text(" / ", color = MaterialTheme.colorScheme.outline)
                                TextButton({ go(parent) }, contentPadding = PaddingValues(0.dp)) {
                                    Text(parent.title(), style = MaterialTheme.typography.labelMedium)
                                }
                            }
                        }
                    }
                    Text(if (page == Page.Home) "Firmware Workbench" else page.title(),
                        style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                }
                if (page != Page.Settings) IconButton(onClick = { go(Page.Settings) }) {
                    Icon(Icons.Default.Settings, stringResource(R.string.settings))
                }
            }
        },
        bottomBar = {
            Column {
                if (banner && edition.adsAllowed) {
                    Box(Modifier.fillMaxWidth().padding(vertical = 24.dp), contentAlignment = Alignment.Center) {
                        edition.Banner()
                    }
                }
                app.active?.let { ActiveOperation(it) }
                NavigationBar(containerColor = MaterialTheme.colorScheme.surfaceContainer) {
                    for ((destination, icon) in listOf(Page.Home to Icons.Default.Home,
                        Page.Serial to Icons.Default.PlayArrow, Page.History to Icons.AutoMirrored.Filled.List)) {
                        NavigationBarItem(selected = page == destination,
                            onClick = { go(destination) }, icon = { Icon(icon, null) },
                            label = { Text(destination.title()) })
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
                        Text(localMessage(app.message), Modifier.padding(12.dp).weight(1f),
                            style = MaterialTheme.typography.bodyMedium,
                            color = if (app.failed) colors.onErrorContainer else colors.onSecondaryContainer)
                        IconButton(onClick = { app.report("") }) { Icon(Icons.Default.Close, stringResource(R.string.dismiss)) }
                    }
                }
                when (page) {
                    Page.Home -> Home(app, go)
                    Page.Firmware -> FirmwareScreen(app)
                    Page.Programmer -> ProgrammerScreen(app)
                    Page.Upload -> UploadScreen(app)
                    Page.Serial -> SerialScreen(app)
                    Page.History -> HistoryScreen(app)
                    Page.Settings -> { SettingsScreen(app); edition.Settings() }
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
                Text(localMessage(job.label), style = MaterialTheme.typography.labelLarge)
                Text(if (stopping) stringResource(R.string.stopping) else localMessage(status), style = MaterialTheme.typography.bodySmall)
            }
            Button(enabled = !stopping, onClick = {
                if (job.action == Action.Upload) confirm = true else stop()
            }, colors = ButtonDefaults.buttonColors(containerColor = Color(0xffFFCDC7),
                contentColor = Color(0xff521C16))) { Text(stringResource(R.string.stop)) }
        }
    }
    if (confirm) Confirm(stringResource(R.string.stop_programming), stringResource(R.string.the_current_page_will_finish),
        stringResource(R.string.stop), { confirm = false }, ::stop)
}

@Composable
fun Confirm(title: String, detail: String, button: String, cancel: () -> Unit, accept: () -> Unit) {
    AlertDialog(onDismissRequest = cancel, title = { Text(title) },
        text = { Text(detail, Modifier.verticalScroll(rememberScrollState())) },
        dismissButton = { TextButton(onClick = cancel) { Text(stringResource(R.string.cancel)) } },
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
            Text(stringResource(R.string.workspace_usb), color = Color(0xff79E7C0),
                style = MaterialTheme.typography.labelMedium, fontFamily = FontFamily.Monospace)
            Text(file?.name ?: stringResource(R.string.select_firmware), style = MaterialTheme.typography.headlineSmall,
                fontWeight = FontWeight.SemiBold)
            Text(if (file == null) stringResource(R.string.open_a_hex_file_or)
                else "${file.size} bytes · ${file.sha.take(12)}", style = MaterialTheme.typography.bodyMedium)
            Button({ go(Page.Firmware) }, colors = ButtonDefaults.buttonColors(
                containerColor = Color(0xff74E4BB), contentColor = Color(0xff06382C))) {
                Text(if (file == null) stringResource(R.string.choose_file) else stringResource(R.string.firmware_details))
            }
        }
    }
    Section(stringResource(R.string.connections))
    Panel {
        Field(stringResource(R.string.programmer), app.programmer?.display() ?: stringResource(R.string.select_usb_port)) { go(Page.Programmer) }
        HorizontalDivider()
        Field(stringResource(R.string.target), "${app.mcu.ifBlank { stringResource(R.string.select_mcu) }} · ${app.protocol}") { go(Page.Programmer) }
        HorizontalDivider()
        Field(stringResource(R.string.serial_monitor), app.uart?.display() ?: "${app.baud} baud · 8N1") { go(Page.Serial) }
    }
    Primary(stringResource(R.string.review_upload), file != null && app.compatible && app.programmer != null && !app.busy) {
        go(Page.Upload)
    }
    Note(when {
        app.ports.isEmpty() -> stringResource(R.string.no_supported_usb_port_detected)
        else -> stringResource(R.string.usb_ports_available, app.ports.size)
    })
}
