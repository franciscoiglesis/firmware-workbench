package io.github.franciscoiglesis.fwbench

import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class AndroidTest {
    @get:Rule val screen = createAndroidComposeRule<MainActivity>()

    @Test fun recreationKeepsTheEndOfAScrolledPageVisible() {
        val app = screen.activity.application as Workbench
        val original = app.message
        val failed = app.failed
        val page = screen.onNode(SemanticsMatcher.keyIsDefined(SemanticsProperties.VerticalScrollAxisRange))
        fun scroll() = page.fetchSemanticsNode().config[SemanticsProperties.VerticalScrollAxisRange]

        try {
            screen.runOnIdle { app.report("Firmware details\n".repeat(80)) }
            page.performSemanticsAction(SemanticsActions.ScrollBy) { it(0f, 100_000f) }
            val position = scroll().value()
            assertTrue(position > 0)
            assertEquals(scroll().maxValue(), position, 1f)
            screen.activityRule.scenario.recreate()
            screen.waitForIdle()
            assertEquals(position, scroll().value(), 1f)
            assertEquals(scroll().maxValue(), scroll().value(), 1f)
        } finally {
            screen.runOnIdle { app.report(original, failed) }
        }
    }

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
