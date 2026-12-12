package uk.lifeos.helper;

import android.content.Context;
import android.content.SharedPreferences;

/** What the app keeps: the Life OS address, the sign-in it was given, and the chosen car. Nothing else. */
final class Prefs {
    private Prefs() {}

    static SharedPreferences of(Context c) {
        return c.getSharedPreferences("lifeos", Context.MODE_PRIVATE);
    }

    static String url(Context c) { return of(c).getString("url", ""); }
    static String cookie(Context c) { return of(c).getString("cookie", ""); }
    static String name(Context c) { return of(c).getString("name", ""); }
    static String carAddress(Context c) { return of(c).getString("car_address", ""); }
    static String carName(Context c) { return of(c).getString("car_name", ""); }
    static String last(Context c) { return of(c).getString("last", ""); }

    static boolean linked(Context c) {
        return url(c).startsWith("https://") && !cookie(c).isEmpty();
    }

    static void link(Context c, String url, String cookie, String name) {
        of(c).edit().putString("url", url).putString("cookie", cookie).putString("name", name).apply();
    }

    static void unlink(Context c) {
        of(c).edit().remove("cookie").apply();
    }

    static void car(Context c, String address, String name) {
        of(c).edit().putString("car_address", address).putString("car_name", name).apply();
    }

    static void last(Context c, String text) {
        of(c).edit().putString("last", text).apply();
    }
}
