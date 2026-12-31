package io.github.franciscoiglesis.fwbench

import androidx.compose.ui.res.stringResource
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
    Section(stringResource(R.string.firmware_source))
    Note(stringResource(R.string.use_a_trusted_hex_or))
    Primary(if (app.firmware == null) stringResource(R.string.open_file) else stringResource(R.string.change_file), !app.busy) {
        picker.launch(arrayOf("*/*"))
    }
    app.firmware?.let { FirmwareDetails(it) }
}

@Composable
private fun FirmwareDetails(file: Firmware) {
    Section(if (file.packaged) stringResource(R.string.workbench_package) else "Intel HEX")
    SelectionContainer {
        Panel {
            Field(file.name, stringResource(R.string.data_bytes, file.size))
            HorizontalDivider()
            Field(stringResource(R.string.address_ranges), file.ranges)
            HorizontalDivider()
            Field("SHA-256", file.sha)
            if (file.packaged) Field(stringResource(R.string.target), "${file.mcu} · ${file.protocol}")
            for ((key, value) in file.details) {
                HorizontalDivider()
                Field(when (key) {
                    "project" -> stringResource(R.string.project)
                    "environment" -> stringResource(R.string.environment)
                    "board" -> stringResource(R.string.board)
                    "built" -> stringResource(R.string.built)
                    else -> key
                }, value)
            }
        }
    }
    if (!file.packaged) Note(stringResource(R.string.a_hex_file_does_not))
}

@Composable
private fun Ports(app: Workbench, monitor: Boolean) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Section(if (monitor) stringResource(R.string.uart_port) else stringResource(R.string.programmer_port))
        Spacer(Modifier.weight(1f))
        TextButton(onClick = app::refresh, enabled = !app.busy) { Text(stringResource(R.string.rescan)) }
    }
    val selected = if (monitor) app.uart else app.programmer
    if (app.ports.isEmpty()) {
        Note(stringResource(R.string.check_usb_host))
    } else Panel {
        for ((i, port) in app.ports.withIndex()) {
            if (i > 0) HorizontalDivider()
            Field(port.display(), when {
                port == selected -> stringResource(R.string.port_selected)
                port == app.programmer -> stringResource(R.string.programmer)
                port == app.uart -> "UART"
                else -> stringResource(R.string.available)
            }, !app.busy) { app.select(port, monitor) }
        }
    }
    if (selected != null && app.uart == app.programmer) {
        Note(stringResource(R.string.both_roles_use_this_channel))
    }
}

@Composable
fun ProgrammerScreen(app: Workbench) {
    Ports(app, false)
    Section(stringResource(R.string.target_mcu))
    if (app.firmware?.packaged == true) {
        Panel { Field(stringResource(R.string.from_package), "${app.mcu} · ${app.protocol}") }
        if (!app.compatible) Note(stringResource(R.string.unsupported_target_or_programmer_choose))
    } else {
        if (Core.protocols.size == 1) Note(stringResource(R.string.programmer_protocol, app.protocol))
        else Panel {
            for (adapter in Core.protocols) {
                Field(adapter, if (adapter == app.protocol) stringResource(R.string.port_selected) else stringResource(R.string.available), !app.busy) {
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
    Note(stringResource(R.string.identification_can_reset_the_board))
    val enabled = !app.busy && app.compatible && app.programmer != null
    Primary(stringResource(R.string.identify_target), enabled) { app.start(Action.Identify) }
    OutlinedButton({ app.start(Action.Verify) }, Modifier.fillMaxWidth(),
        enabled = enabled && app.firmware != null) { Text(stringResource(R.string.verify_only)) }
}

@Composable
fun UploadScreen(app: Workbench) {
    val file = app.firmware
    val target = app.target
    if (file == null || target == null) {
        Note(stringResource(R.string.select_firmware_mcu_and_programmer))
        return
    }
    var confirm by remember(target, file) { mutableStateOf(false) }
    Section(stringResource(R.string.programmer))
    Panel { Field(target.channel.display(), "${target.mcu} · ${target.protocol}") }
    FirmwareDetails(file)
    Note(stringResource(R.string.check_board_revision_and_wiring))
    if (app.ready) {
        Primary(stringResource(R.string.program_and_verify), !app.busy) { confirm = true }
    } else {
        Primary(stringResource(R.string.identify_target), !app.busy && app.compatible) { app.start(Action.Identify) }
    }
    if (confirm && app.ready) {
        Confirm(stringResource(R.string.write_firmware), "${file.name}\nSHA-256 · ${file.sha}\n\n${target.mcu} · ${target.protocol}\n${target.channel.display()}\n\n${stringResource(R.string.keep_the_board_connected_until)}",
            stringResource(R.string.write_and_verify), { confirm = false }) {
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
        Panel { Field(stringResource(R.string.baud_rate), "${app.baud} · 8N1", !app.busy) { menu = true } }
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
        Toggle(stringResource(R.string.capture_received_bytes), app.capture, !app.busy) { app.capture = it }
        Note(stringResource(R.string.opening_a_serial_port_can))
        Primary(stringResource(R.string.start_monitor), !app.busy && app.uart != null) { app.start(Action.Monitor) }
    } else {
        Section(stringResource(R.string.serial_monitor))
        Note("${app.uart?.display()} · ${app.baud} baud")
    }
    val bytes by app.received.collectAsStateWithLifecycle()
    val waiting = stringResource(R.string.waiting_for_data)
    val output = remember(bytes, app.hex, waiting) {
        when {
            bytes.isEmpty() -> waiting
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
        FilterChip(app.follow, { app.preferences(followOutput = !app.follow) }, label = { Text(stringResource(R.string.follow)) })
        TextButton(onClick = { app.received.value = ByteArray(0) }) { Text(stringResource(R.string.clear)) }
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
        for ((id, title) in listOf("line" to stringResource(R.string.line_lf), "text" to stringResource(R.string.text), "hex" to "Hex")) {
            FilterChip(mode == id, { mode = id }, label = { Text(title) })
        }
    }
    OutlinedTextField(message, { message = it }, label = { Text(stringResource(R.string.payload)) },
        modifier = Modifier.fillMaxWidth())
    Primary(stringResource(R.string.send)) { if (app.send(mode, message)) message = "" }
}

@Composable
private fun Captures(app: Workbench) {
    var filename by rememberSaveable { mutableStateOf("") }
    val save = rememberLauncherForActivityResult(CreateDocument("application/octet-stream")) {
        if (it != null) app.exportCapture(File(app.filesDir, filename), it)
    }
    Section(stringResource(R.string.private_captures))
    Panel {
        for (file in app.captures) {
            Field(file.name, stringResource(R.string.bytes_export, file.length())) {
                filename = file.name
                save.launch(filename)
            }
        }
    }
}

@Composable
fun HistoryScreen(app: Workbench) {
    Section(stringResource(R.string.local_activity))
    if (app.history.isEmpty()) Note(stringResource(R.string.usb_operations_will_appear_here))
    else Panel {
        for ((index, entry) in app.history.withIndex()) {
            if (index > 0) HorizontalDivider()
            Field(entry.substringBefore('\n'), localMessage(entry.substringAfter('\n')))
        }
    }
}

@Composable
fun SettingsScreen(app: Workbench) {
    Section(stringResource(R.string.serial_defaults))
    Baud(app)
    Toggle(stringResource(R.string.follow_output), app.follow) { app.preferences(followOutput = it) }
    Toggle(stringResource(R.string.hex_display), app.hex) { app.preferences(hexView = it) }
    if (Build.VERSION.SDK_INT >= 33) {
        val request = rememberLauncherForActivityResult(RequestPermission()) {
            app.report(app.getString(if (it) R.string.notifications_enabled else R.string.notifications_disabled))
        }
        OutlinedButton({ request.launch(Manifest.permission.POST_NOTIFICATIONS) }) {
            Text(stringResource(R.string.allow_usb_notifications))
        }
    }
    Section(stringResource(R.string.about))
    Panel {
        Field("Firmware Workbench", BuildConfig.VERSION_NAME)
        Field(stringResource(R.string.programmers), Core.protocols.joinToString())
        Field(stringResource(R.string.devices), Core.devices.joinToString())
    }
}
