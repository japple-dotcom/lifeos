#!/usr/bin/env bash
# Builds the Life OS phone app with the Android SDK's own tools (no Gradle, nothing downloaded):
#   aapt2 (manifest + icon) -> javac -> d8 -> zip -> zipalign  =>  <out>/LifeOS-Helper-unsigned.apk
# The release publishes it unsigned; each household's Life OS signs it with its own key (lifeos/apksign.py).
# Needs ANDROID_HOME (or ANDROID_SDK_ROOT) with platforms;android-34 and build-tools;34.0.0, and a JDK 17.
#   android/build.sh [out-folder]
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$here")"
sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:?Set ANDROID_HOME to the Android SDK}}"
platform="${ANDROID_PLATFORM:-android-34}"
tools="$sdk/build-tools/${ANDROID_BUILD_TOOLS:-34.0.0}"
jar="$sdk/platforms/$platform/android.jar"
out="${1:-$here/build}"
mkdir -p "$out" && out="$(cd "$out" && pwd)"

version="$(python3 -c 'import re,sys; print(re.search(r"__version__ = \"([^\"]+)\"", open(sys.argv[1]).read()).group(1))' "$root/lifeos/__init__.py")"
IFS=. read -r major minor patch <<< "$version"
code=$((major * 10000 + minor * 100 + patch))   # 0.25.0 -> 2500: always rises with Life OS, so updates install over

rm -rf "$out/work"
mkdir -p "$out/work/gen/uk/lifeos/helper" "$out/work/classes" "$out/work/dex"
cat > "$out/work/gen/uk/lifeos/helper/BuildInfo.java" <<JAVA
package uk.lifeos.helper;

final class BuildInfo {
    private BuildInfo() {}
    static final String VERSION = "$version";
}
JAVA

"$tools/aapt2" compile --dir "$here/res" -o "$out/work/res.zip"
"$tools/aapt2" link -I "$jar" --manifest "$here/AndroidManifest.xml" -o "$out/work/base.apk" "$out/work/res.zip" \
  --min-sdk-version 26 --target-sdk-version 34 --version-code "$code" --version-name "$version"

# Java 8 bytecode: java.* from the JDK (android.jar's stubs have no LambdaMetafactory), android.* from android.jar;
# d8 then turns the lambdas into plain classes
find "$here/src" "$out/work/gen" -name '*.java' > "$out/work/sources.txt"
javac --release 8 -Xlint:-options -encoding UTF-8 -classpath "$jar" \
  -d "$out/work/classes" @"$out/work/sources.txt"
mapfile -t classes < <(find "$out/work/classes" -name '*.class')
"$tools/d8" --release --min-api 26 --lib "$jar" --output "$out/work/dex" "${classes[@]}"

cp "$out/work/base.apk" "$out/work/unaligned.apk"
(cd "$out/work/dex" && zip -q -X "$out/work/unaligned.apk" classes.dex)
"$tools/zipalign" -f -p 4 "$out/work/unaligned.apk" "$out/LifeOS-Helper-unsigned.apk"
"$tools/zipalign" -c -p 4 "$out/LifeOS-Helper-unsigned.apk"
echo "Built $out/LifeOS-Helper-unsigned.apk (version $version, code $code)"
