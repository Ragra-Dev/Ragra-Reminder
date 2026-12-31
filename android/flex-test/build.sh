#!/usr/bin/env bash
# Builds the Ragra Android app without Gradle: build/ragra.apk.
# Needs JAVA_HOME (JDK 17+) and ANDROID_HOME (platform android-34, build-tools 34.0.0).
#   ./build.sh            the real app
#   ./build.sh --publish  the same, and puts it where the website serves it
#   RAGRA_URL=http://localhost:9008 FLEX_URL=http://localhost:9009 ./build.sh   a test build for the emulator
set -euo pipefail
cd "$(dirname "$0")"
: "${JAVA_HOME:?set JAVA_HOME}" "${ANDROID_HOME:?set ANDROID_HOME}"

tools="$ANDROID_HOME/build-tools/34.0.0"
jar="$ANDROID_HOME/platforms/android-34/android.jar"
java="$JAVA_HOME/bin"
# Keep this key: Android only installs an update signed with the same one, and
# ragra/web/app.py lists its fingerprint in /.well-known/assetlinks.json.
keystore="${RAGRA_KEYSTORE:-$HOME/.ragra-android/test.keystore}"
libs="$HOME/.ragra-android/libs"
out=build
test_build=
[ -n "${RAGRA_URL:-}${FLEX_URL:-}" ] && test_build=1
if [ -n "$test_build" ] && [ "${1:-}" = --publish ]; then echo "A test build is never published"; exit 1; fi

# Google's androidx.browser (opens the site full screen) and what it needs.
google=https://dl.google.com/android/maven2/androidx
mkdir -p "$libs"
while read -r sum url; do
  file="$libs/$(basename "$url")"
  [ -f "$file" ] || curl -sfL -o "$file" "$url"
  echo "$sum  $file" | sha256sum -c --quiet -
done <<LIBS
e1906f84512f1ea5e4c926dbb915789ad8f7494fa4ee9ad245163f76185cecda $google/browser/browser/1.4.0/browser-1.4.0.aar
76c7cfbe596fe3c09a6983bf1c89e889299c08ac9a3b52ce5182a088d056647e $google/core/core/1.1.0/core-1.1.0.aar
632a0e5407461de774409352940e292a291037724207a787820c77daf7d33b72 $google/collection/collection/1.1.0/collection-1.1.0.jar
9029262bddce116e6d02be499e4afdba21f24c239087b76b3b57d7e98b490a36 $google/annotation/annotation/1.2.0/annotation-1.2.0.jar
5595a40e278a7b39fa78a09490e3d7f3faa95c7b01447148bd38b5ade0605c35 $google/concurrent/concurrent-futures/1.0.0/concurrent-futures-1.0.0.jar
e4ad7607e5c0477c6f890ef26a49cb8d1bb4dffb650bab4502afee64644e3069 https://repo1.maven.org/maven2/com/google/guava/listenablefuture/1.0/listenablefuture-1.0.jar
830d2ced15316b394241d323c221260abf61e383b80ab68a6b465a565e24fbbd https://dl.google.com/android/maven2/com/google/androidbrowserhelper/androidbrowserhelper/2.5.0/androidbrowserhelper-2.5.0.aar
LIBS

rm -rf "$out"
mkdir -p "$out/res/drawable-xxxhdpi" "$out/classes" "$out/dex" "$out/libs" "$out/src"
cp -r res/. "$out/res/"
cp ../../ragra/web/static/icons/icon-192.png "$out/res/drawable-xxxhdpi/icon.png"
cp ../../ragra/web/static/icons/icon-maskable-512.png "$out/res/drawable-xxxhdpi/icon_full.png"
cp ../../ragra/web/static/icons/badge-96.png "$out/res/drawable-xxxhdpi/alert.png"
cp -r src/. "$out/src/"
cp AndroidManifest.xml "$out/"
cp "$libs"/*.jar "$out/libs/"
for aar in "$libs"/*.aar; do
  (cd "$out/libs" && "$java/jar" xf "$(cygpath -m "$aar" 2>/dev/null || echo "$aar")" classes.jar && mv classes.jar "$(basename "$aar" .aar).jar")
done
if [ -n "$test_build" ]; then
  flex="${FLEX_URL:-https://flexstudent.nu.edu.pk}"
  sed -i -e "s#https://ragraa.vercel.app#${RAGRA_URL:-https://ragraa.vercel.app}#" \
    -e "s#\"https://\" + HOST#\"${flex%%://*}://\" + HOST#g" "$out/src/pk/ragra/flex/Flex.java"
  # Host without the port decides what the sign-in screen may show; addresses keep the port.
  authority="${flex#*://}"
  sed -i -e "s#://\" + HOST + \"#://$authority\" + \"#g" -e "s#HOST = \"[^\"]*\"#HOST = \"${authority%%:*}\"#" "$out/src/pk/ragra/flex/Flex.java"
  sed -i "s#\"https\".equals(url.getScheme())#\"${flex%%://*}\".equals(url.getScheme())#" "$out/src/pk/ragra/flex/FlexActivity.java"
  sed -i 's#usesCleartextTraffic="false"#usesCleartextTraffic="true"#' "$out/AndroidManifest.xml"
fi

"$tools/aapt2" compile --dir "$out/res" -o "$out/res.zip"
"$tools/aapt2" link -I "$jar" --manifest "$out/AndroidManifest.xml" --java "$out/gen" -o "$out/unaligned.apk" "$out/res.zip"
"$java/javac" --release 11 -classpath "$jar;$(ls "$out"/libs/*.jar | paste -sd';')" -d "$out/classes" "$out"/src/pk/ragra/flex/*.java "$out"/gen/pk/ragra/flex/R.java
# R8 keeps only the few library classes the app uses.
cat > "$out/keep.txt" <<'KEEP'
-keep class pk.ragra.flex.** { *; }
# Named only in the manifest.
-keep class com.google.androidbrowserhelper.trusted.DelegationService { *; }
-keep class com.google.androidbrowserhelper.trusted.NotificationPermissionRequestActivity { *; }
-keep class androidx.core.content.FileProvider { *; }
-dontobfuscate
-dontwarn **
KEEP
"$java/java" -cp "$tools/lib/d8.jar" com.android.tools.r8.R8 --release --min-api 26 --lib "$jar" \
  --pg-conf "$out/keep.txt" --output "$out/dex" $(find "$out/classes" -name '*.class') "$out"/libs/*.jar
(cd "$out/dex" && "$java/jar" uf ../unaligned.apk classes.dex)
"$tools/zipalign" -f 4 "$out/unaligned.apk" "$out/aligned.apk"

if [ ! -f "$keystore" ]; then
  mkdir -p "$(dirname "$keystore")"
  "$java/keytool" -genkeypair -keystore "$keystore" -storepass android -keypass android \
    -alias ragra -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Ragra Test"
fi
"$java/java" -jar "$tools/lib/apksigner.jar" sign --ks "$keystore" --ks-pass pass:android --out "$out/ragra.apk" "$out/aligned.apk"
rm -f "$out/ragra.apk.idsig"
echo "Built $out/ragra.apk${test_build:+ (test build)}"
if [ "${1:-}" = --publish ]; then
  cp "$out/ragra.apk" ../../ragra/web/static/ragra-flex.apk
  # The website reads this to bust the download's cache and to tell a phone running an
  # older app that there is a newer one. Written only here, so Ragra can never offer an
  # update that has not been published.
  sed -n 's/.*android:versionCode="\([0-9]*\)".*/\1/p' AndroidManifest.xml \
    > ../../ragra/web/static/ragra-flex.version
  echo "Published to the website folder (version $(cat ../../ragra/web/static/ragra-flex.version))"
fi
