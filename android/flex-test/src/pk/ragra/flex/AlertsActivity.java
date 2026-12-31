package pk.ragra.flex;

import android.Manifest;
import android.app.Activity;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;

/**
 * The Allow button on Ragra's Profile page (ragraflex://alerts). Shows Android's own
 * "Allow Ragra to send notifications?" question, or Ragra's notification settings when
 * Android will not ask again. Once allowed, Ragra opens afresh so the browser notices,
 * and the page finishes turning alerts on.
 */
public class AlertsActivity extends Activity {
    private boolean inSettings;
    private boolean left;
    private boolean askedBefore;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (saved != null) {
            inSettings = saved.getBoolean("inSettings");
            left = inSettings;
            askedBefore = saved.getBoolean("askedBefore");
            return; // an open question or settings page reports back by itself
        }
        if (allowed()) {
            finishUp();
        } else if (Build.VERSION.SDK_INT >= 33 && !getSystemService(NotificationManager.class).areNotificationsEnabled()) {
            askedBefore = shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS);
            requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 1);
        } else {
            openSettings();
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        if (results.length == 0) {
            finish(); // interrupted, not answered
            return;
        }
        boolean mayAskAgain = Build.VERSION.SDK_INT >= 33
                && shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS);
        // Refused without "may ask again" before or after: Android never showed the question.
        if (allowed() || askedBefore || mayAskAgain) finishUp();
        else openSettings();
    }

    private void openSettings() {
        inSettings = true;
        try {
            startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
        } catch (ActivityNotFoundException e) {
            startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.fromParts("package", getPackageName(), null)));
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (inSettings) left = true;
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (inSettings && left) finishUp(); // back from the settings page
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        out.putBoolean("inSettings", inSettings);
        out.putBoolean("askedBefore", askedBefore);
    }

    private void finishUp() {
        if (isFinishing()) return;
        if (allowed()) startActivity(MainActivity.open(this, "/account?alerts=ok"));
        finish();
    }

    /** Allowed for Ragra as a whole, and the site's own alerts are not switched off in it. */
    private boolean allowed() {
        NotificationManager manager = getSystemService(NotificationManager.class);
        if (!manager.areNotificationsEnabled()) return false;
        for (NotificationChannel channel : manager.getNotificationChannels()) {
            if (!"flex".equals(channel.getId())
                    && channel.getImportance() == NotificationManager.IMPORTANCE_NONE) return false;
        }
        return true;
    }
}
