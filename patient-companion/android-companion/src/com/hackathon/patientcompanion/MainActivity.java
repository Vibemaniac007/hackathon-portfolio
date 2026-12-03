package com.hackathon.patientcompanion;

import android.app.Activity;
import android.content.Intent;
import android.content.ActivityNotFoundException;
import android.content.pm.PackageManager;
import android.Manifest;
import android.net.Uri;
import android.os.Environment;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.graphics.Color;
import android.view.View;
import android.view.TextureView;
import android.util.Base64;
import android.view.WindowManager;
import android.widget.*;
import android.text.InputType;
import org.json.JSONObject;
import javax.net.ssl.*;
import java.io.*;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutorService;

/** Stationary identity demo using organizer-supplied PUDU camera AIDL; no movement commands. */
public final class MainActivity extends Activity {
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private EditText address, fingerprint, token;
    private PuduCamera robotCamera;
    private RobotCamera androidCamera;
    private TextureView androidPreview;
    private ImageView puduPreview;
    private Spinner sourceChoice;
    private CheckBox previewVerified, cameraOwnership, startFirst;
    private EditText rowStride;
    private Spinner cameraChoice;
    private String[] cameraIds = new String[0];
    private TextView cameraStatus;
    private Button startCamera, stopCamera, trayTest;
    private TextView status, result, timer;
    private CheckBox consent;
    private Button recognize, confirm, retry, reset, connect, importPairing, loadDownloads;
    private Uri pendingPairing;
    private String session = "", requestId = "";
    private boolean busy = false, blocked = false, gatewayMode = false;
    private long expires = 0;
    private int generation = 0;
    private final Runnable tick = new Runnable() {
        public void run() {
            long remaining = Math.max(0, (expires - SystemClock.elapsedRealtime()) / 1000);
            if (!requestId.isEmpty()) {
                timer.setText(remaining > 0 ? "Confirm within " + remaining + " seconds" : "Candidate expired. Recognize again.");
                if (remaining == 0) { requestId = ""; expires = 0; result.setText("Expired — identity not confirmed"); }
            }
            buttons(); ui.postDelayed(this, 250);
        }
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE);
        ScrollView scroll = new ScrollView(this);
        LinearLayout layout = new LinearLayout(this); layout.setOrientation(LinearLayout.VERTICAL);
        int pad = (int)(20 * getResources().getDisplayMetrics().density); layout.setPadding(pad,pad,pad,pad);
        scroll.addView(layout); setContentView(scroll);
        TextView title = text(layout, "Patient Companion", 30); title.setTextColor(Color.rgb(0,90,100));
        text(layout, "Version 6.3 • PUDU front, tray and Android cameras", 17);
        text(layout, "Connect both devices to the same private network. Keep the Mac service running. This app does not move the robot or authorize scans.", 15);
        importPairing = button(layout, "Import pairing file — no typing", v -> choosePairingFile());
        loadDownloads = button(layout, "Load from Download folder", v -> loadFromDownloads());
        address = field(layout, "Mac service URL, e.g. https://192.168.1.20:8765", false);
        fingerprint = field(layout, "Server certificate SHA-256 fingerprint", false);
        token = field(layout, "Pairing token from the Mac", true);
        connect = button(layout, "Check connection", v -> call("/health", null, "health"));
        consent = new CheckBox(this); consent.setText("The current volunteer consents to robot-camera preview and recognition"); layout.addView(consent);
        consent.setOnCheckedChangeListener((b, checked) -> { if (!checked) { clearSession(); stopCameras(); } buttons(); });
        androidPreview = new TextureView(this);
        androidCamera = new RobotCamera(this, androidPreview, message -> cameraStatus.setText(message));
        try { cameraIds = androidCamera.ids(); } catch (Exception e) { cameraIds = new String[0]; }
        List<String> sources = new ArrayList<>();
        sources.add("PUDU front camera"); sources.add("PUDU tray 1 (listen only)"); sources.add("PUDU tray 2 (listen only)");
        for (String id : cameraIds) sources.add("Android " + androidCamera.label(id));
        text(layout, "Camera source (" + cameraIds.length + " Android camera" + (cameraIds.length == 1 ? "" : "s") + " found)", 15);
        sourceChoice = new Spinner(this); layout.addView(sourceChoice);
        sourceChoice.setAdapter(new ArrayAdapter<String>(this, android.R.layout.simple_spinner_dropdown_item, sources));
        text(layout, "PUDU pixel format (ignored for Android cameras)", 15);
        cameraChoice = new Spinner(this); layout.addView(cameraChoice);
        cameraChoice.setAdapter(new ArrayAdapter<String>(this, android.R.layout.simple_spinner_dropdown_item,
            new String[]{"Diagnostics only — unknown pixel format", "GRAY8", "RGB888", "BGR888", "RGBA8888", "BGRA8888"}));
        rowStride = field(layout, "Confirmed row stride in bytes (0 = tightly packed)", false);
        rowStride.setInputType(InputType.TYPE_CLASS_NUMBER); rowStride.setText("0");
        cameraOwnership = new CheckBox(this); cameraOwnership.setText("Organizer has released the selected camera for this app; no other app is controlling it"); layout.addView(cameraOwnership);
        cameraOwnership.setOnCheckedChangeListener((b,checked)->{if(!checked){stopCameras();previewVerified.setChecked(false);clearSession();}buttons();});
        cameraStatus = text(layout, "Camera stopped. Start in diagnostics mode, then select the organizer-confirmed format.", 16);
        int previewHeight = (int)(260*getResources().getDisplayMetrics().density);
        puduPreview = new ImageView(this); puduPreview.setScaleType(ImageView.ScaleType.FIT_CENTER);
        layout.addView(puduPreview,new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT,previewHeight));
        layout.addView(androidPreview,new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT,previewHeight));
        androidPreview.setVisibility(View.GONE);
        robotCamera = new PuduCamera(this, puduPreview, message -> cameraStatus.setText(message));
        previewVerified = new CheckBox(this); previewVerified.setText("Live preview is correct: orientation, colors and intended person checked"); layout.addView(previewVerified);
        previewVerified.setOnCheckedChangeListener((b,checked)->{if(!checked)clearSession();buttons();});
        startCamera = button(layout, "Start / restart selected camera", v -> {
            if(!consent.isChecked() || !cameraOwnership.isChecked())return;
            int source=sourceChoice.getSelectedItemPosition();
            stopCameras(); previewVerified.setChecked(false); clearSession();
            boolean android=source>=3;
            androidPreview.setVisibility(android?View.VISIBLE:View.GONE); puduPreview.setVisibility(android?View.GONE:View.VISIBLE);
            if(android){androidCamera.start(cameraIds[source-3]);return;}
            try {
                int stride=Integer.parseInt(rowStride.getText().toString().trim());
                int format=cameraChoice.getSelectedItemPosition();
                if(source==0)robotCamera.start(format,stride,startFirst.isChecked());
                else robotCamera.startTray(source-1,format,stride);
            }catch(NumberFormatException ex){cameraStatus.setText("Enter a valid row stride.");}
        });
        startFirst = new CheckBox(this); startFirst.setText("Alternate order: start camera before registering listener"); layout.addView(startFirst);
        trayTest = button(layout, "Test tray camera (diagnostic, listen only)", v -> {androidCamera.stop();previewVerified.setChecked(false);clearSession();robotCamera.testTray();});
        stopCamera = button(layout, "Stop camera", v -> {stopCameras();previewVerified.setChecked(false);clearSession();cameraStatus.setText("Camera stopped; cleanup requested.");});
        recognize = button(layout, "Capture frame / recognize", v -> recognize());
        result = text(layout, "No identity confirmed", 24);
        timer = text(layout, "", 16);
        LinearLayout actions = new LinearLayout(this); layout.addView(actions);
        confirm = button(actions, "Confirm identity", v -> decide(true));
        retry = button(actions, "Reject / retry", v -> decide(false));
        reset = button(layout, "New volunteer / staff reset", v -> { clearSession(); consent.setChecked(false); status.setText("New session. Confirm consent for the current volunteer."); });
        status = text(layout, "Import android-pairing.json from the Mac, or enter the fields manually. Credentials stay in memory only.", 16);
        buttons(); ui.post(tick);
        handleViewIntent(getIntent());
    }

    private void choosePairingFile() {
        if (busy) return;
        for (String action : new String[]{Intent.ACTION_OPEN_DOCUMENT, Intent.ACTION_GET_CONTENT}) {
            Intent intent = new Intent(action);
            intent.addCategory(Intent.CATEGORY_OPENABLE);
            intent.setType("*/*");
            intent.putExtra(Intent.EXTRA_LOCAL_ONLY, true);
            try { startActivityForResult(intent, 73); return; }
            catch (ActivityNotFoundException e) { /* try the next picker */ }
        }
        status.setText("No file picker on this robot. Copy android-pairing.json to the Download folder and tap Load from Download folder.");
    }

    /** Fallback for robots without a file picker: read Download/android-pairing.json directly. */
    private void loadFromDownloads() {
        if (busy) return;
        if (checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.READ_EXTERNAL_STORAGE}, 74); return;
        }
        File file = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "android-pairing.json");
        if (!file.isFile()) { status.setText("Not found: " + file.getPath() + ". Copy android-pairing.json from the Mac into the robot's Download folder."); return; }
        importPairing(Uri.fromFile(file));
    }

    @Override public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        boolean granted = results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED;
        if (code == 74) { if (granted) loadFromDownloads(); else status.setText("Storage permission denied; cannot read the Download folder."); }
        if (code == 75) { Uri uri = pendingPairing; pendingPairing = null; if (granted && uri != null) importPairing(uri); else status.setText("Storage permission denied; cannot read the pairing file."); }
    }

    /** A file manager opened android-pairing.json with this app. */
    private void handleViewIntent(Intent intent) {
        if (intent == null || !Intent.ACTION_VIEW.equals(intent.getAction()) || intent.getData() == null) return;
        Uri uri = intent.getData(); setIntent(new Intent());
        if ("file".equals(uri.getScheme()) && checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
            pendingPairing = uri; requestPermissions(new String[]{Manifest.permission.READ_EXTERNAL_STORAGE}, 75); return;
        }
        importPairing(uri);
    }

    @Override protected void onNewIntent(Intent intent) { super.onNewIntent(intent); handleViewIntent(intent); }

    @Override protected void onActivityResult(int code, int resultCode, Intent data) {
        super.onActivityResult(code, resultCode, data);
        if (code != 73 || resultCode != RESULT_OK || data == null || data.getData() == null) return;
        importPairing(data.getData());
    }

    private void importPairing(Uri uri) {
        try (InputStream stream = getContentResolver().openInputStream(uri)) {
            if (stream == null) throw new IOException("Cannot open selected file");
            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            byte[] buffer = new byte[1024]; int n;
            while ((n = stream.read(buffer)) != -1) {
                if (bytes.size() + n > 4096) throw new IOException("Pairing file is too large; select android-pairing.json");
                bytes.write(buffer, 0, n);
            }
            JSONObject values = new JSONObject(bytes.toString("UTF-8"));
            String[] pairing = PairingValues.validate(values.getString("server_url"),
                values.getString("certificate_sha256"), values.getString("token"));
            clearSession(); consent.setChecked(false);
            address.setText(pairing[0]); fingerprint.setText(pairing[1]); token.setText(pairing[2]);
            status.setText("Pairing imported. All three fields are filled. Tap Check connection.");
            buttons();
        } catch (Exception e) { status.setText("Could not import pairing: " + e.getMessage()); }
    }

    private TextView text(LinearLayout parent, String value, int size) {
        TextView view = new TextView(this); view.setText(value); view.setTextSize(size); view.setPadding(0,10,0,10); parent.addView(view); return view;
    }
    private EditText field(LinearLayout parent, String hint, boolean secret) {
        EditText view = new EditText(this); view.setHint(hint); view.setSingleLine(true);
        view.setInputType(InputType.TYPE_CLASS_TEXT | (secret ? InputType.TYPE_TEXT_VARIATION_PASSWORD : InputType.TYPE_TEXT_VARIATION_URI));
        parent.addView(view); return view;
    }
    private Button button(LinearLayout parent, String label, View.OnClickListener listener) {
        Button view = new Button(this); view.setText(label); view.setOnClickListener(listener); parent.addView(view); return view;
    }
    private void stopCameras() { if(robotCamera!=null)robotCamera.stop(); if(androidCamera!=null)androidCamera.stop(); }
    private boolean cameraFresh() { return (robotCamera!=null && robotCamera.fresh()) || (androidCamera!=null && androidCamera.fresh()); }
    private void clearSession() {
        generation++; session = ""; requestId = ""; expires = 0; blocked = false;
        if (result != null) result.setText("No identity confirmed");
        if (timer != null) timer.setText("");
        buttons();
    }
    private void buttons() {
        if (recognize == null || confirm == null) return;
        boolean candidate = !requestId.isEmpty() && expires > SystemClock.elapsedRealtime();
        recognize.setEnabled(!busy && !blocked && !candidate && consent.isChecked() && gatewayMode && cameraFresh() && previewVerified.isChecked());
        confirm.setEnabled(!busy && candidate && consent.isChecked());
        retry.setEnabled(!busy && candidate);
        if(startCamera!=null)startCamera.setEnabled(!busy && !candidate && consent.isChecked() && cameraOwnership.isChecked());
        if(trayTest!=null)trayTest.setEnabled(!busy && !candidate);
        if(cameraChoice!=null)cameraChoice.setEnabled(!busy && !candidate);
        if(sourceChoice!=null)sourceChoice.setEnabled(!busy && !candidate);
        if(rowStride!=null)rowStride.setEnabled(!busy && !candidate);
        if(importPairing!=null)importPairing.setEnabled(!busy && session.isEmpty());
        if(loadDownloads!=null)loadDownloads.setEnabled(!busy && session.isEmpty());
        reset.setEnabled(!busy); connect.setEnabled(!busy && session.isEmpty());
        address.setEnabled(!busy && session.isEmpty()); fingerprint.setEnabled(!busy && session.isEmpty()); token.setEnabled(!busy && session.isEmpty());
    }
    private void recognize() {
        if (!consent.isChecked()) return;
        try {
            if (session.isEmpty()) call("/v1/sessions", new JSONObject().put("consent_confirmed", true), "session");
            else {
                byte[] jpeg=androidCamera.fresh() ? androidCamera.capture() : robotCamera.capture();
                call("/v1/sessions/" + session + "/recognize-frame", new JSONObject().put("jpeg_base64",Base64.encodeToString(jpeg,Base64.NO_WRAP)), "recognize");
            }
        } catch (Exception e) { fail("Capture failed: "+e.getMessage()); }
    }
    private void decide(boolean accepted) {
        if (requestId.isEmpty() || expires <= SystemClock.elapsedRealtime()) { fail("Candidate expired; recognize again"); return; }
        try { call("/v1/sessions/" + session + "/decision", new JSONObject().put("request_id", requestId).put("accepted", accepted), "decision"); }
        catch (Exception e) { fail("Unable to create decision"); }
    }
    private void fail(String message) {
        requestId = ""; expires = 0; result.setText("Identity not confirmed"); status.setText(message); buttons();
    }
    private void call(String path, JSONObject body, String action) {
        final String base = address.getText().toString().trim().replaceAll("/+$", "");
        final String pin = fingerprint.getText().toString().replaceAll("[:\\s]", "").toLowerCase();
        final String credential = token.getText().toString().trim();
        try {
            URL url = new URL(base);
            String[] ip = url.getHost().split("\\.");
            boolean local = false;
            if (ip.length == 4) {
                int a=Integer.parseInt(ip[0]), b=Integer.parseInt(ip[1]);
                local = a==10 || (a==192 && b==168) || (a==172 && b>=16 && b<=31);
                for (String octet: ip) if (Integer.parseInt(octet)<0 || Integer.parseInt(octet)>255) local=false;
            }
            if (!url.getProtocol().equals("https") || !local || !url.getPath().isEmpty() || url.getQuery()!=null || url.getUserInfo()!=null || url.getRef()!=null)
                throw new Exception("Use an HTTPS URL with the Mac's private IPv4 address and port only");
            if (!pin.matches("[0-9a-f]{64}") || credential.length()<32) throw new Exception("Enter the complete certificate fingerprint and pairing token");
        } catch(Exception e) { fail(e.getMessage()); return; }
        final int epoch = generation;
        busy = true; status.setText("Working locally…"); buttons();
        worker.execute(() -> {
            JSONObject response=null; String error=null;
            try { response=send(base+path, pin, credential, body); }
            catch(Exception e) { error=e.getMessage()==null ? "Connection failed" : e.getMessage(); }
            final JSONObject reply=response; final String failure=error;
            ui.post(() -> {
                busy=false;
                if (epoch != generation) { buttons(); return; }
                if (failure!=null) { blocked=true; fail(failure+". No automatic retry; use staff reset after checking the connection."); return; }
                if (action.equals("health")) { gatewayMode=reply.optBoolean("robot_frame_input",false); status.setText(gatewayMode ? "Connected. Mac accepts PUDU camera frames. Start camera, verify preview, then recognize." : "Restart the Mac service with --robot-camera (not --gateway-url)."); buttons(); return; }
                if (action.equals("session")) { session=reply.optString("session_id"); recognize(); return; }
                String state=reply.optString("status");
                requestId=""; expires=0;
                if (state.equals("candidate")) {
                    requestId=reply.optString("request_id");
                    expires=SystemClock.elapsedRealtime() + Math.max(0, (long)(reply.optDouble("candidate_expires_in_seconds",0)*1000)-1000);
                    result.setText(reply.optString("patient_alias")+" ("+reply.optString("patient_id")+")");
                    status.setText("Candidate only. Check the person before confirming. Similarity: "+reply.optDouble("similarity"));
                } else if (state.equals("confirmed") && reply.optBoolean("identity_confirmed",false)) {
                    blocked=true; result.setText("Confirmed: "+reply.optString("patient_alias")+" ("+reply.optString("patient_id")+")");
                    status.setText("Identity confirmed for this demo. Clinical scan is NOT authorized."); timer.setText("");
                } else {
                    blocked=state.equals("blocked"); result.setText(blocked ? "Blocked — staff assistance required" : "Identity not confirmed");
                    status.setText(state+" • "+reply.optString("reason", "Ready for another attempt")+" • Attempts remaining: "+reply.optInt("attempts_remaining")); timer.setText("");
                }
                buttons();
            });
        });
    }
    private JSONObject send(String endpoint, String pin, String credential, JSONObject body) throws Exception {
        URL url = new URL(endpoint);
        TrustManager[] trust = { new X509TrustManager() {
            public X509Certificate[] getAcceptedIssuers(){ return new X509Certificate[0]; }
            public void checkClientTrusted(X509Certificate[] certs,String kind) throws java.security.cert.CertificateException { throw new java.security.cert.CertificateException("Client certificates not supported"); }
            public void checkServerTrusted(X509Certificate[] certs,String kind) throws java.security.cert.CertificateException {
                try {
                    if(certs.length==0) throw new Exception(); certs[0].checkValidity();
                    byte[] hash=MessageDigest.getInstance("SHA-256").digest(certs[0].getEncoded());
                    StringBuilder hex=new StringBuilder(); for(byte value:hash) hex.append(String.format("%02x",value & 255));
                    if(!MessageDigest.isEqual(hex.toString().getBytes(StandardCharsets.US_ASCII),pin.getBytes(StandardCharsets.US_ASCII))) throw new Exception();
                } catch(Exception e){ throw new java.security.cert.CertificateException("Server certificate does not match pairing fingerprint"); }
            }
        }};
        SSLContext ssl=SSLContext.getInstance("TLS"); ssl.init(null,trust,new SecureRandom());
        HttpsURLConnection connection=(HttpsURLConnection)url.openConnection(java.net.Proxy.NO_PROXY);
        connection.setSSLSocketFactory(ssl.getSocketFactory());
        connection.setHostnameVerifier((host, session) -> host.equals(url.getHost())); // Exact certificate pin is verified above.
        connection.setInstanceFollowRedirects(false); connection.setConnectTimeout(5000); connection.setReadTimeout(10000);
        connection.setRequestProperty("Authorization","Bearer "+credential);
        connection.setRequestProperty("Content-Type","application/json");
        try {
            if(body!=null){ byte[] payload=body.toString().getBytes(StandardCharsets.UTF_8); connection.setRequestMethod("POST"); connection.setDoOutput(true); connection.setFixedLengthStreamingMode(payload.length); try(OutputStream out=connection.getOutputStream()){ out.write(payload); } }
            int code=connection.getResponseCode(); InputStream in=code>=200 && code<300 ? connection.getInputStream() : connection.getErrorStream();
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();
            if(in!=null) try(InputStream stream=in){ byte[] buffer=new byte[1024]; int n; while((n=stream.read(buffer))!=-1){ bytes.write(buffer,0,n); if(bytes.size()>16384) throw new IOException("Oversized server response"); } }
            JSONObject response=new JSONObject(bytes.toString("UTF-8"));
            if(code!=200) throw new IOException("Service "+code+": "+response.optString("error","Request rejected"));
            return response;
        } finally { connection.disconnect(); }
    }
    @Override protected void onPause(){ super.onPause(); stopCameras(); if(previewVerified!=null)previewVerified.setChecked(false); clearSession(); if(consent!=null)consent.setChecked(false); }
    @Override protected void onDestroy(){ ui.removeCallbacks(tick); worker.shutdownNow(); if(robotCamera!=null)robotCamera.close(); if(androidCamera!=null)androidCamera.stop(); super.onDestroy(); }
}
