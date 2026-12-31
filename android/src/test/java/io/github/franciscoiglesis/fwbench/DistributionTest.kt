package io.github.franciscoiglesis.fwbench

import org.junit.Assert.*
import org.junit.Test

class DistributionTest {
    @Test fun applicationIdMatchesEditionAndBuildType() {
        val edition = when (BuildConfig.FLAVOR) {
            "github" -> "io.github.franciscoiglesis.fwbench.community"
            "play" -> "io.github.franciscoiglesis.fwbench"
            else -> error("Unknown distribution")
        }
        val expected = if (BuildConfig.DEBUG) "$edition.debug" else edition
        assertEquals(expected, BuildConfig.APPLICATION_ID)
    }

    @Test fun spanishDiagnosticsPreserveTechnicalValues() {
        val error = "Signature mismatch. Expected attiny3217 (1E9522)."
        assertEquals(error, translateMessage(error, "en"))
        assertEquals("Firma incorrecta. Se esperaba attiny3217 (1E9522).", translateMessage(error, "es"))
    }

    @Test fun onlyIdleHomeCanShowAds() {
        fun eligible(page: Page = Page.Home, busy: Boolean = false, keyboard: Boolean = false,
                     width: Int = 360, height: Int = 720) =
            bannerFits(page, busy, keyboard, width, height)
        assertTrue(eligible())
        Page.entries.filter { it != Page.Home }.forEach { assertFalse(eligible(it)) }
        assertFalse(eligible(busy = true))
        assertFalse(eligible(keyboard = true))
        assertFalse(eligible(width = 319))
        assertFalse(eligible(height = 480))
    }

    @Test fun onlyConfirmedFreeAccountsWithConsentCanShowAds() {
        for (state in Ownership.entries) {
            assertFalse(state.allowsAds(false))
            assertEquals(state == Ownership.Free, state.allowsAds(true))
        }
    }
}
