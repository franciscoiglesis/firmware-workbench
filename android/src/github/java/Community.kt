package io.github.franciscoiglesis.fwbench

import androidx.compose.runtime.Composable

internal fun distribution(activity: MainActivity): Distribution = Community

private object Community : Distribution {
    override val ownership = Ownership.Community
    override val adsAllowed = false
    override fun purchase() {}
    override fun restore() {}
    override fun close() {}
    @Composable override fun Settings() {}
    @Composable override fun Banner() {}
}
