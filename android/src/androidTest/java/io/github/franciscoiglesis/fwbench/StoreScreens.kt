package io.github.franciscoiglesis.fwbench

import android.graphics.Bitmap
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import org.junit.Rule
import org.junit.Test

// Opt in on a clean review device. Capture the Compose root only.
class StoreScreens {
    @get:Rule val screen = createAndroidComposeRule<MainActivity>()

    @Test fun capture() {
        if (InstrumentationRegistry.getArguments().getString("storeScreens") != "true") return
        val app = screen.activity.application as Workbench
        check(app.firmware == null && app.history.isEmpty() && app.captures.isEmpty() &&
            app.ports.isEmpty() && !app.busy && app.message.isBlank())
        fun click(label: Int) = screen.onNodeWithText(app.getString(label)).performClick()
        fun save(name: String) {
            screen.waitForIdle()
            val bitmap = screen.onRoot().captureToImage().asAndroidBitmap()
            File(app.cacheDir, "$name.png").outputStream().use {
                check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it))
            }
        }
        save("home")
        click(R.string.choose_file)
        save("firmware")
        screen.onNodeWithContentDescription(app.getString(R.string.back)).performClick()
        click(R.string.programmer)
        save("programmer")
        click(R.string.serial)
        save("serial")
        click(R.string.history)
        save("history")
        screen.onNodeWithContentDescription(app.getString(R.string.settings)).performClick()
        save("settings")
    }
}
