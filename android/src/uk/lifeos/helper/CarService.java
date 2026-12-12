package uk.lifeos.helper;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.drawable.Icon;
import android.media.AudioAttributes;
import android.media.MediaPlayer;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;

import org.json.JSONException;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.HashSet;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;

/**
 * While the phone is in the car: tells Life OS the car connected, keeps the Radio "listening" (so Life OS hands the
 * breaks to this phone), says each break in the phone's own voice (or plays Life OS's clip), then tells Life OS the
 * break is done so the music carries on. Leaving the car stops the programme. Nothing else.
 */
public class CarService extends Service {
    static final String CONNECTED = "uk.lifeos.helper.CONNECTED";
    static final String DISCONNECTED = "uk.lifeos.helper.DISCONNECTED";
    static final String STOP = "uk.lifeos.helper.STOP";

    static volatile boolean running;

    private static final int NOTE = 1;
    private static final int INFO = 2;
    private static final long POLL_SECONDS = 4;
    private static final long LEAVE_GRACE_SECONDS = 20;     // a Bluetooth blip mid-journey doesn't stop the radio
    private static final long START_WAIT_MS = 4 * 60 * 1000; // Spotify can take a while to see the phone
    private static final long MAX_MS = 4L * 60 * 60 * 1000;

    private final Handler main = new Handler(Looper.getMainLooper());
    private final Set<String> said = new HashSet<>();
    private ScheduledExecutorService worker;
    private ScheduledFuture<?> poller;
    private ScheduledFuture<?> leaving;
    private PowerManager.WakeLock wake;
    private TextToSpeech tts;
    private volatile boolean ttsReady;
    private MediaPlayer player;
    private volatile String speaking = "";
    private volatile boolean finishing;
    private boolean seenLive;
    private long startedAt;
    private int failures;
    private int connectTries;

    static void start(Context c, String action) {
        c.startForegroundService(new Intent(c, CarService.class).setAction(action));
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public void onCreate() {
        super.onCreate();
        running = true;
        worker = Executors.newSingleThreadScheduledExecutor();
        channels(this);
        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        wake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "lifeos:car-radio");
        wake.setReferenceCounted(false);
        wake.acquire(MAX_MS);
        tts = new TextToSpeech(getApplicationContext(), status -> {
            if (status != TextToSpeech.SUCCESS) return;
            int lang = tts.setLanguage(Locale.UK);
            if (lang == TextToSpeech.LANG_MISSING_DATA || lang == TextToSpeech.LANG_NOT_SUPPORTED) {
                tts.setLanguage(Locale.getDefault());
            }
            tts.setAudioAttributes(speech());
            tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                @Override public void onStart(String id) { }
                @Override public void onDone(String id) { breakDone(id); }
                @Override @SuppressWarnings("deprecation") public void onError(String id) { breakDone(id); }
            });
            ttsReady = true;
        });
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        foreground("Getting the car programme ready…");
        String action = intent == null || intent.getAction() == null ? CONNECTED : intent.getAction();
        if (CONNECTED.equals(action)) {
            if (leaving != null) {
                leaving.cancel(false);
                leaving = null;
            }
            if (startedAt == 0) {
                startedAt = System.currentTimeMillis();
                worker.execute(this::sendConnected);
                poller = worker.scheduleWithFixedDelay(this::poll, 2, POLL_SECONDS, TimeUnit.SECONDS);
            }
        } else if (DISCONNECTED.equals(action)) {
            if (startedAt == 0) {
                worker.execute(() -> finish(true, null));
            } else if (leaving == null) {
                leaving = worker.schedule(() -> finish(true, null), LEAVE_GRACE_SECONDS, TimeUnit.SECONDS);
            }
        } else if (STOP.equals(action)) {
            worker.execute(() -> {
                Api.post(this, "/api/radio/stop", new JSONObject());
                note("Stopped the radio");
                finish(false, null);
            });
        }
        return START_NOT_STICKY;
    }

    private void sendConnected() {
        if (finishing) return;
        Api.Result r = Api.post(this, "/api/radio/car", event("connected"));
        if (r.code == 0 && ++connectTries < 4) {  // no signal yet as the car pulls away: try again shortly
            worker.schedule(this::sendConnected, 10, TimeUnit.SECONDS);
            return;
        }
        if (r.code == 401) {
            finish(false, "Link the Life OS phone app again: Life OS > Settings > Radio.");
            return;
        }
        if (!r.ok()) {
            finish(false, r.problem());
            return;
        }
        JSONObject j = r.json();
        String done = j.optString("done");
        String show = j.optString("show");
        if (done.equals("started") || done.equals("already") || done.equals("waiting")) {
            note("Car connected: " + (show.isEmpty() ? "the radio" : show) + (done.equals("waiting") ? " (waiting for Spotify)" : ""));
            foreground(done.equals("waiting") ? "Waiting for Spotify to see this phone…" : show);
            return;
        }
        String reason = j.optString("reason");
        note("Car connected: " + (reason.isEmpty() ? done : reason));
        // "failed": Life OS has already sent its own notification. A quick reconnect: nothing to say.
        boolean say = done.equals("nothing") && !reason.startsWith("Started a moment ago");
        finish(false, say ? reason : null);
    }

    private void poll() {
        if (finishing) return;
        Api.Result r = Api.get(this, "/api/radio/now?listen=1");
        if (r.code == 401) {
            finish(false, "Link the Life OS phone app again: Life OS > Settings > Radio.");
            return;
        }
        if (!r.ok()) {
            if (++failures > 45) finish(false, "Lost touch with Life OS, so the radio breaks stopped.");
            return;
        }
        failures = 0;
        JSONObject now = r.json().optJSONObject("now");
        long age = System.currentTimeMillis() - startedAt;
        if (now == null || "ended".equals(now.optString("state"))) {
            if (seenLive || age > START_WAIT_MS) {
                if (seenLive) note("The programme finished");
                finish(false, null);
            }
            return;
        }
        seenLive = true;
        String track = now.optString("track");
        foreground(now.optString("show") + (track.isEmpty() ? "" : " · " + track));
        JSONObject b = now.optJSONObject("break");
        if (b == null) return;
        final String id = b.optString("id");
        if (id.isEmpty() || said.contains(id) || !speaking.isEmpty()) return;
        said.add(id);
        speaking = id;
        final String text = b.optString("text");
        final String url = Prefs.url(this) + b.optString("url");
        final boolean phoneVoice = b.optBoolean("speak");
        main.post(() -> say(id, text, url, phoneVoice));
    }

    /** On the main thread: the phone's own voice, or Life OS's recorded clip. */
    private void say(String id, String text, String url, boolean phoneVoice) {
        if (finishing) return;
        if (phoneVoice && ttsReady && !text.isEmpty()) {
            if (tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, id) == TextToSpeech.SUCCESS) return;
        }
        try {
            stopPlayer();
            player = new MediaPlayer();
            player.setAudioAttributes(speech());
            player.setDataSource(url);
            player.setOnPreparedListener(MediaPlayer::start);
            player.setOnCompletionListener(mp -> breakDone(id));
            player.setOnErrorListener((mp, what, extra) -> {
                breakDone(id);
                return true;
            });
            player.prepareAsync();
        } catch (Exception e) {  // a clip that won't play: carry on with the music
            breakDone(id);
        }
    }

    private void breakDone(String id) {
        if (!id.equals(speaking)) return;
        speaking = "";
        if (worker.isShutdown()) return;
        worker.execute(() -> {
            try {
                Api.post(this, "/api/radio/break-done", new JSONObject().put("id", id));
            } catch (JSONException ignored) {
                // a fixed body: can't happen
            }
        });
    }

    private void finish(boolean leftCar, String message) {
        if (finishing) return;
        finishing = true;
        if (poller != null) poller.cancel(false);
        if (leftCar) {
            Api.Result r = Api.post(this, "/api/radio/car", event("disconnected"));
            note("Left the car" + ("stopped".equals(r.json().optString("done")) ? ": stopped the programme" : ""));
        }
        main.post(() -> {
            if (message != null && !message.isEmpty()) inform(message);
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf();
        });
    }

    @Override
    public void onDestroy() {
        running = false;
        finishing = true;
        if (tts != null) tts.shutdown();
        stopPlayer();
        if (wake != null && wake.isHeld()) wake.release();
        if (worker != null) worker.shutdownNow();
        super.onDestroy();
    }

    private void stopPlayer() {
        if (player != null) {
            try {
                player.release();
            } catch (Exception ignored) {
                // already gone
            }
            player = null;
        }
    }

    // ---------- notifications ----------
    static void channels(Context c) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        NotificationChannel radio = new NotificationChannel("radio", "Car radio", NotificationManager.IMPORTANCE_LOW);
        radio.setDescription("Shown while Life OS Radio is on in the car");
        NotificationChannel info = new NotificationChannel("info", "Messages", NotificationManager.IMPORTANCE_DEFAULT);
        info.setDescription("When the car programme can't start");
        nm.createNotificationChannel(radio);
        nm.createNotificationChannel(info);
    }

    private void foreground(String text) {
        main.post(() -> {
            if (finishing && !"Getting the car programme ready…".equals(text)) return;
            PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                    PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
            PendingIntent stop = PendingIntent.getService(this, 1,
                    new Intent(this, CarService.class).setAction(STOP), PendingIntent.FLAG_IMMUTABLE);
            Notification n = new Notification.Builder(this, "radio")
                    .setSmallIcon(android.R.drawable.ic_media_play)
                    .setContentTitle("Life OS Radio")
                    .setContentText(text == null || text.isEmpty() ? "On in the car" : text)
                    .setOngoing(true)
                    .setOnlyAlertOnce(true)
                    .setContentIntent(open)
                    .addAction(new Notification.Action.Builder(
                            Icon.createWithResource(this, android.R.drawable.ic_media_pause), "Stop the radio", stop).build())
                    .build();
            if (Build.VERSION.SDK_INT >= 29) {
                startForeground(NOTE, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE);
            } else {
                startForeground(NOTE, n);
            }
        });
    }

    private void inform(String text) {
        PendingIntent open = PendingIntent.getActivity(this, 2, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification n = new Notification.Builder(this, "info")
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle("Life OS Radio")
                .setContentText(text)
                .setStyle(new Notification.BigTextStyle().bigText(text))
                .setAutoCancel(true)
                .setContentIntent(open)
                .build();
        getSystemService(NotificationManager.class).notify(INFO, n);
    }

    private void note(String what) {
        String at = new SimpleDateFormat("EEE HH:mm", Locale.UK).format(new Date());
        Prefs.last(this, at + ": " + what);
    }

    private static JSONObject event(String e) {
        try {
            return new JSONObject().put("event", e);
        } catch (JSONException ex) {
            return new JSONObject();
        }
    }

    private static AudioAttributes speech() {
        return new AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build();
    }
}
