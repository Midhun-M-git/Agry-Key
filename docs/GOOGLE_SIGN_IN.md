# Android Google sign-in

Crop planning, planted-crop advice and prices work without an account. A phone sign-in is still available to recover an existing farm. Google login and linking are disabled until a client ID is configured.

## Enable Google for the GitHub APK

1. Create a project in [Google Cloud](https://console.cloud.google.com/projectcreate). Open [Google Auth Platform](https://console.cloud.google.com/auth/overview), configure branding, the support email, audience, privacy details and test accounts. Use only identity scopes. No Gmail, Drive or paid model access is needed.
2. In the same project create an Android OAuth client for package `com.example.agrikey` and signing certificate SHA-1 `44:AD:66:57:A4:8B:93:ED:57:FB:F0:14:04:24:FA:78:E0:EC:57:16`. Check this against the actual download with `apksigner verify --print-certs agrikey-latest.apk`. Register separate Android clients for other package and certificate combinations, including Play App Signing if applicable.
3. Create a **Web application** OAuth client in that project. On Render set `GOOGLE_WEB_CLIENT_ID` to its public client ID ending in `.apps.googleusercontent.com`. Save and restart the API after applying the Alembic migration. Keep client secrets out of the app, chat and repository. The Android app fetches the public ID at startup, so this needs no new build.
4. Open [the public configuration](https://agry-key.onrender.com/api/v1/auth/google/config). With the variable set, expect `enabled` to be true and `client_id` to match the Web client. Restart the app on a Google Play services device. Check consent, cancellation, account switching, sign-out and re-entry with test users. Complete Google's publishing requirements before opening access beyond testers.

## Keep existing farms

Open a saved farm by phone and choose **Settings → Link this farm to Google** before using Google on the welcome screen. First sign-in with an unlinked Google account creates a separate farmer account. The API verifies Google ID tokens and uses the verified subject. It never merges accounts by email or replaces an existing link. Returning sign-in depends on the device, an earlier user choice and Google availability. Explicit logout clears the local automatic return choice.

An empty client ID disables new Google sign-ins. Preserve the database and restore access for Google-only farmers before disabling or rolling back. The migration refuses to remove existing Google links.

See [Android Credential Manager](https://developer.android.com/identity/sign-in/credential-manager-siwg), [Flutter Android configuration](https://pub.dev/packages/google_sign_in_android), [server verification](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token) and [Google button assets](https://developers.google.com/identity/branding-guidelines).
