package pk.ragra.flex;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.text.format.DateUtils;
import android.view.Gravity;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

/**
 * Opened by the Connect Flex button on Ragra: confirm the account, sign in on the
 * real Flex page, and go back to Ragra. Opened by itself it shows one status and
 * the one button that makes sense.
 */
public class MainActivity extends Activity {
    private static final int BLUE = Color.rgb(37, 99, 235);

    private WebView web;
    private LinearLayout status;
    private TextView headline, detail;
    private Button main, open, disconnect;
    private boolean checking, busy, fromRagra;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setFitsSystemWindows(true);

        web = new WebView(this);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true); // Flex's captcha needs it
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                // The app only ever shows Flex itself; frames (the captcha) are left alone.
                Uri url = request.getUrl();
                return request.isForMainFrame()
                        && !("https".equals(url.getScheme()) && Flex.HOST.equals(url.getHost()));
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                String path = String.valueOf(Uri.parse(url).getPath()).toLowerCase(java.util.Locale.ROOT);
                if (Flex.HOST.equals(Uri.parse(url).getHost()) && !path.startsWith("/login") && path.length() > 1) {
                    signedIn();
                }
            }
        });
        web.setVisibility(View.GONE);
        root.addView(web, new LinearLayout.LayoutParams(-1, 0, 1));

        int pad = dp(24);
        status = new LinearLayout(this);
        status.setOrientation(LinearLayout.VERTICAL);
        status.setGravity(Gravity.CENTER_VERTICAL);
        status.setPadding(pad, pad, pad, pad);
        headline = new TextView(this);
        headline.setTextSize(24);
        headline.setTextColor(Color.rgb(15, 30, 69));
        // Hold the headline to read the log when something goes wrong.
        headline.setOnLongClickListener(v -> {
            new AlertDialog.Builder(this).setTitle("Details")
                    .setMessage(Flex.prefs(this).getString("log", "")).show();
            return true;
        });
        detail = new TextView(this);
        detail.setTextSize(16);
        detail.setPadding(0, dp(8), 0, pad);
        main = button();
        main.setTextColor(Color.WHITE);
        main.setBackgroundTintList(ColorStateList.valueOf(BLUE));
        open = button();
        open.setText("Open Ragra");
        open.setOnClickListener(v -> openRagra());
        disconnect = button();
        disconnect.setText("Disconnect");
        disconnect.setOnClickListener(v -> new AlertDialog.Builder(this)
                .setMessage("Stop checking Flex on this phone? Marks already in Ragra stay there.")
                .setPositiveButton("Disconnect", (d, w) -> disconnect())
                .setNegativeButton("Cancel", null).show());
        for (View v : new View[] {headline, detail, main, open, disconnect}) {
            status.addView(v, new LinearLayout.LayoutParams(-1, -2));
        }
        root.addView(status, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(root);

        // Reopening from the recent apps list repeats the old link; its code is spent.
        if (saved == null && (getIntent().getFlags() & Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) == 0) {
            handle(getIntent());
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        handle(intent);
    }

    @Override
    protected void onResume() {
        super.onResume();
        show();
    }

    @Override
    public void onBackPressed() {
        if (web.getVisibility() == View.VISIBLE) showStatus();
        else super.onBackPressed();
    }

    private int dp(int size) {
        return Math.round(size * getResources().getDisplayMetrics().density);
    }

    private Button button() {
        Button b = new Button(this);
        b.setAllCaps(false);
        b.setTextSize(16);
        return b;
    }

    private void show() {
        SharedPreferences prefs = Flex.prefs(this);
        boolean linked = prefs.getString("token", null) != null;
        boolean connected = linked && prefs.getString("cookie", null) != null;
        String account = prefs.getString("account", "");
        long synced = prefs.getLong("synced", 0);
        String text;
        if (connected) {
            headline.setText("Connected");
            text = (synced == 0 ? "Not checked yet" : "Last checked " + DateUtils.getRelativeTimeSpanString(
                    synced, System.currentTimeMillis(), DateUtils.MINUTE_IN_MILLIS))
                    + (account.isEmpty() ? "" : "\n" + account);
            main.setText("Check now");
            main.setOnClickListener(v -> checkNow());
        } else if (linked) {
            headline.setText("Sign in to Flex");
            text = "Ragra checks your marks while you stay signed in.";
            main.setText("Sign in to Flex");
            main.setOnClickListener(v -> signIn());
        } else {
            headline.setText("Not connected");
            text = "Open Ragra and tap Connect Flex.";
            main.setText("Open Ragra");
            main.setOnClickListener(v -> openRagra());
        }
        String problem = prefs.getString("problem", "");
        detail.setText(busy ? "Please wait…" : problem.isEmpty() ? text : text + "\n\n" + problem);
        main.setEnabled(!busy);
        disconnect.setEnabled(!busy);
        open.setVisibility(linked ? View.VISIBLE : View.GONE);
        disconnect.setVisibility(linked ? View.VISIBLE : View.GONE);
    }

    private void setBusy(boolean now) {
        busy = now;
        show();
    }

    private void showStatus() {
        web.setVisibility(View.GONE);
        status.setVisibility(View.VISIBLE);
        show();
    }

    private void openRagra() {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(Flex.RAGRA + "/flex")));
        } catch (android.content.ActivityNotFoundException e) {
            Toast.makeText(this, "Open " + Flex.RAGRA + " in your browser", Toast.LENGTH_LONG).show();
        }
    }

    // --- Connecting from Ragra ---

    private void handle(Intent intent) {
        Uri link = intent.getData();
        String code = link == null || !"ragraflex".equals(link.getScheme()) ? null : link.getQueryParameter("code");
        if (code == null || busy) return;
        showStatus();
        setBusy(true);
        new Thread(() -> {
            String account = null;
            try {
                JSONObject reply = Flex.post("/flex/app/account", null, new JSONObject().put("code", code));
                if (reply.getInt("status") == 200) account = reply.getString("account");
                else Flex.problem(this, reply.optString("error", "Ragra error " + reply.getInt("status")));
            } catch (Exception e) {
                Flex.problem(this, "Could not reach Ragra. Check your internet.");
            }
            String found = account;
            runOnUiThread(() -> {
                setBusy(false);
                if (found != null && !isFinishing()) confirm(code, found);
            });
        }).start();
    }

    /**
     * Any web page can open this app with a code of its own, so the account, which
     * comes from Ragra and not from the link, is always shown before marks go to it.
     */
    private void confirm(String code, String account) {
        new AlertDialog.Builder(this)
                .setTitle("Connect Flex to this Ragra account?")
                .setMessage(account + "\n\nYour marks and grades will show there.")
                .setPositiveButton("Connect", (d, w) -> link(code, account))
                .setNegativeButton("Cancel", null)
                .show();
    }

    private void link(String code, String account) {
        setBusy(true);
        new Thread(() -> {
            boolean linked = false;
            try {
                JSONObject reply = Flex.post("/flex/app/link", null, new JSONObject().put("code", code));
                if (reply.getInt("status") == 200) {
                    save(account, reply.getString("token"));
                    Flex.log(this, "linked to Ragra");
                    linked = true;
                } else {
                    Flex.problem(this, reply.optString("error", "Ragra error " + reply.getInt("status")));
                }
            } catch (Exception e) {
                Flex.problem(this, "Could not reach Ragra. Check your internet.");
            }
            boolean signedIn = linked && Flex.check(this) == Flex.State.SIGNED_IN;
            boolean ok = linked;
            runOnUiThread(() -> {
                setBusy(false);
                if (!ok) return;
                fromRagra = true;
                askForAlerts();
                if (signedIn) syncAndReturn();
                else signIn();
            });
        }).start();
    }

    private void save(String account, String token) {
        synchronized (CheckJob.class) { // a running check would write the old cookie back
            SharedPreferences prefs = Flex.prefs(this);
            SharedPreferences.Editor edit = prefs.edit();
            // Another Ragra account may mean another student: never send it the old sign-in's marks.
            if (!account.equals(prefs.getString("account", null))) {
                edit.remove("cookie").remove("since").remove("synced");
                CookieManager.getInstance().removeAllCookies(null);
                CheckJob.stop(this);
            }
            edit.putString("token", token).putString("account", account).remove("problem").apply();
        }
    }

    private void askForAlerts() {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
    }

    private void signIn() {
        web.setVisibility(View.VISIBLE);
        status.setVisibility(View.GONE);
        web.loadUrl(Flex.LOGIN);
    }

    /** Keeps the session cookie, never the password, then proves it works before saying so. */
    private void signedIn() {
        String cookie = CookieManager.getInstance().getCookie(Flex.MARKS);
        if (cookie == null || checking || web.getVisibility() != View.VISIBLE) return;
        checking = true;
        Flex.prefs(this).edit().putString("cookie", cookie).apply();
        new Thread(() -> {
            Flex.State state = Flex.check(getApplicationContext());
            runOnUiThread(() -> {
                checking = false;
                if (state == Flex.State.SIGNED_IN) {
                    Flex.prefs(this).edit().putLong("since", System.currentTimeMillis()).apply();
                    Flex.log(this, "connected");
                    web.loadUrl("about:blank");
                    showStatus();
                    syncAndReturn();
                } else {
                    Flex.prefs(this).edit().remove("cookie").apply();
                    Toast.makeText(this, "Could not read the marks page yet", Toast.LENGTH_LONG).show();
                }
            });
        }).start();
    }

    /** Sends the marks, then goes back to Ragra unless there is a problem to read here. */
    private void syncAndReturn() {
        setBusy(true);
        CheckJob.start(this);
        new Thread(() -> {
            Flex.sync(getApplicationContext());
            runOnUiThread(() -> {
                setBusy(false);
                if (!Flex.prefs(this).getString("problem", "").isEmpty()) return;
                Toast.makeText(this, "Flex connected", Toast.LENGTH_LONG).show();
                // Closing returns to the browser that opened us, where the user is signed in.
                if (fromRagra) finish();
                else openRagra();
            });
        }).start();
    }

    private void checkNow() {
        setBusy(true);
        new Thread(() -> {
            if (CheckJob.run(getApplicationContext()) == Flex.State.UNKNOWN) {
                Flex.problem(this, "Could not reach Flex. Check your internet.");
            }
            runOnUiThread(() -> setBusy(false));
        }).start();
    }

    private void disconnect() {
        CheckJob.stop(this);
        CookieManager.getInstance().removeAllCookies(null);
        web.loadUrl("about:blank");
        Flex.prefs(this).edit().clear().apply();
        showStatus();
    }
}
