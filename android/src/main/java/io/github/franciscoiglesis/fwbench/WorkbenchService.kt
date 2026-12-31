package io.github.franciscoiglesis.fwbench

import android.app.*
import android.content.Intent
import android.os.Build
import android.os.SystemClock
import androidx.core.app.NotificationCompat
import com.hoho.android.usbserial.driver.UsbSerialPort
import kotlinx.coroutines.*
import java.io.File

// Chaquopy calls these methods on the USB worker thread.
class ProgrammerPort(private val port: UsbSerialPort, private val job: Operation) {
    private val rx = ReceiveBuffer { port.read(it, 2000) }
    fun read(count: Int) = rx.read(count)
    fun write(bytes: ByteArray) = port.write(bytes, 2000)
    fun setBaud(rate: Int) = port.setParameters(rate, 8, UsbSerialPort.STOPBITS_1, UsbSerialPort.PARITY_NONE)
    fun progress(phase: String, step: Int, total: Int) {
        job.status.value = "$phase · $step / $total pages"
    }
    fun stopped() = job.stopping.get()
}

class WorkbenchService : Service() {
    private val app get() = application as Workbench
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    override fun onBind(intent: Intent?) = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val job = app.active
        if (job == null) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (!job.started.compareAndSet(false, true)) return START_NOT_STICKY
        try {
            check(app.permitted(job.channel)) { "USB permission lost. Select the device again." }
            val channelId = "device"
            if (Build.VERSION.SDK_INT >= 26) {
                getSystemService(NotificationManager::class.java).createNotificationChannel(
                    NotificationChannel(channelId, translateMessage("USB operations", resources.configuration.locales[0].language), NotificationManager.IMPORTANCE_LOW)
                )
            }
            val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP),
                PendingIntent.FLAG_IMMUTABLE)
            startForeground(1, NotificationCompat.Builder(this, channelId)
                .setSmallIcon(R.drawable.notification)
                .setContentTitle(translateMessage(job.label, resources.configuration.locales[0].language))
                .setContentText(translateMessage(job.channel.label, resources.configuration.locales[0].language))
                .setContentIntent(open).setOngoing(true).build())
        } catch (error: Exception) {
            app.finish(job, error.reason(), false)
            stopSelf()
            return START_NOT_STICKY
        }
        scope.launch {
            try {
                val result = withContext(Dispatchers.IO) { execute(job) }
                if (job.stopping.get() && job.action != Action.Monitor) {
                    app.finish(job, "Stopped. Check device state before retrying.", false)
                } else app.finish(job, result, true)
            } catch (error: Exception) {
                app.finish(job, error.reason(), false)
            } finally {
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
            }
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    private fun execute(job: Operation): String {
        val port = app.resolve(job.channel) ?: error("Adapter disconnected. Select the port again.")
        check(!job.stopping.get()) { "Stopped before connecting." }
        val connection = app.usb.openDevice(port.device) ?: error("Request USB access again.")
        try {
            port.open(connection)
            val bridge = ProgrammerPort(port, job)
            if (job.action == Action.Monitor) {
                bridge.setBaud(job.baud)
                return monitor(job, port)
            }
            val target = requireNotNull(job.target)
            bridge.setBaud(19200)
            job.status.value = "Checking device signature…"
            return Core.programming.callAttr("run_usb", bridge, job.action.name.lowercase(),
                target.mcu, target.protocol, job.firmware?.image, target.sha).toString()
        } finally {
            if (port.isOpen) port.close() else connection.close()
        }
    }

    private fun monitor(job: Operation, port: UsbSerialPort): String {
        val capture = if (job.capture) File.createTempFile("uart-", ".raw", filesDir) else null
        var received = 0L
        val buffer = ByteArray(4096)
        var lastUpdate = 0L
        var pending = ByteArray(0)
        fun publish() {
            if (pending.isNotEmpty()) {
                val data = app.received.value + pending
                app.received.value = data.copyOfRange(maxOf(0, data.size - 16384), data.size)
                pending = ByteArray(0)
            }
            job.status.value = "Receiving · $received B"
            lastUpdate = SystemClock.elapsedRealtime()
        }
        capture?.outputStream().use { output ->
            publish()
            try {
                while (!job.stopping.get()) {
                    job.outgoing.poll()?.let { port.write(it, 2000) }
                    val count = port.read(buffer, 50)
                    if (count > 0) {
                        output?.write(buffer, 0, count)
                        pending += buffer.copyOf(count)
                        received += count
                    }
                    if (pending.size >= 16384 || (pending.isNotEmpty() &&
                            SystemClock.elapsedRealtime() - lastUpdate >= 100)) publish()
                }
            } finally {
                publish()
            }
        }
        check(app.resolve(job.channel) != null) { "UART disconnected. Check the capture." }
        return "Monitor stopped · $received B received"
    }
}
