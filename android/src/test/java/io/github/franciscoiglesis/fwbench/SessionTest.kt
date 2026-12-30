package io.github.franciscoiglesis.fwbench

import org.junit.Assert.*
import org.junit.Test

class SessionTest {
    private val link = Channel(12, 0x1a86, 0x7523, 0)
    private val target = Target(link, "attiny3217", "jtag2updi", "abc")

    @Test fun settingsReturnToTheTaskAndBreadcrumbsTrimTheStack() {
        val root = listOf(Page.Home)
        val serial = navigate(root, Page.Serial)
        val settings = navigate(serial, Page.Settings)
        assertEquals(serial, settings.dropLast(1))
        assertEquals(settings, navigate(settings, Page.Settings))
        assertEquals(serial, navigate(settings, Page.Serial))
        assertEquals(root, navigate(settings, Page.Home))
    }

    @Test fun consentOnlyCoversTheReviewedChannelTargetAndImage() {
        val state = Session()
        assertFalse(state.canWrite(target))
        state.identify(target)
        assertTrue(state.canWrite(target))
        assertFalse(state.canWrite(target.copy(channel = link.copy(index = 1))))
        assertFalse(state.canWrite(target.copy(mcu = "attiny1616")))
        assertFalse(state.canWrite(target.copy(sha = "def")))
        assertTrue(state.begin(Action.Upload, target))
        assertFalse(state.begin(Action.Upload, target))
        state.finish()
        assertFalse(state.begin(Action.Upload, target))
    }

    @Test fun detachAndMonitorInvalidateReview() {
        val state = Session()
        state.identify(target)
        state.invalidate()
        assertFalse(state.canWrite(target))
        state.identify(target)
        assertTrue(state.begin(Action.Monitor, null))
        assertFalse(state.begin(Action.Verify, target))
        state.finish()
        assertFalse(state.canWrite(target))
    }

    @Test fun serialReadsRetainTheRemainderOfTheUsbPacket() {
        val packet = byteArrayOf(1, 2, -1, 3, 4, 5)
        var calls = 0
        val stream = ReceiveBuffer {
            packet.copyInto(it)
            calls++
            packet.size
        }
        assertArrayEquals(byteArrayOf(1,2), stream.read(2))
        assertArrayEquals(byteArrayOf(-1,3,4,5), stream.read(8))
        assertEquals(1,calls)
    }
}
