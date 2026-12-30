package io.github.franciscoiglesis.fwbench

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class AndroidTest {
    @get:Rule val screen = createAndroidComposeRule<MainActivity>()

    @Test fun offlineReviewAndNavigation() {
        val file = Core.parse("test.hex", ":0400020001020304F0\n:00000001FF\n".toByteArray())
        assertEquals(4, file.size)
        assertArrayEquals(byteArrayOf(-1, 1), Core.encode("hex", "FF 01"))
        assertTrue("attiny3217" in Core.devices)
        screen.onNodeWithText("Review upload").assertIsNotEnabled()
        screen.onNodeWithText("Serial").performClick()
        screen.onNodeWithText("Start monitor").assertIsNotEnabled()
        screen.onNodeWithText("Home").performClick()
        screen.onNodeWithText("Review upload").assertIsNotEnabled()
    }
}
