#!/usr/bin/env bash
# Builds the Flex test APK without Gradle and puts it where the website serves it.
# Needs JAVA_HOME (JDK 17+) and ANDROID_HOME (platform android-34, build-tools 34.0.0).
set -euo pipefail
cd "$(dirname "$0")"
: "${JAVA_HOME:?set JAVA_HOME}" "${ANDROID_HOME:?set ANDROID_HOME}"

tools="$ANDROID_HOME/build-tools/34.0.0"
jar="$ANDROID_HOME/platforms/android-34/android.jar"
java="$JAVA_HOME/bin"
# Keep this key: Android only installs an update signed with the same one.
keystore="${RAGRA_KEYSTORE:-$HOME/.ragra-android/test.keystore}"
out=build
apk=../../ragra/web/static/ragra-flex.apk

rm -rf "$out"
mkdir -p "$out/res/drawable" "$out/classes" "$out/dex"
cp ../../ragra/web/static/icons/icon-192.png "$out/res/drawable/icon.png"

"$tools/aapt2" compile --dir "$out/res" -o "$out/res.zip"
"$tools/aapt2" link -I "$jar" --manifest AndroidManifest.xml -o "$out/unaligned.apk" "$out/res.zip"
"$java/javac" --release 11 -classpath "$jar" -d "$out/classes" src/pk/ragra/flex/*.java
"$java/java" -cp "$tools/lib/d8.jar" com.android.tools.r8.D8 --min-api 26 --lib "$jar" \
  --output "$out/dex" $(find "$out/classes" -name '*.class')
(cd "$out/dex" && "$java/jar" uf ../unaligned.apk classes.dex)
"$tools/zipalign" -f 4 "$out/unaligned.apk" "$out/aligned.apk"

if [ ! -f "$keystore" ]; then
  mkdir -p "$(dirname "$keystore")"
  "$java/keytool" -genkeypair -keystore "$keystore" -storepass android -keypass android \
    -alias ragra -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Ragra Test"
fi
"$java/java" -jar "$tools/lib/apksigner.jar" sign --ks "$keystore" --ks-pass pass:android --out "$apk" "$out/aligned.apk"
rm -f "$apk.idsig"
echo "Built $apk"
