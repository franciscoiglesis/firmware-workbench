# Google Play submission

Public developer support email is francisco.iglesis.dev@gmail.com.

Use one Tools listing for io.github.franciscoiglesis.fwbench. The English and Spanish listing files contain the localized fields. Use icon.png and feature.png. The [six original phone captures](../../website/public/screens/) show the English Play debug build in dark mode on Android 15. Review the aspect ratio against current Play requirements and replace the unconfigured billing screen with a licensed test account capture before submission. Confirm all console fields against the signed build before submitting.

## Review access

No login or payment is required. Download [review.fwpack](../../website/public/downloads/review.fwpack) from the [downloads page](https://francisco-iglesis.click/firmware-workbench/downloads/) after deployment. Select Choose file → Open file and inspect four bytes at 0x0002–0x0005 and digest c00e27000565… . The inspection-only protocol intentionally prevents writes. Physical operations require USB Host, an OTG data cable, a supported USB serial adapter and jtag2updi with an ATtiny3217 or ATtiny1616. See [device tests](../../docs/releasing.md#android-release).

## Account and track gates

- Confirm personal identity, address disclosure, production access, merchant, banking and tax information. Reserve both IDs and verify key ownership. Register the Community package for independent installation. Save encrypted backups of the Community key and Play upload key separately. Enable Play App Signing.
- Configure one non-consumable remove_ads purchase with one buy option. Use USD 3.00 and CLP 3,000 and review other localized prices. Configure AdMob, UMP messages and publisher verification on the existing domain. Confirm the developer support email appears on the site and listing.
- Review Ads, advertising ID and Data safety using the merged manifest and [SDK disclosure](https://developers.google.com/admob/android/next-gen/privacy/play-data-disclosure). Check approximate location, interactions, diagnostics, identifiers, purchase handling and current retention/sharing terms. No app login, analytics integration or proprietary server. Review the [policy](../../website/public/privacy/index.html), audience, rating, regional eligibility and in-app purchase declarations. Do not infer an audience rating from the Tools category.
- Record a short demonstration on spare hardware. Show USB attachment and permission, identification, reviewed confirmation, programming, separate verification, then UART traffic. Move to the launcher while monitoring, show the connected-device notification, return and stop. Explain that user-started USB transfers and captures must continue while backgrounded to avoid incomplete writes and missing bytes. Submit the recording for the connectedDevice foreground service declaration. Exclude private captures and notifications.
- On a clean review device run StoreScreens with the storeScreens instrumentation argument set to true. Retrieve home, firmware, programmer, serial, history and settings PNGs from the test app cache. Review every image before upload.
- Begin with internal testing. Exercise UMP accept, reject, offline and privacy changes, small screens, keyboard, network loss, activity recreation, test payments, pending completion, cancellation, refund, restore after reinstall and offline Premium restart. Test both installed editions and separate updates. Repeat hardware tests on the signed APK and a Play-generated installation on 16 KiB devices. Confirm no ads before ownership resolution or during work. Complete closed testing including 12 continuously enrolled testers for 14 days if required. Request production access and wait for approval before launch.
- Verify target API and native compliance at submission, then release globally in supported markets. Monitor Android vitals, purchases, reviews, ad impressions and support for a month. Stage subsequent updates.

## Capture on an unlocked test phone

Use a clean English-language test device without USB peripherals. Keep the display awake during the run. This captures only the Compose root. Check the images for private data and compare them with the release UI before submission. Run from the repository root with ANDROID_SERIAL set to the test device.

```sh
(cd android && ./gradlew assemblePlayDebug assemblePlayDebugAndroidTest)
adb install -r android/build/outputs/apk/play/debug/*.apk
adb install -r android/build/outputs/apk/androidTest/play/debug/*.apk
pkg=io.github.franciscoiglesis.fwbench.dev.debug
adb shell am instrument -w -e storeScreens true -e class io.github.franciscoiglesis.fwbench.StoreScreens "$pkg.test/androidx.test.runner.AndroidJUnitRunner"
mkdir -p build/screens
for screen in home firmware programmer serial history settings; do
  adb exec-out run-as "$pkg" cat "cache/$screen.png" >"build/screens/$screen.png"
done
```
