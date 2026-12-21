# OpenUltron desktop and Link

The installed desktop uses the original HUD, tray and floating orb. Open **Settings → Brain → Local only** before working with private material. Wait for the switch to finish. Use the owner HUD for enrollment, vocabulary, phone pairing and light control.

## Try these

| Request | What happens |
| --- | --- |
| `Run diagnostics` | Checks Ollama's installed models, recent microphone telemetry, power and the OpenUltron working tree. Reports failed checks individually. |
| `Mani enna?` or `இப்போது மணி என்ன?` | Answers the time without a cloud request. |
| `Read screen text` | In Local only, captures all monitors once and reads visible text with installed Windows OCR languages. |
| `What's on my screen?` | Sends a screenshot to the vision model with OCR text: Nemotron Super VL when online, the local vision model in Local only. |
| `Find errors on my screen` | Filters OCR results for common error and warning words. |
| `Search my library for flywheel` | In Local only, searches approved documents and shows source excerpts. |
| `Ask my library what drives the piston?` | Sends only the question and up to four matching excerpts to local Qwen, then shows the excerpts for verification. |
| `Check my library code` | Checks Python syntax and mutable defaults without running files. |
| `Create a 3D single cylinder engine` | Builds an interactive Three.js slider-crank. Try Run, Step 15°, speed, Wireframe and Reset. This illustrates kinematics; it does not simulate combustion or stresses. |

The library is `%USERPROFILE%\.openjarvis\Library`. Copy only approved files directly into this folder. Search reads up to 80 files, 6 MB each, approximately 2 million characters total, and up to 40 pages per text PDF. Supported text includes TXT, Markdown, CSV, reStructuredText, Python, Java, JavaScript and TypeScript. PNG/JPEG images use Windows OCR. Code checks read up to 20 Python files of at most 500 KB. Search creates an in-memory SQLite full-text index per request. Removing a file excludes it from the next search. These tools do not train a generative model on your files.

OCR may miss or expose sensitive text. Close sensitive windows before capture. Local replies may be spoken aloud or visible in the current session. Check excerpts before relying on generated answers.

## Personalization

Under **Settings → Your voice**, enter names in the Whisper vocabulary, then add one example per line:

```text
time: mani sollu
battery: charge evlo
ready: listening ah
```

Save to fit the local phrase classifier. Only these three informational intents are eligible. Clear both fields and save to return to defaults. The text lives in `%USERPROFILE%\.openjarvis\speech-profile.json`. Voice enrollment is separate: it stores a speaker embedding. Speaker matching is a convenience filter and short or unclear speech can be hard to judge. Keep Owner lock on.

Speech recognition auto-detects the language. When it hears uncertain non-English speech, it retries once in Tamil only if that result matches a known status question, so English commands are unaffected.

A more accurate speech model is installed at `%USERPROFILE%\.openjarvis\models\faster-whisper-small`. Set `ULTRON_DESKTOP_STT` to that path and restart the desktop to use it. On CPU it measured about 4.2 s per command versus 1.7–2.8 s for the default model, but it recognized Tamil more cleanly. The default stays fast. Both models stay offline after installation.

**Vision mode** starts the camera. Hand landmarks, motion and object labels run on the device. A question in Vision mode, including a held pointing finger, attaches a still frame; in a cloud mode this can go to a cloud vision provider. Select Local only first for private camera questions. Exit Vision to release the camera. Turning gestures off leaves the camera preview active.

* Hold an open palm or thumbs down to interrupt a reply. An interruption cannot undo an action already performed.
* Point up while idle to ask what is in view. Pinch and hold for 2× zoom; repeat to restore.
* Swipe an open hand while idle to cycle object labels. A fist pauses tracking. Thumbs up shows an acknowledgment only.
* **Teach stop** learns one additional interruption pose from 15 stable frames. **Forget stop**, disabling gestures or exiting Vision discards it. No pose is allowed to authorize an action.

## Phone

`companion\OpenUltron-Link-debug.apk` is a locally signed Android test build. It requires Android 8+; on-device dictation requires Android 12+ and a compatible installed recognizer. The companion uses manual or QR pairing, typed messages and optional dictation. It starts with Local only selected. Pairing details and the recent conversation stay in the app's memory for the session. Rotation or closing the activity can clear them. The app needs the PC online.

Tested on an OPPO CPH2599 running Android 16 over USB: pairing with the key, a live Ultron reply, session clearing, camera preview and on-device dictation availability. The QR decode itself still needs a physical scan of the PC screen.

1. Install Tailscale on the PC and Android device and connect both to the same private network. Enable HTTPS for that network if needed.
2. On the PC, choose **Settings → Phone → Pair my phone**. Configure Tailscale Serve using the displayed port (normally `tailscale serve --bg 8000`). Keep the QR and key private. Do not enable public access.
   If the phone uses a custom Private DNS resolver, Tailscale MagicDNS names may not resolve; set Private DNS to Automatic while using the tailnet.
3. Open Link, scan the code or enter the address and key manually, verify the address, then tap **Connect**. Review dictated text before sending.
4. Use **Disconnect and clear** to clear the phone session. **Unpair all phones** on the PC revokes the key.

For USB debugging without Tailscale, run `adb reverse tcp:8000 tcp:8000` and use `http://127.0.0.1:8000` as the address. Cleartext is permitted to the phone's own loopback only; every other address stays HTTPS-only.

Rebuild with `.\companion\build.ps1` from PowerShell using JDK 17+, Android platform 35, build tools 36.1.0, and an existing Android debug keystore. The build uses ZXing Core 3.5.3 (Apache-2.0) and verifies its SHA-256. The rebuilt APK is under `.cache\companion`.

## Optional Home Assistant

Home Assistant must be available on loopback. Place a minimal allowlist in `%USERPROFILE%\.openjarvis\devices.json`:

```json
{
  "url": "http://127.0.0.1:8123",
  "entities": {"desk": "light.desk", "rover": "vacuum.rover", "office": "sensor.office_temperature"}
}
```

Provide `HOME_ASSISTANT_TOKEN` through the desktop process environment. Keep secrets out of chat, source files and the allowlist. Restart OpenUltron. In Local only, try `List my devices`, `Device status rover`, or `Turn on light desk`. Only approved lights can change, and OpenUltron checks the reported state after the request. Sensors and robot vacuums are read-only. No devices are configured by default.

## Recovery and dependencies

The desktop checks the standard local Ollama port on startup and once per minute. It can restart the installed Ollama executable with cloud features disabled. Set `ULTRON_AUTO_OLLAMA=0` to opt out. For NVIDIA, keep `NVIDIA_API_KEY` and optional `NVIDIA_API_KEY_2` in local configuration. Chat and vision rotate eligible keys and skip a rejected or rate-limited key for five minutes. A custom provider URL must use its own provider configuration.

The tracker packages `@mediapipe/tasks-vision` with its LICENSE and NOTICE, plus Google MediaPipe model assets:

* [Gesture Recognizer, float16 v1](https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/1/gesture_recognizer.task)
* [EfficientDet Lite0, int8 v1](https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/int8/1/efficientdet_lite0.tflite)

The HUD build copies these assets into the local server. `examples\engine.html` uses the neighboring `assets\three.min.js` (Three.js, MIT). Keep both files together.
