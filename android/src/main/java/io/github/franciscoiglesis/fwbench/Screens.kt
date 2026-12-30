package io.github.franciscoiglesis.fwbench

import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts.*
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import java.io.File

@Composable
fun FirmwareScreen(app: Workbench) {
    val picker = rememberLauncherForActivityResult(OpenDocument()) { uri ->
        uri?.let { app.importFirmware(it) }
    }
    Section("Firmware source")
    Note("Use a trusted .hex or .fwpack file. The selected copy stays in memory until you replace it or close the app.")
    Primary(if (app.firmware == null) "Open file" else "Change file", !app.busy) {
        picker.launch(arrayOf("*/*"))
    }
    app.firmware?.let { FirmwareDetails(it) }
}

@Composable
private fun FirmwareDetails(file: Firmware) {
    Section(if (file.packaged) "Workbench package" else "Intel HEX")
    SelectionContainer {
        Panel {
            Field(file.name, "${file.size} data bytes")
            HorizontalDivider()
            Field("Address ranges", file.ranges)
            HorizontalDivider()
            Field("SHA-256", file.sha)
            if (file.packaged) Field("Target", "${file.mcu} · ${file.protocol}")
            for ((key, value) in file.details) {
                HorizontalDivider()
                Field(key, value)
            }
        }
    }
    if (!file.packaged) Note("A HEX file does not identify the target. Check the selected MCU before programming.")
}

@Composable
private fun Ports(app: Workbench, monitor: Boolean) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Section(if (monitor) "UART port" else "Programmer port")
        Spacer(Modifier.weight(1f))
        TextButton(onClick = app::refresh, enabled = !app.busy) { Text("Rescan") }
    }
    val selected = if (monitor) app.uart else app.programmer
    if (app.ports.isEmpty()) {
        Note("No supported USB port detected. Check USB host support, the cable and adapter.")
    } else Panel {
        for ((i, port) in app.ports.withIndex()) {
            if (i > 0) HorizontalDivider()
            Field(port.label, when {
                port == selected -> "Selected"
                port == app.programmer -> "Programmer"
                port == app.uart -> "UART"
                else -> "Available"
            }, !app.busy) { app.select(port, monitor) }
        }
    }
    if (selected != null && app.uart == app.programmer) {
        Note("Both roles use this channel. Recheck wiring before switching between the programmer and UART.")
    }
}

@Composable
fun ProgrammerScreen(app: Workbench) {
    Ports(app, false)
    Section("Target MCU")
    if (app.firmware?.packaged == true) {
        Panel { Field("From package", "${app.mcu} · ${app.protocol}") }
        if (!app.compatible) Note("Unsupported target or programmer. Choose a compatible package.")
    } else {
        if (Core.protocols.size == 1) Note("Programmer protocol · ${app.protocol}")
        else Panel {
            for (adapter in Core.protocols) {
                Field(adapter, if (adapter == app.protocol) "Selected" else "Available", !app.busy) {
                    app.selectTarget(adapter = adapter)
                }
            }
        }
        Panel {
            for (device in Core.devices) {
                Row(Modifier.fillMaxWidth().clickable(enabled = !app.busy) { app.selectTarget(name = device) }
                    .padding(horizontal = 8.dp).heightIn(min = 52.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    RadioButton(device == app.mcu, { app.selectTarget(name = device) }, enabled = !app.busy)
                    Text(device, fontFamily = FontFamily.Monospace)
                }
            }
        }
    }
    Note("Identification can reset the board. Check the target and connections first.")
    val enabled = !app.busy && app.compatible && app.programmer != null
    Primary("Identify target", enabled) { app.start(Action.Identify) }
    OutlinedButton({ app.start(Action.Verify) }, Modifier.fillMaxWidth(),
        enabled = enabled && app.firmware != null) { Text("Verify only") }
}

@Composable
fun UploadScreen(app: Workbench) {
    val file = app.firmware
    val target = app.target
    if (file == null || target == null) {
        Note("Select firmware, MCU and programmer from Home.")
        return
    }
    var confirm by remember(target, file) { mutableStateOf(false) }
    Section("Programmer")
    Panel { Field(target.channel.label, "${target.mcu} · ${target.protocol}") }
    FirmwareDetails(file)
    Note("Check board revision and wiring. Access can reset the target. Only pages containing the selected data will be updated.")
    if (app.ready) {
        Primary("Program and verify", !app.busy) { confirm = true }
    } else {
        Primary("Identify target", !app.busy && app.compatible) { app.start(Action.Identify) }
    }
    if (confirm && app.ready) {
        Confirm("Write firmware?", "${file.name}\nSHA-256 · ${file.sha}\n\n${target.mcu} · ${target.protocol}\n${target.channel.label}\n\nKeep the board connected until verification finishes.",
            "Write and verify", { confirm = false }) {
            confirm = false
            app.start(Action.Upload, target)
        }
    }
}

@Composable
private fun Toggle(title: String, checked: Boolean, enabled: Boolean = true, change: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(enabled = enabled) { change(!checked) }
        .heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(title, Modifier.weight(1f))
        Switch(checked, change, enabled = enabled)
    }
}

@Composable
private fun Baud(app: Workbench) {
    var menu by remember { mutableStateOf(false) }
    Box {
        Panel { Field("Baud rate", "${app.baud} · 8N1", !app.busy) { menu = true } }
        DropdownMenu(menu, onDismissRequest = { menu = false }) {
            for (rate in Core.rates) {
                DropdownMenuItem(text = { Text(rate.toString()) }, onClick = {
                    app.preferences(rate = rate)
                    menu = false
                })
            }
        }
    }
}

@Composable
fun SerialScreen(app: Workbench) {
    val monitoring = app.active?.action == Action.Monitor
    if (!monitoring) {
        Ports(app, true)
        Baud(app)
        Toggle("Capture received bytes", app.capture, !app.busy) { app.capture = it }
        Note("Opening a serial port can reset the device.")
        Primary("Start monitor", !app.busy && app.uart != null) { app.start(Action.Monitor) }
    } else {
        Section("Serial monitor")
        Note("${app.uart?.label} · ${app.baud} baud")
    }
    val bytes by app.received.collectAsStateWithLifecycle()
    val output = remember(bytes, app.hex) {
        when {
            bytes.isEmpty() -> "Waiting for data…"
            app.hex -> bytes.toHexLines()
            else -> bytes.decodeToString()
        }
    }
    val scroll = rememberScrollState()
    LaunchedEffect(scroll.maxValue, bytes, app.follow) {
        if (app.follow) scroll.scrollTo(scroll.maxValue)
    }
    Surface(Modifier.fillMaxWidth().height(190.dp), shape = RoundedCornerShape(12.dp),
        color = Color(0xff0B1F23)) {
        SelectionContainer {
            Text(output, Modifier.padding(12.dp).verticalScroll(scroll), color = Color(0xffB7F5DA),
                fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
        }
    }
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        FilterChip(app.hex, { app.preferences(hexView = !app.hex) }, label = { Text("Hex") })
        FilterChip(app.follow, { app.preferences(followOutput = !app.follow) }, label = { Text("Follow") })
        TextButton(onClick = { app.received.value = ByteArray(0) }) { Text("Clear") }
    }
    if (monitoring) Transmitter(app)
    if (app.captures.isNotEmpty()) Captures(app)
}

private const val DIGITS = "0123456789ABCDEF"

private fun ByteArray.toHexLines() = buildString {
    for ((i, value) in this@toHexLines.withIndex()) {
        if (i != 0) append(if (i % 8 == 0) '\n' else ' ')
        append(DIGITS[value.toInt() shr 4 and 15])
        append(DIGITS[value.toInt() and 15])
    }
}

@Composable
private fun Transmitter(app: Workbench) {
    var message by rememberSaveable { mutableStateOf("") }
    var mode by rememberSaveable { mutableStateOf("line") }
    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        for ((id, title) in listOf("line" to "Line + LF", "text" to "Text", "hex" to "Hex")) {
            FilterChip(mode == id, { mode = id }, label = { Text(title) })
        }
    }
    OutlinedTextField(message, { message = it }, label = { Text("Payload") },
        modifier = Modifier.fillMaxWidth())
    Primary("Send") { if (app.send(mode, message)) message = "" }
}

@Composable
private fun Captures(app: Workbench) {
    var filename by rememberSaveable { mutableStateOf("") }
    val save = rememberLauncherForActivityResult(CreateDocument("application/octet-stream")) {
        if (it != null) app.exportCapture(File(app.filesDir, filename), it)
    }
    Section("Private captures")
    Panel {
        for (file in app.captures) {
            Field(file.name, "${file.length()} bytes · Export") {
                filename = file.name
                save.launch(filename)
            }
        }
    }
}

@Composable
fun HistoryScreen(app: Workbench) {
    Section("Local activity")
    if (app.history.isEmpty()) Note("USB operations will appear here. Raw data stays out of history.")
    else Panel {
        for ((index, entry) in app.history.withIndex()) {
            if (index > 0) HorizontalDivider()
            Field(entry.substringBefore('\n'), entry.substringAfter('\n'))
        }
    }
}

@Composable
fun SettingsScreen(app: Workbench) {
    Section("Serial defaults")
    Baud(app)
    Toggle("Follow output", app.follow) { app.preferences(followOutput = it) }
    Toggle("Hex display", app.hex) { app.preferences(hexView = it) }
    if (Build.VERSION.SDK_INT >= 33) {
        val request = rememberLauncherForActivityResult(RequestPermission()) {
            app.report(if (it) "Notifications enabled." else "Notifications disabled.")
        }
        OutlinedButton({ request.launch(Manifest.permission.POST_NOTIFICATIONS) }) {
            Text("Allow USB notifications")
        }
    }
    Section("About")
    Panel {
        Field("Firmware Workbench", BuildConfig.VERSION_NAME)
        Field("Programmers", Core.protocols.joinToString())
        Field("Devices", Core.devices.joinToString())
    }
}
