package io.github.franciscoiglesis.fwbench

import android.util.Base64
import androidx.core.content.edit
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.lifecycleScope
import com.android.billingclient.api.*
import com.android.billingclient.api.BillingClient.BillingResponseCode.*
import com.android.billingclient.api.BillingClient.ProductType.INAPP
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.security.KeyFactory
import java.security.Signature
import java.security.spec.X509EncodedKeySpec

private const val PRODUCT = "remove_ads"

internal fun reconcile(completed: Boolean, verified: Boolean, pending: Boolean) = when {
    completed && verified -> Ownership.Premium
    completed -> Ownership.Unknown
    pending -> Ownership.Pending
    else -> Ownership.Free
}

internal fun distribution(activity: MainActivity): Distribution = Play(activity)

private class Play(private val activity: MainActivity) : Distribution, BillingClientStateListener {
    private val cache = activity.getSharedPreferences("entitlement", 0)
    private val cached get() = if (cache.getBoolean(PRODUCT, false)) Ownership.Premium else Ownership.Unknown
    override var ownership by mutableStateOf(cached)
        private set
    private val ads = Advertising(activity)
    override val adsAllowed get() = ownership.allowsAds(ads.allowed)
    private var product by mutableStateOf<ProductDetails?>(null)
    private var notice by mutableIntStateOf(0)
    private var connecting = false
    private var generation = 0
    private var closed = false
    private val client = BillingClient.newBuilder(activity)
        .enablePendingPurchases(PendingPurchasesParams.newBuilder().enableOneTimeProducts().build())
        .setListener { result, purchases ->
            if (!closed) when (result.responseCode) {
                OK -> {
                    generation++
                    ownership = cached
                    if (purchases.isNullOrEmpty()) restore() else applyPurchases(purchases)
                }
                ITEM_ALREADY_OWNED -> restore()
                USER_CANCELED -> notice = R.string.purchase_cancelled
                else -> unavailable()
            }
        }.build()

    private fun unavailable() {
        ownership = cached
        notice = R.string.google_play_unavailable_try_restoring
    }

    override fun restore() {
        if (closed || connecting) return
        if (BuildConfig.BILLING_KEY.isEmpty()) return unavailable()
        if (client.isReady) refresh() else {
            connecting = true
            client.startConnection(this)
        }
    }

    override fun onBillingSetupFinished(result: BillingResult) {
        connecting = false
        if (closed) return
        if (result.responseCode == OK) refresh() else unavailable()
    }

    override fun onBillingServiceDisconnected() {
        connecting = false
        generation++
        unavailable()
    }

    private fun refresh() {
        val request = ++generation
        ownership = cached
        notice = 0
        val query = QueryPurchasesParams.newBuilder().setProductType(INAPP).build()
        client.queryPurchasesAsync(query) { result, purchases ->
            activity.runOnUiThread {
                if (request != generation || closed) return@runOnUiThread
                if (result.responseCode == OK) applyPurchases(purchases) else unavailable()
            }
        }
        val item = QueryProductDetailsParams.Product.newBuilder()
            .setProductId(PRODUCT).setProductType(INAPP).build()
        val details = QueryProductDetailsParams.newBuilder().setProductList(listOf(item)).build()
        client.queryProductDetailsAsync(details) { result, response ->
            activity.runOnUiThread {
                if (request != generation || closed) return@runOnUiThread
                product = response.productDetailsList.firstOrNull { it.productId == PRODUCT }
                if (result.responseCode != OK || product == null) {
                    notice = R.string.google_play_unavailable_try_restoring
                }
            }
        }
    }

    private fun verified(p: Purchase): Boolean = runCatching {
        val key = X509EncodedKeySpec(Base64.decode(BuildConfig.BILLING_KEY, Base64.DEFAULT))
        p.packageName == activity.packageName && p.purchaseToken.isNotEmpty() &&
            Signature.getInstance("SHA1withRSA").run {
                initVerify(KeyFactory.getInstance("RSA").generatePublic(key))
                update(p.originalJson.toByteArray())
                verify(Base64.decode(p.signature, Base64.DEFAULT))
            }
    }.getOrDefault(false)

    private fun applyPurchases(purchases: List<Purchase>) {
        val items = purchases.filter { PRODUCT in it.products }
        val paid = items.filter { it.purchaseState == Purchase.PurchaseState.PURCHASED }
        val valid = paid.firstOrNull(::verified)
        val state = reconcile(paid.isNotEmpty(), valid != null,
            items.any { it.purchaseState == Purchase.PurchaseState.PENDING })
        if (state == Ownership.Unknown) return unavailable()
        ownership = state
        cache.edit { putBoolean(PRODUCT, state == Ownership.Premium) }
        if (valid != null && !valid.isAcknowledged) acknowledge(valid.purchaseToken, 0)
        if (state == Ownership.Free) ads.requestConsent()
    }

    private fun acknowledge(token: String, attempt: Int) {
        val params = AcknowledgePurchaseParams.newBuilder().setPurchaseToken(token).build()
        client.acknowledgePurchase(params) { result ->
            if (result.responseCode != OK) activity.lifecycleScope.launch {
                if (attempt >= 5) {
                    notice = R.string.google_play_unavailable_try_restoring
                    return@launch
                }
                delay(2000L shl attempt)
                if (ownership == Ownership.Premium && !closed) {
                    if (client.isReady) acknowledge(token, attempt + 1) else restore()
                }
            }
        }
    }

    override fun purchase() {
        if (ownership != Ownership.Free) return
        val details = product ?: return
        val offer = details.oneTimePurchaseOfferDetails ?: return
        val item = BillingFlowParams.ProductDetailsParams.newBuilder().setProductDetails(details)
        offer.offerToken?.let { item.setOfferToken(it) }
        val flow = BillingFlowParams.newBuilder().setProductDetailsParamsList(listOf(item.build())).build()
        when (client.launchBillingFlow(activity, flow).responseCode) {
            OK -> notice = 0
            ITEM_ALREADY_OWNED -> restore()
            else -> unavailable()
        }
    }

    @Composable override fun Settings() {
        Section("Google Play")
        when (ownership) {
            Ownership.Premium -> Note("Premium")
            Ownership.Free -> {
                val price = product?.oneTimePurchaseOfferDetails?.formattedPrice
                if (price != null) {
                    Note(stringResource(R.string.one_time_purchase))
                    OutlinedButton(onClick = ::purchase) {
                        Text("${stringResource(R.string.remove_ads)} · $price")
                    }
                }
            }
            Ownership.Pending -> Note(stringResource(R.string.purchase_pending))
            else -> if (notice == 0) Note(stringResource(R.string.checking_purchase))
        }
        if (notice != 0) Note(stringResource(notice))
        TextButton(onClick = { restore() }) { Text(stringResource(R.string.restore_purchase)) }
        ads.PrivacyOptions()
        val handler = LocalUriHandler.current
        TextButton(onClick = {
            handler.openUri("https://francisco-iglesis.click/firmware-workbench/privacy/")
        }) { Text(stringResource(R.string.privacy_policy)) }
    }

    @Composable override fun Banner() = ads.Banner()

    override fun close() {
        closed = true
        client.endConnection()
    }
}
