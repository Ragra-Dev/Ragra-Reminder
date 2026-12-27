package pk.ragra.flex;

import android.content.Context;
import android.content.SharedPreferences;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** The saved Flex session and the one read-only request that tests it. */
final class Flex {
    static final String HOST = "flexstudent.nu.edu.pk";
    static final String LOGIN = "https://" + HOST + "/Login";
    static final String MARKS = "https://" + HOST + "/Student/StudentMarks";

    enum State { SIGNED_IN, SIGNED_OUT, UNKNOWN }

    static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("flex", Context.MODE_PRIVATE);
    }

    /** GET only. Redirects are not followed: a redirect to /Login means signed out. */
    static State check(Context context) {
        String cookie = prefs(context).getString("cookie", null);
        if (cookie == null) return State.SIGNED_OUT;
        HttpURLConnection http = null;
        try {
            http = (HttpURLConnection) new URL(MARKS).openConnection();
            http.setInstanceFollowRedirects(false);
            http.setConnectTimeout(30000);
            http.setReadTimeout(30000);
            http.setRequestProperty("Cookie", cookie);
            int code = http.getResponseCode();
            keepNewCookies(context, cookie, http.getHeaderFields().get("Set-Cookie"));
            if (code >= 300 && code < 400) {
                String to = String.valueOf(http.getHeaderField("Location")).toLowerCase(Locale.ROOT);
                return to.contains("/login") ? State.SIGNED_OUT : State.UNKNOWN;
            }
            if (code != 200) return State.UNKNOWN;
            try (InputStream in = http.getInputStream()) {
                ByteArrayOutputStream page = new ByteArrayOutputStream();
                byte[] chunk = new byte[8192];
                for (int n; (n = in.read(chunk)) > 0; ) page.write(chunk, 0, n);
                return page.toString("UTF-8").contains("id=\"frmlogin\"") ? State.SIGNED_OUT : State.SIGNED_IN;
            }
        } catch (Exception e) {
            return State.UNKNOWN; // no internet or Flex down: not the same as signed out
        } finally {
            if (http != null) http.disconnect();
        }
    }

    private static void keepNewCookies(Context context, String old, List<String> headers) {
        if (headers == null) return;
        Map<String, String> jar = new LinkedHashMap<>();
        for (String pair : old.split(";\\s*")) put(jar, pair);
        for (String header : headers) put(jar, header.split(";", 2)[0]);
        StringBuilder joined = new StringBuilder();
        for (Map.Entry<String, String> e : jar.entrySet()) {
            if (joined.length() > 0) joined.append("; ");
            joined.append(e.getKey()).append('=').append(e.getValue());
        }
        prefs(context).edit().putString("cookie", joined.toString()).apply();
    }

    private static void put(Map<String, String> jar, String pair) {
        int eq = pair.indexOf('=');
        if (eq > 0) jar.put(pair.substring(0, eq).trim(), pair.substring(eq + 1));
    }

    static void log(Context context, String line) {
        String stamp = new SimpleDateFormat("dd MMM HH:mm", Locale.US).format(new Date());
        String all = stamp + "  " + line + "\n" + prefs(context).getString("log", "");
        if (all.length() > 8000) all = all.substring(0, 8000);
        prefs(context).edit().putString("log", all).apply();
    }

    static String lasted(Context context) {
        long since = prefs(context).getLong("since", 0);
        long minutes = (System.currentTimeMillis() - since) / 60000;
        return since == 0 ? "" : (minutes / 60) + "h " + (minutes % 60) + "m";
    }
}
