package io.github.franciscoiglesis.fwbench

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbManager
import android.net.Uri
import androidx.compose.runtime.*
import androidx.core.content.ContextCompat
import androidx.core.content.edit
import com.chaquo.python.android.PyApplication
import com.hoho.android.usbserial.driver.UsbSerialPort
import com.hoho.android.usbserial.driver.UsbSerialProber
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import org.json.JSONArray
import java.io.File
import java.text.DateFormat
import java.util.Date
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.atomic.AtomicBoolean

class Operation(
    val action: Action,
    val channel: Channel,
    val target: Target?,
    val firmware: Firmware?,
    val baud: Int,
    val capture: Boolean,
) {
    val started = AtomicBoolean()
    val stopping = AtomicBoolean()
    val outgoing = ArrayBlockingQueue<ByteArray>(16)
    val status = MutableStateFlow("Opening port…")
    val label get() = if (action == Action.Monitor) "Monitor · $baud 8N1"
        else "$action · ${target!!.mcu} · ${target.sha.take(12)}"
}

fun Exception.reason() = message?.substringBefore('\n')?.substringAfter(": ")?.take(300)
    ?.ifBlank { null } ?: "Operation failed. Check the selected file or USB connection."

// Application lifetime survives activity recreation. No operation is started from restored UI state.
class Workbench : PyApplication() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val prefs by lazy { getSharedPreferences("workbench", MODE_PRIVATE) }
    val usb by lazy { getSystemService(UsbManager::class.java) }
    private val session = Session()
    private val accessAction get() = "$packageName.USB_PERMISSION"
    private var requested: Channel? = null
    var ports by mutableStateOf(emptyList<Channel>())
        private set
    var programmer by mutableStateOf<Channel?>(null)
        private set
    var uart by mutableStateOf<Channel?>(null)
        private set
    var firmware by mutableStateOf<Firmware?>(null)
        private set
    var mcu by mutableStateOf("")
        private set
    var protocol by mutableStateOf("")
        private set
    var baud by mutableIntStateOf(115200)
        private set
    var follow by mutableStateOf(true)
        private set
    var hex by mutableStateOf(false)
        private set
    var capture by mutableStateOf(false)
    var loading by mutableStateOf(false)
        private set
    var active by mutableStateOf<Operation?>(null)
        private set
    var message by mutableStateOf("")
    var failed by mutableStateOf(false)
    var history by mutableStateOf(emptyList<String>())
        private set
    var captures by mutableStateOf(emptyList<File>())
        private set
    val received = MutableStateFlow(ByteArray(0))
    private var reviewed by mutableStateOf<Target?>(null)
    val target get() = programmer?.let { Target(it, mcu, protocol, firmware?.sha.orEmpty()) }
    val compatible get() = mcu in Core.devices && protocol in Core.protocols
    val ready get() = target?.let { it == reviewed && session.canWrite(it) } == true
    val busy get() = loading || active != null

    private val usbEvents = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            refresh()
            if (intent.action == accessAction) {
                val channel = requested
                requested = null
                if (channel != null && permitted(channel)) report("USB access granted. Start when ready.")
                else report("USB access denied. Select the port to try again.", true)
            }
        }
    }

    override fun onCreate() {
        super.onCreate()
        protocol = Core.protocols.first()
        baud = prefs.getInt("baud", 115200)
        follow = prefs.getBoolean("follow", true)
        hex = prefs.getBoolean("hex", false)
        val records = JSONArray(prefs.getString("history", "[]"))
        history = List(records.length()) { records.getString(it) }
        prefs.getString("pending", null)?.let { record("$it · Interrupted. Check device state.") }
        refreshCaptures()
        ContextCompat.registerReceiver(this, usbEvents, IntentFilter(accessAction).apply {
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
        }, ContextCompat.RECEIVER_NOT_EXPORTED)
        refresh()
    }

    fun preferences(rate: Int = baud, followOutput: Boolean = follow, hexView: Boolean = hex) {
        baud = rate
        follow = followOutput
        hex = hexView
        prefs.edit { putInt("baud", rate).putBoolean("follow", follow).putBoolean("hex", hex) }
    }

    private fun invalidate() {
        session.invalidate()
        reviewed = null
    }

    fun report(text: String, error: Boolean = false) {
        message = text
        failed = error
    }

    fun selectTarget(name: String = mcu, adapter: String = protocol) {
        if (busy || firmware?.packaged == true) return
        invalidate()
        mcu = name
        protocol = adapter
        report("")
    }

    fun importFirmware(uri: Uri) {
        if (busy) return
        invalidate()
        loading = true
        report("Reading firmware…")
        scope.launch {
            try {
                val file = withContext(Dispatchers.IO) { Core.open(contentResolver, uri) }
                firmware = file
                mcu = file.mcu
                protocol = file.protocol.ifBlank { Core.protocols.first() }
                report(if (file.packaged) "Package checksum verified." else "HEX validated. Select the MCU.")
            } catch (error: Exception) {
                report("Import failed. ${error.reason()}", true)
            } finally {
                loading = false
            }
        }
    }

    private fun channels(): Map<Channel, UsbSerialPort> {
        if (!packageManager.hasSystemFeature("android.hardware.usb.host")) return emptyMap()
        return UsbSerialProber.getDefaultProber().findAllDrivers(usb).flatMap { driver ->
            val d = driver.device
            driver.ports.map { Channel(d.deviceId, d.vendorId, d.productId, it.portNumber) to it }
        }.toMap()
    }

    fun resolve(channel: Channel) = channels()[channel]
    fun permitted(channel: Channel) = resolve(channel)?.let { usb.hasPermission(it.device) } == true

    fun refresh() {
        ports = channels().keys.toList()
        if (programmer !in ports) {
            programmer = null
            invalidate()
        }
        if (uart !in ports) uart = null
        active?.let { if (it.channel !in ports) it.stopping.set(true) }
    }

    fun select(channel: Channel, monitor: Boolean) {
        if (busy) return
        invalidate()
        if (monitor) uart = channel else programmer = channel
        report("")
        if (!permitted(channel)) requestAccess(channel)
    }

    private fun requestAccess(channel: Channel) {
        val port = resolve(channel) ?: return report("Adapter disconnected. Rescan USB.", true)
        requested = channel
        val callback = PendingIntent.getBroadcast(this, 0, Intent(accessAction).setPackage(packageName),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        usb.requestPermission(port.device, callback)
    }

    fun start(action: Action, confirmed: Target? = null) {
        if (busy) return
        refresh()
        val monitor = action == Action.Monitor
        val channel = (if (monitor) uart else programmer)
            ?: return report("Choose a connected USB port.", true)
        if (!permitted(channel)) return requestAccess(channel)
        val selected = if (monitor) null else target
        if (!monitor && !compatible) return report("Choose a supported MCU and programmer.", true)
        if (action == Action.Upload && (confirmed != selected || !ready)) {
            return report("Identify this target again before programming.", true)
        }
        if (action == Action.Verify && firmware == null) return report("Select firmware first.", true)
        if (!session.begin(action, selected)) return
        reviewed = null
        val job = Operation(action, channel, selected, firmware, baud, capture)
        active = job
        if (monitor) received.value = ByteArray(0)
        report("")
        prefs.edit { putString("pending", job.label) }
        try {
            ContextCompat.startForegroundService(this, Intent(this, WorkbenchService::class.java))
        } catch (error: Exception) {
            finish(job, error.reason(), false)
        }
    }

    fun finish(job: Operation, detail: String, success: Boolean) {
        if (active !== job) return
        session.finish()
        active = null
        if (success && job.action == Action.Identify && job.target == target) {
            session.identify(requireNotNull(job.target))
            reviewed = target
        }
        report(detail, !success)
        record("${job.label} · ${if (success) "OK" else "Incomplete"} · $detail")
        refreshCaptures()
    }

    private fun record(detail: String) {
        history = (listOf(DateFormat.getDateTimeInstance().format(Date()) + "\n" + detail) + history).take(200)
        prefs.edit { putString("history", JSONArray(history).toString()).remove("pending") }
    }

    fun send(mode: String, text: String): Boolean {
        val job = active ?: return false
        if (job.action != Action.Monitor || job.stopping.get()) return false
        return try {
            require(job.outgoing.offer(Core.encode(mode, text))) { "Queue full. Try again." }
            report("")
            true
        } catch (error: Exception) {
            report(error.reason(), true)
            false
        }
    }

    private fun refreshCaptures() {
        captures = filesDir.listFiles()?.filter { it.name.endsWith(".raw") }?.sortedByDescending { it.lastModified() }.orEmpty()
    }

    fun exportCapture(file: File, uri: Uri) {
        scope.launch {
            try {
                withContext(Dispatchers.IO) {
                    require(file in captures && file.isFile)
                    checkNotNull(contentResolver.openOutputStream(uri, "wt")).use { destination ->
                        file.inputStream().use { it.copyTo(destination) }
                    }
                }
                report("Capture exported.")
            } catch (error: Exception) {
                report("Could not export capture. ${error.reason()}", true)
            }
        }
    }
}
