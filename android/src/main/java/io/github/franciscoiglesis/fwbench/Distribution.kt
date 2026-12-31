package io.github.franciscoiglesis.fwbench

import androidx.compose.runtime.Composable

internal enum class Ownership {
    Community, Unknown, Pending, Premium, Free;
    fun allowsAds(consent: Boolean) = this == Free && consent
}

internal fun bannerFits(page: Page, busy: Boolean, keyboard: Boolean, width: Int, height: Int) =
    page == Page.Home && !busy && !keyboard && width >= 320 && height >= 640

internal interface Distribution {
    val ownership: Ownership
    val adsAllowed: Boolean
    fun restore()
    fun purchase()
    fun close()
    @Composable fun Settings()
    @Composable fun Banner()
}
