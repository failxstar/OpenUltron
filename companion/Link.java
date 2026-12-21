package local.openultron.companion;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.hardware.Camera;
import android.os.*;
import android.speech.*;
import android.text.InputType;
import android.view.*;
import android.widget.*;
import com.google.zxing.*;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.io.*;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;

/** Session-only Android client. No redirects, file storage, analytics, or automatic submissions. */
public final class Link extends Activity {
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final String conversation = UUID.randomUUID().toString();
    private final JSONArray history = new JSONArray();
    private LinearLayout layout;
    private EditText host, key, question;
    private TextView status, answer;
    private CheckBox offline;
    private Button send, connect;
    private Camera camera;
    private SurfaceView preview;
    private SpeechRecognizer speech;
    private String address, token;
    private int generation;
    private boolean decoding;

    private TextView label(String text) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextSize(17);
        view.setPadding(8, 16, 8, 16);
        layout.addView(view);
        return view;
    }

    private EditText input(String hint) {
        EditText box = new EditText(this);
        box.setHint(hint);
        box.setSingleLine();
        box.setSaveEnabled(false);
        box.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        layout.addView(box);
        return box;
    }

    private Button button(String text, Runnable action) {
        Button button = new Button(this);
        button.setText(text);
        button.setOnClickListener(v -> action.run());
        layout.addView(button);
        return button;
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        ScrollView scroll = new ScrollView(this);
        layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setBackgroundColor(Color.rgb(11, 10, 13));
        layout.setPadding(40, 80, 40, 90);
        scroll.addView(layout);
        setContentView(scroll);
        TextView title = label("●   OPENULTRON  /  LINK");
        title.setTextColor(Color.rgb(255, 66, 66));
        title.setTextSize(22);
        label("Pair for this session. Verify the PC address before connecting.");
        host = input("https://your-pc.tailnet.ts.net");
        key = input("Pairing key");
        key.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        button("Scan PC pairing QR", () -> permission(android.Manifest.permission.CAMERA, 1));
        connect = button("Connect", () -> request(true));
        status = label("Disconnected");
        offline = new CheckBox(this);
        offline.setChecked(true);
        offline.setText("Local only on PC");
        offline.setOnCheckedChangeListener((v, on) -> clearTurns());
        layout.addView(offline);
        question = input("Message for Ultron");
        button("Dictate on device", () -> permission(android.Manifest.permission.RECORD_AUDIO, 2));
        send = button("Send", () -> request(false));
        send.setEnabled(false);
        answer = label("");
        button("Disconnect and clear", () -> {
            clearTurns();
            address = token = null;
            host.setText(""); key.setText(""); question.setText("");
            status.setText("Disconnected"); send.setEnabled(false);
        });
    }

    private void clearTurns() {
        generation++;
        while (history.length() > 0) history.remove(0);
        answer.setText("");
        send.setEnabled(token != null);
        connect.setEnabled(true);
    }

    private void request(boolean pairing) {
        final String target = host.getText().toString().trim().toLowerCase(Locale.ROOT);
        final String secret = key.getText().toString().trim();
        final String text = question.getText().toString().trim();
        // HTTPS over Tailscale, or this phone's loopback over USB (`adb reverse tcp:8000 tcp:8000`).
        if (!target.matches("(https://[a-z0-9-]+\\.[a-z0-9-]+\\.ts\\.net|http://127\\.0\\.0\\.1:\\d{1,5})") || !secret.matches("[A-Za-z0-9_-]{32}")) {
            status.setText("Check your Tailscale address and pairing key."); return;
        }
        if (!pairing && (!target.equals(address) || !secret.equals(token))) {
            status.setText("Reconnect after editing pairing details."); return;
        }
        if (!pairing && (text.isEmpty() || text.length() > 3000)) {
            status.setText("Enter up to 3000 characters."); return;
        }
        if (pairing) { address = token = null; clearTurns(); }
        final int id = ++generation;
        final boolean local = offline.isChecked();
        final String turns = history.toString();
        connect.setEnabled(false); send.setEnabled(false); status.setText("Contacting PC…");
        worker.execute(() -> {
            HttpURLConnection c = null;
            try {
                c = (HttpURLConnection)new URL(target + "/v1/ultron/" + (pairing ? "phone" : "reply")).openConnection();
                c.setInstanceFollowRedirects(false);
                c.setConnectTimeout(7000); c.setReadTimeout(120000);
                c.setRequestProperty("X-Ultron-Phone", secret);
                c.setUseCaches(false);
                if (!pairing) {
                    JSONArray messages = new JSONArray(turns).put(new JSONObject().put("role","user").put("content",text));
                    JSONObject body = new JSONObject().put("messages",messages).put("local_only",local)
                        .put("conversation_id",conversation + (local ? ".local" : ".online"));
                    c.setDoOutput(true);
                    c.setRequestProperty("Content-Type", "application/json");
                    try (OutputStream out = c.getOutputStream()) { out.write(body.toString().getBytes(StandardCharsets.UTF_8)); }
                }
                if (c.getResponseCode() != 200) throw new IOException("HTTP " + c.getResponseCode());
                ByteArrayOutputStream data = new ByteArrayOutputStream();
                try (InputStream in = c.getInputStream()) {
                    byte[] block = new byte[4096];
                    for (int n; (n = in.read(block)) != -1;) {
                        if (data.size()+n > 262144) throw new IOException();
                        data.write(block,0,n);
                    }
                }
                JSONObject response = new JSONObject(data.toString("UTF-8"));
                if (pairing && !response.getBoolean("paired")) throw new IOException();
                String reply = pairing ? "" : response.getString("text");
                runOnUiThread(() -> {
                    if (generation != id) return;
                    address = target; token = secret;
                    status.setText("Connected · " + target);
                    if (!pairing) {
                        history.put(turn("user", text)).put(turn("assistant", reply));
                        while (history.length() > 8) history.remove(0);
                        answer.setText(reply);
                        if (text.equals(question.getText().toString().trim())) question.setText("");
                    }
                    send.setEnabled(true); connect.setEnabled(true);
                });
            } catch (Exception e) {
                android.util.Log.w("OpenUltronLink", "request failed: " + e, e);
                runOnUiThread(() -> {
                    if (generation != id) return;
                    status.setText("Check Tailscale and pairing. Verify any action on PC before retrying.");
                    connect.setEnabled(true); send.setEnabled(token != null);
                });
            } finally { if (c != null) c.disconnect(); }
        });
    }

    private JSONObject turn(String role, String text) {
        Map<String,String> map = new HashMap<>();
        map.put("role", role); map.put("content", text);
        return new JSONObject(map);
    }

    private void permission(String name, int action) {
        if (checkSelfPermission(name) != PackageManager.PERMISSION_GRANTED) requestPermissions(new String[]{name},action);
        else if (action == 1) scan(); else dictate();
    }
    @Override public void onRequestPermissionsResult(int id, String[] permissions, int[] grants) {
        super.onRequestPermissionsResult(id, permissions, grants);
        if (grants.length == 0 || grants[0] != PackageManager.PERMISSION_GRANTED) status.setText("Permission denied. Use manual input.");
        else if (id == 1) scan(); else dictate();
    }

    private void scan() {
        if (camera != null) { stopCamera(); return; }
        preview = new SurfaceView(this);
        preview.setOnClickListener(v -> stopCamera());
        preview.getHolder().addCallback(new SurfaceHolder.Callback() {
            public void surfaceChanged(SurfaceHolder h,int f,int w,int height) {}
            public void surfaceDestroyed(SurfaceHolder h) { releaseCamera(); }
            public void surfaceCreated(SurfaceHolder h) {
                try {
                    camera = Camera.open();
                    camera.setDisplayOrientation(getResources().getConfiguration().orientation == 1 ? 90 : 0);
                    Camera.Parameters p = camera.getParameters();
                    if (p.getSupportedFocusModes().contains("continuous-picture")) {
                        p.setFocusMode("continuous-picture"); camera.setParameters(p);
                    }
                    camera.setPreviewDisplay(h);
                    camera.setPreviewCallback((frame, source) -> {
                        if (decoding || frame == null || source != camera) return;
                        decoding = true;
                        Camera.Size size = source.getParameters().getPreviewSize();
                        worker.execute(() -> {
                            String raw = "";
                            try {
                                LuminanceSource lum = new PlanarYUVLuminanceSource(frame,size.width,size.height,0,0,size.width,size.height,false);
                                raw = new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(lum))).getText();
                            } catch (Exception ignored) {}
                            final String result = raw;
                            runOnUiThread(() -> {
                                decoding = false;
                                if (source != camera || result.isEmpty()) return;
                                stopCamera();
                                try {
                                    JSONObject qr = new JSONObject(result);
                                    host.setText(qr.getString("address")); key.setText(qr.getString("key"));
                                    status.setText("Verify the PC address, then tap Connect.");
                                } catch (JSONException e) { status.setText("Invalid QR code."); }
                            });
                        });
                    });
                    camera.startPreview();
                } catch (Exception e) { stopCamera(); status.setText("Camera unavailable. Pair manually."); }
            }
        });
        layout.addView(preview, 2, new LinearLayout.LayoutParams(-1, getResources().getDisplayMetrics().heightPixels/3));
        status.setText("Point at the PC code. Tap preview to stop.");
    }

    private void releaseCamera() {
        if (camera != null) { camera.setPreviewCallback(null); camera.release(); camera = null; }
    }
    private void stopCamera() {
        releaseCamera();
        if (preview != null) { layout.removeView(preview); preview = null; }
    }

    private void dictate() {
        if (Build.VERSION.SDK_INT < 31 || !SpeechRecognizer.isOnDeviceRecognitionAvailable(this)) {
            status.setText("On-device dictation unavailable. Use typed messages."); return;
        }
        if (speech != null) speech.destroy();
        speech = SpeechRecognizer.createOnDeviceSpeechRecognizer(this);
        speech.setRecognitionListener(new RecognitionListener() {
            public void onReadyForSpeech(Bundle b) { status.setText("Listening locally…"); }
            public void onResults(Bundle b) {
                ArrayList<String> lines = b.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                if (lines != null && !lines.isEmpty()) question.setText(lines.get(0));
                status.setText("Review the text before sending.");
            }
            public void onError(int code) { status.setText("Dictation failed. Check offline language packs."); }
            public void onBeginningOfSpeech() {}
            public void onRmsChanged(float rms) {}
            public void onBufferReceived(byte[] data) {}
            public void onEndOfSpeech() {}
            public void onPartialResults(Bundle b) {}
            public void onEvent(int type, Bundle b) {}
        });
        speech.startListening(new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM));
    }

    @Override protected void onPause() {
        stopCamera();
        if (speech != null) { speech.destroy(); speech = null; }
        super.onPause();
    }
    @Override protected void onDestroy() {
        generation++; worker.shutdownNow(); super.onDestroy();
    }
}
