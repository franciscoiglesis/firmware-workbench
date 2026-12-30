package io.github.franciscoiglesis.fwbench

data class Channel(val device: Int, val vendor: Int, val product: Int, val index: Int) {
    val label get() = "%04X:%04X · USB %d / port %d".format(vendor, product, device, index + 1)
}
data class Target(val channel: Channel, val mcu: String, val protocol: String, val sha: String)
enum class Action { Identify, Upload, Verify, Monitor }

// Only the main thread changes the selected target or consumes an identification.
class Session {
    private var reviewed: Target? = null
    private var busy = false

    fun identify(target: Target) { reviewed = target }
    fun invalidate() { reviewed = null }
    fun canWrite(target: Target) = !busy && target.sha.isNotEmpty() && target == reviewed

    fun begin(action: Action, target: Target?): Boolean {
        if (busy || (action != Action.Monitor && target == null)) return false
        if (action == Action.Upload && !canWrite(requireNotNull(target))) return false
        invalidate()
        busy = true
        return true
    }

    fun finish() { busy = false }
}

// USB packets can include both the response header and part of its body.
class ReceiveBuffer(private val receive: (ByteArray) -> Int) {
    private val packet = ByteArray(4096)
    private var cursor = 0
    private var end = 0
    fun read(count: Int): ByteArray {
        if (cursor == end) {
            end = receive(packet)
            cursor = 0
        }
        val start = cursor
        cursor = minOf(cursor + count, end)
        return packet.copyOfRange(start, cursor)
    }
}

enum class Page { Home, Firmware, Programmer, Upload, Serial, History, Settings }

fun navigate(path: List<Page>, destination: Page): List<Page> {
    val previous = path.indexOf(destination)
    return when {
        previous >= 0 -> path.take(previous + 1)
        destination == Page.Settings -> path + destination
        else -> listOf(Page.Home, destination)
    }
}
