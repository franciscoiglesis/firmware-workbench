package io.github.franciscoiglesis.fwbench

import android.content.ContentResolver
import android.net.Uri
import android.provider.OpenableColumns
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import org.json.JSONObject
import java.io.ByteArrayOutputStream

object Core {
    val programming get() = Python.getInstance().getModule("fwbench_core.programming")
    private val images get() = Python.getInstance().getModule("fwbench_core.images")
    val devices by lazy { programming["PARTS"]!!.asMap().keys.map { it.toString() } }
    val protocols by lazy { programming["PROGRAMMERS"]!!.asMap().keys.map { it.toString() } }
    private val serial by lazy { Python.getInstance().getModule("fwbench_core.serial") }
    val rates by lazy { serial["SERIAL_RATES"]!!.asList().map { it.toString().toInt() } }

    fun encode(mode: String, text: String): ByteArray =
        serial.callAttr("encode", mode, text).toJava(ByteArray::class.java)

    fun parse(name: String, bytes: ByteArray): Firmware {
        val image = images.callAttr("load_image", name, bytes)
        return Firmware(name, image, JSONObject(image.callAttr("review").toString()))
    }

    fun open(resolver: ContentResolver, uri: Uri): Firmware {
        val name = resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)
            ?.use { if (it.moveToFirst()) it.getString(0) else null }
            ?: error("Cannot read the filename. Choose a local .hex or .fwpack file.")
        val limit = images["MAX_INPUT"]!!.toInt()
        val bytes = ByteArrayOutputStream()
        requireNotNull(resolver.openInputStream(uri)) { "Could not open firmware." }.use { input ->
            val buf = ByteArray(8192)
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                require(bytes.size() + n <= limit) { "Choose a file up to 4 MiB." }
                bytes.write(buf, 0, n)
            }
        }
        return parse(name, bytes.toByteArray())
    }
}

class Firmware(val name: String, val image: PyObject, review: JSONObject) {
    val sha = review.getString("sha256")
    val size = review.getInt("size")
    private val meta = review.getJSONObject("metadata")
    val mcu = meta.optString("mcu")
    val protocol = meta.optString("protocol")
    val packaged = mcu.isNotEmpty()
    val ranges = review.getJSONArray("ranges").let { spans ->
        val visible = List(spans.length()) { spans.getString(it) }.joinToString(", ")
        if (review.getInt("range_count") > spans.length()) "$visible …" else visible
    }
    val details = buildList {
        if (packaged) {
            for (key in listOf("project", "environment", "board", "built")) {
                if (meta.optString(key).isNotBlank()) add(key to meta.getString(key))
            }
            val values = meta.getJSONObject("parameters")
            for (key in values.keys()) add(key to values.getString(key))
        }
    }
}
