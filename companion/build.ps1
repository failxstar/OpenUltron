$ErrorActionPreference = 'Stop'
$jdk = if ($env:JAVA_HOME -and (Test-Path "$env:JAVA_HOME\bin\jar.exe")) { $env:JAVA_HOME } else {
    (Get-ChildItem "$env:ProgramFiles\Java\jdk-*\bin\jar.exe" | Sort-Object FullName -Descending | Select-Object -First 1).Directory.Parent.FullName
}
if (!$jdk) { throw 'JDK 17+ required' }
$env:JAVA_HOME = $jdk
$env:Path = "$jdk\bin;$env:Path"
$sdk = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { "$env:LOCALAPPDATA\Android\Sdk" }
$tools = "$sdk\build-tools\36.1.0"
$platform = "$sdk\platforms\android-35\android.jar"
$out = "$PSScriptRoot\..\.cache\companion"
$core = "$PSScriptRoot\..\.cache\zxing-core-3.5.3.jar"
$signer = "$env:USERPROFILE\.android\debug.keystore"
if (!(Test-Path $signer)) { throw 'Android SDK debug keystore required' }
New-Item -Type Directory -Force "$out\classes","$out\dex" | Out-Null
if (!(Test-Path $core)) {
    Invoke-WebRequest 'https://repo.maven.apache.org/maven2/com/google/zxing/core/3.5.3/core-3.5.3.jar' -OutFile $core
}
if ((Get-FileHash $core).Hash -ne '8D8064C1636FDAEF7189DD9055C7D59950A8940A12F2293956446EC3C109FD82') { throw 'Unexpected ZXing artifact' }
function Run($exe) {
    & $exe @args
    if ($LASTEXITCODE) { throw "$exe exited with $LASTEXITCODE" }
}
Run javac -encoding UTF-8 --release 8 -classpath "$platform;$core" -d "$out\classes" "$PSScriptRoot\Link.java"
Run jar cf "$out\app.jar" -C "$out\classes" .
Run "$tools\d8.bat" --min-api 26 --lib $platform --output "$out\dex" "$out\app.jar" $core
Run "$tools\aapt.exe" package -f -M "$PSScriptRoot\AndroidManifest.xml" -S "$PSScriptRoot\res" -I $platform -F "$out\raw.apk"
Run jar uf "$out\raw.apk" -C "$out\dex" classes.dex
Run "$tools\zipalign.exe" -f 4 "$out\raw.apk" "$out\aligned.apk"
$apk = "$out\OpenUltron-Link-debug.apk"
Run "$tools\apksigner.bat" sign --ks $signer --ks-pass pass:android --ks-key-alias androiddebugkey --out $apk "$out\aligned.apk"
Run "$tools\apksigner.bat" verify --verbose $apk
Write-Output $apk
