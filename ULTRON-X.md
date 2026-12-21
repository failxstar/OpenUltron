# ULTRON X · Windows local edition

Double-click **ULTRON X** on the Windows desktop or run **`D:\ULTRON-X\Start ULTRON X.cmd`**. The Windows app uses Qt, a system tray icon, and OpenUltron's animated floating orb. The existing dashboard renders inside the app with Qt WebEngine. No separate browser window is required.

At sign-in, Windows runs `localx\desktop.py --tray` through the current user's Startup shortcut. When the app is hidden or minimized and the orb says **Listening**, say **“Open Ultron”** and pause. This fixed phrase opens the window only. The background listener processes short speech segments in memory with local Whisper. Anyone nearby can wake the window, even with the chat voice filter enabled. The listener pauses when the dashboard opens. Click the orb to open, drag to move, or right-click the orb or tray icon to disable listening, hide the orb or **Quit ULTRON X**. Disabling background listening persists across launches. Remove only `ULTRON X.lnk` from `shell:startup` to disable sign-in startup.

Closing the window hides it and preserves the current conversation. Esc stops foreground activity. Quit from the tray to end the process and clear session permissions. If the orb says **Mic error**, check Windows Settings → Privacy & security → Microphone → Let desktop apps access your microphone, then toggle the tray listener off and back on.

Both launchers in this copy start the local edition. The upstream launcher normally starts a different stack with online speech and potentially a cloud router. The upstream source remains in Git, at [OpenUltron commit 997ff41](https://github.com/codeWithNitish01/OpenUltron/tree/997ff412572217bbee62c4a698f50a8ea821abe8). The local edition adds `localx/` and `frontend/x/`. It reuses the upstream neural orb, procedural Sentinel, voice embeddings and audio effects. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

## Try it

1. **Assistant:** Ask a question or select **Daily briefing**. Auto uses local Llama 3.2 for general chat and Qwen 2.5 for technical and Tamil requests when both are present. The selector can override it. The first request may take longer as Ollama loads a model.
2. **Voice:** Choose English, Tamil, Tanglish or Auto. Tap the microphone, speak, then pause or tap again. The speaker button enables spoken replies. To use hands-free mode, select **Wake word** and say “Ultron, what time is it?” as one phrase. The current tab must remain visible. This mode transcribes utterances locally to check the prefix; it does not register a system-wide listener. Say a complete phrase when the optional voice filter is enabled.
3. **Memory:** Import selected TXT, Markdown or CSV files (up to 25 at a time, 500 KB each), or save a note. Turn **Memory on** in Assistant. Ask a question containing words from the note. Select a citation to view the matched passage. Search uses keywords. Delete items in Memory. Start a new chat to clear previous messages that quote them.
4. **Routines:** Create a sequence such as Time → System report → Calculator. Click Review or type “Run My morning” using your saved routine's name. To launch apps, first enable them in **Privacy**, then approve each step. Media controls also require confirmation. A preview expires after one minute. Stop cancels outstanding steps; it cannot reverse an action already completed.
5. **Reminders:** Try “Remind me in 10 minutes to stretch” or schedule a one-time or daily reminder in Routines. Reminders appear as an in-app banner while the tab is open. Missed reminders show up on reopening. Dismiss a daily reminder to schedule its next occurrence. A reminder never launches an application on its own.
6. **Read screen:** Choose a window using the browser's share picker. One frame is processed with Windows OCR, then capture stops. Inspect and edit the extracted text before sending. The installed Windows OCR language is English. This is text extraction, not general visual reasoning.
7. **Studio:** Pick a global OpenCode skill, enter a task, and plan locally. Copy the brief, approve launching OpenCode and paste the brief when ready. The launch opens `localx\workspace` and does not send the task. OpenCode uses its own model, services and permissions. The Three.js pavilion is a separate interactive example with orbit, width, finish and GLB export. No Blender integration is included.
8. **Privacy:** Change the voice, wake phrase, answer style, core color, power mode and Sentinel avatar. For optional voice filtering, record three samples within 90 seconds of each other. The app saves an embedding, not the original clips. Delete the voiceprint here to turn filtering off. Voice matching can be fooled and is not authentication.

## Local data and limits

- The desktop host starts its internal service on a random `127.0.0.1` port when first opened. A new random session token is passed to the embedded view. The legacy browser build remains available for development via `localx\app.py` on port 8765. The local assistant never evaluates generated commands.
- `localx\private\assistant.db` contains notes, file copies, reminders and up to 100 recent action names/timestamps. The optional template is `localx\private\voiceid\owner.npy`. These files are **unencrypted**. Keep the directory private. New chat clears the visible conversation; it does not delete saved notes. Appearance and language preferences are scoped to the current dashboard session. Tray settings persist in `localx\private\desktop.ini`.
- `.venv`, package caches, builds, new speech models and the project are on D. Existing Ollama models, Python, Node, OpenCode and the browser retain their current locations. The launcher uses the existing local Ollama service if available. Otherwise it starts the installed Ollama executable with cloud inference disabled and a one-model limit. The UI calls only the two configured local model names. A separately started Ollama server has its own lifecycle.
- Tamil script uses local eSpeak NG. English and Latin-script Tanglish use Windows speech. Accent, code-switching, noisy audio and model accuracy vary. Background wake listening is enabled as requested. Foreground wake phrases, voice enrollment, screen capture and application access are separate opt-ins.
- This local build does not include general Pilot control, automatic browser actions, Gmail, Google Calendar, Telegram, online search/weather, remote access, automatic code execution, or a standalone installer. No external accounts were connected.

## Rebuild and verify

The working installation is already built. These PowerShell commands are for a deliberate rebuild on this machine. They download dependencies if missing. Review new versions before changing pins. The upstream project requires Python below 3.14. Its full `voice` extra includes an sdist-only dependency; this edition uses binary packages and local synthesis instead. The upstream frontend specifies npm 11.19+; the initial build used npm 11.6.2 with its engine check overridden only for the install and lifecycle scripts disabled.

```powershell
Set-Location D:\ULTRON-X
uv sync --frozen --no-install-project --no-build --python 3.13 --extra desktop --extra ultron-desktop --extra browser --cache-dir .cache\uv
uv pip install --python .venv\Scripts\python.exe --cache-dir .cache\uv --only-binary :all: -r localx\windows-requirements.txt
.\.venv\Scripts\python.exe -I -B localx\restore_models.py
Set-Location frontend
npm.cmd ci --ignore-scripts --engine-strict=false --no-fund --no-audit --cache D:\ULTRON-X\.cache\npm
Set-Location x
npm.cmd ci --ignore-scripts --no-fund --no-audit --cache D:\ULTRON-X\.cache\npm
Set-Location ..
node node_modules/vite/bin/vite.js build --config x/vite.config.mjs
Set-Location ..
.\.venv\Scripts\python.exe -I -B localx\test_local.py
.\.venv\Scripts\python.exe -I -B localx\test_ui.py
.\.venv\Scripts\python.exe -I -B localx\test_desktop.py
```

The integration tests require Chrome, local Ollama, Qwen 2.5 3B and Windows English speech/OCR. They use temporary records and synthetic speech, mock desktop launches, and save local screenshots under `localx\test-output`. They do not verify real microphone hardware, user voice matches or live app control.

The upstream license and attribution files remain in place. Additional local dependencies include Three.js, Geist, Lucide, [faster-whisper base](https://huggingface.co/Systran/faster-whisper-base), [WeSpeaker](https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM), Windows Runtime and [eSpeak NG](https://github.com/espeak-ng/espeak-ng). Check each license, including eSpeak NG's GPL terms and the model terms, before redistribution.
