package pk.ragra.flex;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;

/** Checks Flex about every 15 minutes, the shortest period Android allows. */
public class CheckJob extends JobService {
    private static final int ID = 1;

    static void start(Context context) {
        JobInfo job = new JobInfo.Builder(ID, new ComponentName(context, CheckJob.class))
                .setPeriodic(15 * 60 * 1000L)
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPersisted(true)
                .build();
        context.getSystemService(JobScheduler.class).schedule(job);
    }

    static void stop(Context context) {
        context.getSystemService(JobScheduler.class).cancel(ID);
    }

    @Override
    public boolean onStartJob(JobParameters params) {
        new Thread(() -> {
            run(getApplicationContext());
            jobFinished(params, false);
        }).start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return false;
    }

    static synchronized Flex.State run(Context context) {
        if (Flex.prefs(context).getString("cookie", null) == null) return Flex.State.SIGNED_OUT;
        Flex.State state = Flex.check(context);
        String lasted = Flex.lasted(context);
        if (state == Flex.State.SIGNED_IN) {
            Flex.log(context, "signed in (" + lasted + ")");
            for (String line : Flex.sync(context)) notify(context, line.hashCode(), line, "Tap to see it in Ragra.",
                    MainActivity.open(context, "/flex"));
        } else if (state == Flex.State.UNKNOWN) {
            Flex.log(context, "could not check");
        } else {
            Flex.log(context, "SIGNED OUT after " + lasted);
            Flex.prefs(context).edit().remove("cookie").apply();
            stop(context);
            notify(context, ID, "Flex signed out", "Tap to sign in again.",
                    new Intent(context, FlexActivity.class));
        }
        return state;
    }

    private static void notify(Context context, int id, String title, String text, Intent tap) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        manager.createNotificationChannel(
                new NotificationChannel("flex", "Flex updates", NotificationManager.IMPORTANCE_HIGH));
        PendingIntent open = PendingIntent.getActivity(context, 0, tap, PendingIntent.FLAG_IMMUTABLE);
        manager.notify(id, new Notification.Builder(context, "flex")
                .setSmallIcon(R.drawable.alert)
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(new Notification.BigTextStyle().bigText(text))
                .setContentIntent(open)
                .setAutoCancel(true)
                .build());
    }
}
