package io.github.franciscoiglesis.fwbench

import org.junit.Assert.*
import org.junit.Test

class PurchaseTest {
    @Test fun completedPurchasesRequireVerification() {
        assertEquals(Ownership.Premium, reconcile(true, true, false))
        assertEquals(Ownership.Unknown, reconcile(true, false, false))
        assertEquals(Ownership.Pending, reconcile(false, false, true))
        assertEquals(Ownership.Free, reconcile(false, false, false))
    }
}
