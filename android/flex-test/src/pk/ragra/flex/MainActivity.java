package pk.ragra.flex;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.widget.ImageView;
import android.widget.Toast;

import androidx.browser.customtabs.CustomTabColorSchemeParams;
import androidx.browser.customtabs.CustomTabsClient;
import androidx.browser.customtabs.CustomTabsService;
import androidx.browser.customtabs.CustomTabsServiceConnection;
import androidx.browser.customtabs.CustomTabsSession;
import androidx.browser.trusted.TrustedWebActivityIntentBuilder;

import com.google.androidbrowserhelper.trusted.SharedPreferencesTokenStore;
import com.google.androidbrowserhelper.trusted.splashscreens.PwaWrapperSplashScreenStrategy;

/**
 * The Ragra icon: shows the Ragra website full screen, so every change to the site
 * is in the app at once. The page is drawn by the phone's own browser (a Trusted
 * Web Activity) because Google refuses sign-in inside an ordinary WebView. It is
 * full screen only while the site's /.well-known/assetlinks.json names this app;
 * otherwise the browser shows an address bar on top.
 */
public class MainActivity extends Activity {
    private static final int BLUE = Color.rgb(37, 99, 235);
    private static final String CHROME = "com.android.chrome";
    /** Matches the fade the website's own opening animation ends with. */
    private static final int FADE_MS = 350;
    private static final String FILES = "pk.ragra.flex.fileprovider";

    private CustomTabsServiceConnection connection;
    private PwaWrapperSplashScreenStrategy splash;
    private boolean shown;

    /** An intent that starts Ragra afresh on one of its own pages. */
    static Intent open(Context context, String path) {
        return new Intent(context, MainActivity.class).setData(Uri.parse("ragra:" + path))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
    }

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (saved != null && saved.getBoolean("shown")) {
            shown = true; // rebuilt underneath the page, which is still there
            return;
        }
        // ?appv= tells the site which app this is, so it can offer an update when a newer
        // one has been published. An app too old to send it counts as out of date. Not
        // ?app=, which the Profile page already uses for the alerts question.
        Uri page = Uri.parse(Flex.RAGRA + path(getIntent().getData()))
                .buildUpon().appendQueryParameter("appv", String.valueOf(versionCode())).build();
        String browser = browser();
        if (browser == null) {
            openInBrowser(page);
            return;
        }
        final TrustedWebActivityIntentBuilder twa = new TrustedWebActivityIntentBuilder(page)
                .setDefaultColorSchemeParams(new CustomTabColorSchemeParams.Builder()
                        .setToolbarColor(BLUE).build());
        // Lend the opening screen to the browser, which keeps it up until the page is ready.
        // Without it the browser shows a blank white window for as long as the server takes
        // to answer, in between our opening screen and the site's own one.
        // The logo alone, centred on the blue: the browser is sent a picture the size of the
        // drawable, so the full-screen @drawable/splash would arrive as a 120dp square and be
        // stretched over the whole screen.
        splash = new PwaWrapperSplashScreenStrategy(
                this, R.drawable.splash_logo, BLUE, ImageView.ScaleType.CENTER, null, FADE_MS, FILES);
        splash.onTwaLaunchInitiated(browser, twa);
        connection = new CustomTabsServiceConnection() {
            @Override
            public void onCustomTabsServiceConnected(ComponentName name, CustomTabsClient client) {
                if (shown || isFinishing()) return;
                client.warmup(0);
                final CustomTabsSession session = client.newSession(null);
                if (session == null) {
                    openInBrowser(page);
                    return;
                }
                session.validateRelationship(
                        CustomTabsService.RELATION_HANDLE_ALL_URLS, Uri.parse(Flex.RAGRA), null);
                // Only this browser may show alerts in our name.
                new SharedPreferencesTokenStore(MainActivity.this).setVerifiedProvider(browser, getPackageManager());
                shown = true;
                // Sends the opening screen over, then launches once the browser has it.
                splash.configureTwaBuilder(twa, session, new Runnable() {
                    @Override
                    public void run() {
                        if (isFinishing()) return;
                        twa.build(session).launchTrustedWebActivity(MainActivity.this);
                    }
                });
            }

            @Override
            public void onServiceDisconnected(ComponentName name) {
            }
        };
        if (!CustomTabsClient.bindCustomTabsService(this, browser, connection)) openInBrowser(page);
    }

    /** This app's versionCode, or 0 if the phone will not say. */
    private int versionCode() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionCode;
        } catch (PackageManager.NameNotFoundException e) {
            return 0; // cannot happen for our own package
        }
    }

    /** Only a path of our own site; anything else opens Home. */
    private static String path(Uri data) {
        if (data != null && data.toString().startsWith(Flex.RAGRA + "/")) {
            return data.toString().substring(Flex.RAGRA.length()); // a tapped alert or link
        }
        String path = data == null || !"ragra".equals(data.getScheme()) ? "/" : data.getSchemeSpecificPart();
        return path != null && path.startsWith("/") && !path.startsWith("//") ? path : "/";
    }

    /** The person's own browser if it can show Ragra full screen, else Chrome, else any that can. */
    private String browser() {
        PackageManager packages = getPackageManager();
        Intent service = new Intent(CustomTabsService.ACTION_CUSTOM_TABS_CONNECTION)
                .addCategory(CustomTabsService.TRUSTED_WEB_ACTIVITY_CATEGORY);
        ResolveInfo usual = packages.resolveActivity(
                new Intent(Intent.ACTION_VIEW, Uri.parse("https://example.com")), PackageManager.MATCH_DEFAULT_ONLY);
        String found = null;
        for (ResolveInfo each : packages.queryIntentServices(service, PackageManager.GET_RESOLVED_FILTER)) {
            String name = each.serviceInfo.packageName;
            if (usual != null && name.equals(usual.activityInfo.packageName)) return name;
            if (found == null || CHROME.equals(name)) found = name;
        }
        return found;
    }

    private void openInBrowser(Uri page) {
        try {
            // The selector asks for a browser: Ragra's own links would otherwise come straight back here.
            Intent view = new Intent(Intent.ACTION_VIEW, page).addCategory(Intent.CATEGORY_BROWSABLE);
            view.setSelector(new Intent(Intent.ACTION_VIEW, Uri.fromParts("https", "", null))
                    .addCategory(Intent.CATEGORY_BROWSABLE));
            startActivity(view);
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, "Ragra needs a browser such as Chrome", Toast.LENGTH_LONG).show();
        }
        finish();
    }

    @Override
    protected void onRestart() {
        super.onRestart();
        if (shown) finish(); // Back from the first page: leave, do not stop on a blank screen
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        out.putBoolean("shown", shown);
    }

    @Override
    public void onEnterAnimationComplete() {
        super.onEnterAnimationComplete();
        if (splash != null) splash.onActivityEnterAnimationComplete();
    }

    @Override
    protected void onDestroy() {
        if (splash != null) splash.destroy();
        if (connection != null) {
            try {
                unbindService(connection);
            } catch (IllegalArgumentException e) {
                // it never got bound
            }
        }
        super.onDestroy();
    }
}
