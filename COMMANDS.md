# Morphe Google Photos (MGP) Commands Runbook

Executable command reference for developing, building, releasing, deploying, and debugging **Morphe Google Photos (MGP)**.

---

## 1. Local Building & Compilation

### Build Morphe Patches Bundle
Compiles Kotlin sources, generates DEX bytecode, and outputs `patches-*.mpp` + `patches-list.json`.
```bash
./gradlew :patches:buildAndroid generatePatchesList
```

### Compile Kotlin Only (Fast Verification)
Validates code changes and imports without packaging full DEX.
```bash
./gradlew :patches:compileKotlin
```

### Clean Build Cache
```bash
./gradlew clean
```

---

## 2. Release Management (GitHub CLI)

The experimental workflow runs on pushes to `dev`. To check again without another push, rerun the latest **Photos dev compatibility** run in GitHub Actions. There is no schedule during this trial. Stable releases remain manual.

It compares APKMirror and Uptodown and checks issues before downloading the newest four-part Photos version. An open issue or one closed as not planned blocks that exact version or a matching series such as `8.5` in its title or body. Close a resolved issue as completed to allow a retry.

The workflow tries Uptodown first for downloads, then APKMirror for the same version. It verifies the APK signer, package, version and arm64 support. It adds an experimental target locally, builds with a dev version override and tests every patch. Patch failures open an issue with the run logs. Download and build errors stay in Actions.

Only the MPP goes into a GitHub pre-release. The workflow updates `patches-bundle.json` on `dev` after publication. Test on a device before promoting a version.

### Trigger a Patch Release (`1.0.0` → `1.0.1`)
Automatically cuts a release, generates release notes, and triggers the downstream APK builder.
```bash
gh workflow run release.yml --repo mahfujarr/morphe-google-photos -f release_type=patch
```

### Trigger a Minor Release (`1.0.0` → `1.1.0`)
```bash
gh workflow run release.yml --repo mahfujarr/morphe-google-photos -f release_type=minor
```

### Trigger with Custom Version Tag
```bash
gh workflow run release.yml --repo mahfujarr/morphe-google-photos -f custom_tag=1.1.0
```

### Monitor Release Progress
```bash
gh run list --repo mahfujarr/morphe-google-photos -L 1
gh run watch --repo mahfujarr/morphe-google-photos
```

---

## 3. Patching & Signing Local APKs

### Patch Locally with Morphe CLI
```bash
./gradlew :patches:buildAndroid
java -jar morphe-cli.jar patch -p patches/build/libs/patches-*.mpp -o patched-photos.apk stock-photos.apk
```

---

## 4. Device Deployment & ADB Operations

### Install Patched APK
```bash
adb install -r -d /tmp/GooglePhotos-*-patched.apk
```

### Fix Data Sandbox Ownership (Fix Crash if Restoring Files via Root)
```bash
APP_PKG="app.morphe.android.apps.photos"
APP_UID=$(adb shell pm list packages -U | grep "$APP_PKG" | sed 's/.*uid://')
echo "Setting permissions for UID: $APP_UID"

adb shell "su -c 'chown -R ${APP_UID}:${APP_UID} /data/data/${APP_PKG}/files /data/data/${APP_PKG}/shared_prefs'"
adb shell "su -c 'chmod 771 /data/data/${APP_PKG}/files /data/data/${APP_PKG}/shared_prefs'"
```

### Monitor Photos Crash Logs & Morphe Hooks
```bash
adb logcat -c
adb logcat | grep -E "AndroidRuntime|Morphe|PhotosModelSeeder|Phenotype"
```

---

## 5. Offline AI Models Management (Galaxy S24 / Non-Root)

### Verify Models on Device
```bash
# Check internal app sandbox
adb shell "run-as app.morphe.android.apps.photos ls -la files/datadownload/shared/public/"

# Check persistent media backup directory
adb shell "ls -la /storage/emulated/0/Android/media/app.morphe.android.apps.photos/"
```

### Pre-seed Models Offline via ADB (Alternative to Auto-Downloader)
```bash
# Push zip to persistent media cache
adb push photos_models.zip /storage/emulated/0/Android/media/app.morphe.android.apps.photos/photos_models.zip
```

### Verify Stock App Models & Flags
Inspect `phenotype.xml` inside `extensions/shared/library/src/main/assets/phenotype/` and run `./scripts/verify-bindings.sh` against target stock APKs.

---

## 6. Repository & Security Maintenance

### Check Dependabot Security Alerts
```bash
gh api repos/mahfujarr/morphe-google-photos/dependabot/alerts --jq '.[] | select(.state == "open") | {pkg: .dependency.package.name, severity: .security_advisory.severity, summary: .security_advisory.summary}'
```

### List Open Pull Requests
```bash
gh pr list --repo mahfujarr/morphe-google-photos
```

### Merge a Dependabot PR
```bash
gh pr merge <PR_NUMBER> --repo mahfujarr/morphe-google-photos --squash --delete-branch
```
