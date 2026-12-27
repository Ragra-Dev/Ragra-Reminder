package pk.ragra.flex;

import android.Manifest;
import android.app.Activity;
import android.content.ClipData;
import android.content.ClipDescription;
import android.content.ClipboardManager;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.PersistableBundle;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

/** Test app: sign in on the real Flex page, then record how long the session lasts. */
public class MainActivity extends Activity {
    private WebView web;
    private ScrollView status;
    private TextView log;
    private boolean checking;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setFitsSystemWindows(true);

        LinearLayout bar = new LinearLayout(this);
        bar.addView(button("Connect Flex", v -> signIn()));
        bar.addView(button("Check now", v -> checkNow()));
        bar.addView(button("Copy code", v -> copyCode()));
        bar.addView(button("Disconnect", v -> disconnect()));
        root.addView(bar);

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

        status = new ScrollView(this);
        log = new TextView(this);
        log.setPadding(32, 32, 32, 32);
        log.setTextSize(15);
        status.addView(log);
        root.addView(status, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(root);

        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        show();
    }

    private Button button(String text, View.OnClickListener action) {
        Button b = new Button(this);
        b.setText(text);
        b.setTextSize(12);
        b.setOnClickListener(action);
        b.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1));
        return b;
    }

    private void show() {
        boolean connected = Flex.prefs(this).getString("cookie", null) != null;
        log.setText((connected ? "Connected for " + Flex.lasted(this) : "Not connected")
                + "\n\n" + Flex.prefs(this).getString("log", ""));
    }

    private void signIn() {
        web.setVisibility(View.VISIBLE);
        status.setVisibility(View.GONE);
        web.loadUrl(Flex.LOGIN);
    }

    private void showStatus() {
        web.setVisibility(View.GONE);
        status.setVisibility(View.VISIBLE);
        show();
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
                    CheckJob.start(this);
                    web.loadUrl("about:blank");
                    showStatus();
                } else {
                    Flex.prefs(this).edit().remove("cookie").apply();
                    Toast.makeText(this, "Could not read the marks page yet", Toast.LENGTH_LONG).show();
                }
            });
        }).start();
    }

    private void checkNow() {
        showStatus();
        new Thread(() -> {
            CheckJob.run(getApplicationContext());
            runOnUiThread(this::show);
        }).start();
    }

    /** For the server test only: whoever holds this code is signed in to Flex as you. */
    private void copyCode() {
        String cookie = Flex.prefs(this).getString("cookie", null);
        if (cookie == null) {
            Toast.makeText(this, "Connect Flex first", Toast.LENGTH_SHORT).show();
            return;
        }
        ClipData clip = ClipData.newPlainText("Flex session", cookie);
        PersistableBundle extras = new PersistableBundle();
        extras.putBoolean(Build.VERSION.SDK_INT >= 33 ? ClipDescription.EXTRA_IS_SENSITIVE
                : "android.content.extra.IS_SENSITIVE", true);
        clip.getDescription().setExtras(extras);
        getSystemService(ClipboardManager.class).setPrimaryClip(clip);
        Toast.makeText(this, "Copied. Treat it like a password.", Toast.LENGTH_LONG).show();
    }

    private void disconnect() {
        CheckJob.stop(this);
        CookieManager.getInstance().removeAllCookies(null);
        web.loadUrl("about:blank");
        Flex.prefs(this).edit().clear().apply();
        showStatus();
    }
}
