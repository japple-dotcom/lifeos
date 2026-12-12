package uk.lifeos.helper;

import android.content.Context;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;

/** Life OS over https, signed in with the session the one-time code gave. Call off the main thread. */
final class Api {
    private Api() {}

    static final String COOKIE = "lifeos_session";

    static final class Result {
        final int code;
        final String body;
        final Map<String, List<String>> headers;

        Result(int code, String body, Map<String, List<String>> headers) {
            this.code = code;
            this.body = body;
            this.headers = headers;
        }

        boolean ok() { return code >= 200 && code < 300; }

        JSONObject json() {
            try {
                return new JSONObject(body);
            } catch (JSONException e) {
                return new JSONObject();
            }
        }

        /** Life OS's own words for what went wrong ({"detail": "..."}), or a plain fallback. */
        String problem() {
            String d = json().optString("detail", "");
            if (!d.isEmpty()) return d;
            if (code == 401) return "Life OS needs this phone linked again.";
            if (code == 0) return "Couldn't reach Life OS. Check the phone has internet.";
            return "Life OS answered " + code + ".";
        }
    }

    static Result get(Context c, String path) {
        return call(Prefs.url(c), "GET", path, null, Prefs.cookie(c));
    }

    static Result post(Context c, String path, JSONObject body) {
        return call(Prefs.url(c), "POST", path, body == null ? "{}" : body.toString(), Prefs.cookie(c));
    }

    static Result call(String base, String method, String path, String body, String cookie) {
        if (base == null || !base.startsWith("https://")) {
            return new Result(0, "{\"detail\":\"Link this phone from Life OS first.\"}", null);
        }
        HttpURLConnection conn = null;
        try {
            conn = (HttpURLConnection) new URL(base + path).openConnection();
            conn.setConnectTimeout(10000);
            conn.setReadTimeout(20000);
            conn.setInstanceFollowRedirects(false);
            conn.setRequestMethod(method);
            conn.setRequestProperty("Accept", "application/json");
            conn.setRequestProperty("User-Agent", "LifeOS-Helper/" + BuildInfo.VERSION);
            if (cookie != null && !cookie.isEmpty()) conn.setRequestProperty("Cookie", COOKIE + "=" + cookie);
            if (body != null) {
                byte[] raw = body.getBytes(StandardCharsets.UTF_8);
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", "application/json");
                conn.setFixedLengthStreamingMode(raw.length);
                OutputStream out = conn.getOutputStream();
                out.write(raw);
                out.close();
            }
            int code = conn.getResponseCode();
            InputStream in = code >= 400 ? conn.getErrorStream() : conn.getInputStream();
            return new Result(code, read(in), conn.getHeaderFields());
        } catch (IOException e) {
            return new Result(0, "", null);
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    /** The session cookie's value from a sign-in answer's Set-Cookie header. */
    static String sessionFrom(Result r) {
        if (r.headers == null) return "";
        for (Map.Entry<String, List<String>> h : r.headers.entrySet()) {
            if (h.getKey() == null || !h.getKey().equalsIgnoreCase("Set-Cookie")) continue;
            for (String v : h.getValue()) {
                if (v.startsWith(COOKIE + "=")) {
                    int end = v.indexOf(';');
                    return v.substring(COOKIE.length() + 1, end < 0 ? v.length() : end);
                }
            }
        }
        return "";
    }

    private static String read(InputStream in) throws IOException {
        if (in == null) return "";
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        byte[] b = new byte[8192];
        int n;
        while ((n = in.read(b)) > 0) {
            buf.write(b, 0, n);
            if (buf.size() > 1_000_000) break;
        }
        in.close();
        return new String(buf.toByteArray(), StandardCharsets.UTF_8);
    }
}
