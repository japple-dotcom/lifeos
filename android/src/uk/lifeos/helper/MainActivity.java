package uk.lifeos.helper;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.util.TypedValue;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.regex.Pattern;

/** Link this phone to Life OS (one-time code from Settings, Radio), choose the car, and check it works. */
public class MainActivity extends Activity {
    private static final int ASK_CAR = 1;
    private static final int ASK_TEST = 2;
    private static final Pattern ORIGIN = Pattern.compile("^https://[A-Za-z0-9.\\-]+(:[0-9]{1,5})?$");

    private TextView linkedText;
    private TextView carText;
    private TextView lastText;
    private TextView status;
    private Button chooseCar;
    private Button startNow;
    private Button stopNow;
    private Button openLifeOS;
    private boolean asked;

    @Override
    protected void onCreate(Bundle saved) {
        if (Build.VERSION.SDK_INT >= 29) setTheme(android.R.style.Theme_DeviceDefault_DayNight);
        super.onCreate(saved);
        CarService.channels(this);
        setTitle("Life OS");
        build();
        handle(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        handle(intent);
    }

    @Override
    protected void onResume() {
        super.onResume();
        refresh();
    }

    // ---------- the screen (built in code: no layouts to keep in step) ----------
    private void build() {
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(20);
        col.setPadding(pad, pad, pad, pad);

        col.addView(heading("Life OS phone app"));
        col.addView(text("When this phone joins your car's Bluetooth, your car programme starts and the breaks between "
                + "songs are said on the phone. Leaving the car stops it. Nothing to press in the car."));

        col.addView(heading("Life OS"));
        linkedText = text("");
        col.addView(linkedText);
        openLifeOS = button("Open Life OS", v -> open(Prefs.url(this) + "/app/"));
        col.addView(openLifeOS);

        col.addView(heading("Your car"));
        carText = text("");
        col.addView(carText);
        chooseCar = button("Choose my car", v -> chooseCar());
        col.addView(chooseCar);

        col.addView(heading("Try it"));
        col.addView(text("Starts or stops the car programme now, as if you'd got in or out of the car."));
        startNow = button("Start the car programme now", v -> startNow());
        col.addView(startNow);
        stopNow = button("Stop the radio", v -> stopNow());
        col.addView(stopNow);
        status = text("");
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        col.addView(status);
        lastText = text("");
        col.addView(lastText);

        col.addView(heading("If it doesn't start in the car"));
        col.addView(text("Some phones stop apps in the background. Open App info, then Battery, and choose Unrestricted."));
        col.addView(button("Open App info", v -> startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.parse("package:" + getPackageName())))));
        col.addView(text("Version " + BuildInfo.VERSION));

        ScrollView scroll = new ScrollView(this);
        scroll.addView(col);
        setContentView(scroll);
    }

    private void refresh() {
        boolean linked = Prefs.linked(this);
        String host = Prefs.url(this).replace("https://", "");
        linkedText.setText(linked
                ? "Linked as " + Prefs.name(this) + " to " + host + "."
                : "Not linked yet. In Life OS, open Settings, then Radio, and press Link the Life OS phone app.");
        openLifeOS.setVisibility(Prefs.url(this).isEmpty() ? View.GONE : View.VISIBLE);
        String car = Prefs.carName(this);
        carText.setText(car.isEmpty() ? "No car chosen yet." : "Car: " + car);
        chooseCar.setText(car.isEmpty() ? "Choose my car" : "Choose a different car");
        chooseCar.setEnabled(linked);
        startNow.setEnabled(linked);
        stopNow.setEnabled(linked);
        String last = Prefs.last(this);
        lastText.setText(last.isEmpty() ? "" : "Last: " + last);
    }

    // ---------- linking (from Life OS: lifeos-helper://setup?url=https://...&code=...) ----------
    private void handle(Intent intent) {
        Uri u = intent == null ? null : intent.getData();
        if (u == null || !"lifeos-helper".equals(u.getScheme()) || !"setup".equals(u.getHost())) return;
        setIntent(new Intent(this, MainActivity.class));  // don't ask again after turning the phone round
        final String url = u.getQueryParameter("url");
        final String code = u.getQueryParameter("code");
        if (url == null || code == null || !url.startsWith("https://") || !ORIGIN.matcher(url).matches()
                || code.isEmpty() || code.length() > 100) {
            say("That link isn't from Life OS. Press Link the Life OS phone app in Life OS again.");
            return;
        }
        new AlertDialog.Builder(this)
                .setTitle("Link this phone?")
                .setMessage("Link this phone to Life OS at " + url.replace("https://", "") + "? It will be able to "
                        + "start and stop the radio and say its breaks. Nothing else.")
                .setPositiveButton("Link", (d, w) -> link(url, code))
                .setNegativeButton("Cancel", null)
                .show();
    }

    private void link(String url, String code) {
        say("Linking…");
        new Thread(() -> {
            String body;
            try {
                body = new JSONObject().put("join", code).toString();
            } catch (JSONException e) {
                return;
            }
            Api.Result r = Api.call(url, "POST", "/api/login", body, null);
            String cookie = r.ok() ? Api.sessionFrom(r) : "";
            String name = r.json().optString("name", "");
            runOnUiThread(() -> {
                if (cookie.isEmpty()) {
                    say(r.ok() ? "Life OS didn't sign this phone in. Try again." : r.problem());
                    return;
                }
                Prefs.link(this, url, cookie, name);
                refresh();
                say("Linked as " + name + ".");
                if (Prefs.carAddress(this).isEmpty()) chooseCar();
            });
        }).start();
    }

    // ---------- the car ----------
    /** Asks once per visit for Nearby devices (and notifications); true while the question is on screen. */
    private boolean askFor(int request) {
        if (asked) return false;
        List<String> need = new ArrayList<>();
        if (Build.VERSION.SDK_INT >= 31 && checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)
                != PackageManager.PERMISSION_GRANTED) {
            need.add(Manifest.permission.BLUETOOTH_CONNECT);
        }
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            need.add(Manifest.permission.POST_NOTIFICATIONS);
        }
        if (need.isEmpty()) return false;
        asked = true;
        requestPermissions(need.toArray(new String[0]), request);
        return true;
    }

    private boolean canSeeBluetooth() {
        return Build.VERSION.SDK_INT < 31
                || checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED;
    }

    @Override
    public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        if (!canSeeBluetooth()) {
            say("Life OS needs Nearby devices to know when the phone joins the car. Allow it in App info, then "
                    + "Permissions.");
            return;
        }
        if (request == ASK_CAR) chooseCar();
        if (request == ASK_TEST) startNow();
    }

    private void chooseCar() {
        if (askFor(ASK_CAR)) return;
        if (!canSeeBluetooth()) {
            say("Allow Nearby devices so Life OS can see the car: App info, then Permissions.");
            return;
        }
        BluetoothManager bm = getSystemService(BluetoothManager.class);
        BluetoothAdapter adapter = bm == null ? null : bm.getAdapter();
        if (adapter == null) {
            say("This phone has no Bluetooth.");
            return;
        }
        final List<String> names = new ArrayList<>();
        final List<String> addresses = new ArrayList<>();
        try {
            Set<BluetoothDevice> paired = adapter.getBondedDevices();
            for (BluetoothDevice d : paired) {
                String n = d.getName();
                names.add(n == null || n.isEmpty() ? d.getAddress() : n);
                addresses.add(d.getAddress());
            }
        } catch (SecurityException e) {
            say("Allow Nearby devices so Life OS can see the car.");
            return;
        }
        if (names.isEmpty()) {
            say("No Bluetooth devices are paired. Pair the phone with the car first (the phone's Bluetooth settings), "
                    + "then come back.");
            return;
        }
        new AlertDialog.Builder(this)
                .setTitle("Which is your car?")
                .setItems(names.toArray(new String[0]), (d, i) -> {
                    Prefs.car(this, addresses.get(i), names.get(i));
                    refresh();
                    say("Done. Next time the phone joins " + names.get(i) + ", the car programme starts.");
                })
                .setNegativeButton("Cancel", null)
                .show();
    }

    private void startNow() {
        if (askFor(ASK_TEST)) return;
        if (!canSeeBluetooth()) {
            say("Allow Nearby devices first: App info, then Permissions.");
            return;
        }
        CarService.start(this, CarService.CONNECTED);
        say("Starting the car programme. The notification shows what's playing.");
    }

    private void stopNow() {
        if (CarService.running) {
            CarService.start(this, CarService.STOP);
            say("Stopping the radio.");
            return;
        }
        new Thread(() -> {
            Api.Result r = Api.post(this, "/api/radio/stop", new JSONObject());
            runOnUiThread(() -> say(r.ok() ? (r.json().optBoolean("stopped") ? "Stopped the radio."
                    : "The radio wasn't on.") : r.problem()));
        }).start();
    }

    // ---------- little helpers ----------
    private void open(String url) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
        } catch (Exception e) {
            say("Couldn't open " + url);
        }
    }

    private void say(String text) {
        status.setText(text);
    }

    private int dp(int v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics());
    }

    private TextView heading(String s) {
        TextView t = text(s);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setPadding(0, dp(20), 0, dp(4));
        if (Build.VERSION.SDK_INT >= 28) t.setAccessibilityHeading(true);
        return t;
    }

    private TextView text(String s) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, 16);
        t.setPadding(0, dp(4), 0, dp(4));
        return t;
    }

    private Button button(String label, View.OnClickListener click) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setMinHeight(dp(52));
        b.setOnClickListener(click);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(6);
        b.setLayoutParams(lp);
        return b;
    }
}
