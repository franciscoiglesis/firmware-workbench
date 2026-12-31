# Static deployment on nido

Deployment requires separate authorization. Verify the Play developer email, app listing, privacy text and release certificate before publishing.

1. Save the active Caddyfile, mounts and existing domain-root app-ads.txt. Record status and body hashes for representative unrelated routes. Mount the versioned website/public directory at /srv/firmware-workbench read-only in Caddy. Mount fwbench.caddy read-only and import it inside the existing francisco-iglesis.click block before any catch-all handler.
2. Copy the exact publisher line from AdMob to the existing domain-root app-ads.txt once. Preserve other lines. If the root has no static handler, mount the merged file read-only as /srv/ads/app-ads.txt and add a sibling exact handler for /app-ads.txt with root /srv/ads and file_server. Never use a sample publisher ID.
3. Run caddy validate --config /etc/caddy/Caddyfile inside the container before reload. Use caddy reload --config /etc/caddy/Caddyfile. Check each HTTPS path, the inspection download, the plain text publisher entries and the recorded unrelated routes. Configure the Play website field and request AdMob verification.
4. Roll back by restoring the saved file, mounts and publisher entries, validating and reloading again. Recheck the baseline hashes. Rehearse in staging before the live change.
