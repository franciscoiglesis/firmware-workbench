package io.github.franciscoiglesis.fwbench

import android.os.Bundle
import androidx.compose.foundation.layout.size
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import com.google.android.libraries.ads.mobile.sdk.MobileAds
import com.google.android.libraries.ads.mobile.sdk.banner.*
import com.google.android.libraries.ads.mobile.sdk.common.AdLoadCallback
import com.google.android.libraries.ads.mobile.sdk.initialization.InitializationConfig
import com.google.android.ump.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

internal class Advertising(private val activity: MainActivity) {
    private val consent by lazy { UserMessagingPlatform.getConsentInformation(activity) }
    private var requested = false
    private var options by mutableStateOf(false)
    var allowed by mutableStateOf(false)
        private set

    fun requestConsent() {
        if (requested) return
        requested = true
        consent.requestConsentInfoUpdate(activity, ConsentRequestParameters.Builder().build(), {
            options = consent.privacyOptionsRequirementStatus ==
                ConsentInformation.PrivacyOptionsRequirementStatus.REQUIRED
            val app = activity.application as Workbench
            if (app.busy || !activity.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) {
                requested = false
                return@requestConsentInfoUpdate
            }
            UserMessagingPlatform.loadAndShowConsentFormIfRequired(activity) { error ->
                allowed = error == null && consent.canRequestAds()
                if (error != null) requested = false
            }
        }, { requested = false })
    }

    @Composable fun PrivacyOptions() {
        if (options) TextButton(onClick = {
            allowed = false
            UserMessagingPlatform.showPrivacyOptionsForm(activity) { error ->
                allowed = error == null && consent.canRequestAds()
            }
        }) { Text(stringResource(R.string.privacy_options)) }
    }

    @Composable fun Banner() {
        var initialized by remember { mutableStateOf(false) }
        LaunchedEffect(Unit) {
            initialized = withContext(Dispatchers.IO) {
                runCatching {
                    if (!MobileAds.isInitialized) {
                        MobileAds.initialize(activity.applicationContext,
                            InitializationConfig.Builder(BuildConfig.ADMOB_APP)
                                .disableSdkCrashReporting().build())
                    }
                    true
                }.getOrDefault(false)
            }
        }
        if (initialized) AndroidView(
            modifier = Modifier.size(320.dp, 50.dp),
            factory = { context ->
                AdView(context).apply {
                    val extras = Bundle().apply { putInt("npa", 1) }
                    val request = BannerAdRequest.Builder(BuildConfig.BANNER, AdSize.BANNER)
                        .setGoogleExtrasBundle(extras).build()
                    loadAd(request, object : AdLoadCallback<BannerAd> {})
                }
            },
            onRelease = { it.destroy() }
        )
    }
}
