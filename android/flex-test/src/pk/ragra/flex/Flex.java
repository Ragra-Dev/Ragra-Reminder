package pk.ragra.flex;

import android.content.Context;
import android.content.SharedPreferences;

import java.io.ByteArrayOutputStream;
import org.json.JSONArray;
import org.json.JSONObject;

import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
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
    static final String TRANSCRIPT = "https://" + HOST + "/Student/Transcript";
    static final String RAGRA = "https://ragraa.vercel.app";

    enum State { SIGNED_IN, SIGNED_OUT, UNKNOWN }

    static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("flex", Context.MODE_PRIVATE);
    }

    /** GET only. Redirects are not followed: a redirect to /Login means signed out. */
    static State check(Context context) {
        return fetch(context, MARKS).state;
    }

    static final class Page {
        final State state;
        final String html;

        Page(State state, String html) {
            this.state = state;
            this.html = html;
        }
    }

    static Page fetch(Context context, String address) {
        String cookie = prefs(context).getString("cookie", null);
        if (cookie == null) return new Page(State.SIGNED_OUT, "");
        HttpURLConnection http = null;
        try {
            http = (HttpURLConnection) new URL(address).openConnection();
            http.setInstanceFollowRedirects(false);
            http.setConnectTimeout(30000);
            http.setReadTimeout(30000);
            http.setRequestProperty("Cookie", cookie);
            int code = http.getResponseCode();
            keepNewCookies(context, cookie, http.getHeaderFields().get("Set-Cookie"));
            if (code >= 300 && code < 400) {
                String to = String.valueOf(http.getHeaderField("Location")).toLowerCase(Locale.ROOT);
                return new Page(to.contains("/login") ? State.SIGNED_OUT : State.UNKNOWN, "");
            }
            if (code != 200) return new Page(State.UNKNOWN, "");
            String html = read(http.getInputStream());
            return new Page(html.contains("id=\"frmlogin\"") ? State.SIGNED_OUT : State.SIGNED_IN, html);
        } catch (Exception e) {
            return new Page(State.UNKNOWN, ""); // no internet or Flex down: not the same as signed out
        } finally {
            if (http != null) http.disconnect();
        }
    }

    private static String read(InputStream stream) throws java.io.IOException {
        try (InputStream in = stream) {
            ByteArrayOutputStream all = new ByteArrayOutputStream();
            byte[] chunk = new byte[8192];
            for (int n; (n = in.read(chunk)) > 0; ) all.write(chunk, 0, n);
            return all.toString("UTF-8");
        }
    }

    /** POSTs JSON to Ragra. Returns the reply, with its HTTP status under "status". */
    static JSONObject post(String path, String token, JSONObject body) throws Exception {
        HttpURLConnection http = (HttpURLConnection) new URL(RAGRA + path).openConnection();
        try {
            http.setInstanceFollowRedirects(false);
            http.setConnectTimeout(30000);
            http.setReadTimeout(60000);
            http.setDoOutput(true);
            http.setRequestProperty("Content-Type", "application/json");
            if (token != null) http.setRequestProperty("Authorization", "Bearer " + token);
            try (OutputStream out = http.getOutputStream()) {
                out.write(body.toString().getBytes("UTF-8"));
            }
            int code = http.getResponseCode();
            String text = read(code < 400 ? http.getInputStream() : http.getErrorStream());
            JSONObject reply = text.startsWith("{") ? new JSONObject(text) : new JSONObject();
            return reply.put("status", code);
        } finally {
            http.disconnect();
        }
    }

    /** Sends the marks and transcript pages to Ragra. Returns one line per change. */
    static List<String> sync(Context context) {
        List<String> updates = new ArrayList<>();
        String token = prefs(context).getString("token", null);
        if (token == null) {
            problem(context, "Open Ragra and tap Connect Flex to finish.");
            return updates;
        }
        Page marks = fetch(context, MARKS);
        if (marks.state != State.SIGNED_IN) {
            problem(context, "Could not read Flex. Try again in a while.");
            return updates;
        }
        Page transcript = fetch(context, TRANSCRIPT);
        try {
            JSONObject reply = post("/flex/app/sync", token, new JSONObject()
                    .put("marks", marks.html)
                    .put("transcript", transcript.state == State.SIGNED_IN ? transcript.html : ""));
            int status = reply.getInt("status");
            if (status == 200) {
                JSONArray lines = reply.getJSONArray("updates");
                for (int i = 0; i < lines.length(); i++) updates.add(lines.getString(i));
                log(context, "sent to Ragra"
                        + (reply.getBoolean("marks") ? "" : ", marks page not recognised")
                        + (reply.getBoolean("transcript") ? "" : ", transcript not recognised"));
                prefs(context).edit().putLong("synced", System.currentTimeMillis()).remove("problem").apply();
                if (!reply.getBoolean("marks")) problem(context, "Ragra could not understand your marks page.");
            } else {
                if (status == 401) prefs(context).edit().remove("token").apply();
                problem(context, reply.optString("error", "Ragra error " + status));
            }
        } catch (Exception e) {
            problem(context, "Could not reach Ragra. Check your internet.");
        }
        return updates;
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

    /** Something the user should see; a successful sync clears it. */
    static void problem(Context context, String line) {
        prefs(context).edit().putString("problem", line).apply();
        log(context, line);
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
