package com.minuttreker.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.media.AudioAttributes;
import android.media.AudioManager;
import android.media.AudioPlaybackConfiguration;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;

import java.util.List;

/**
 * Учёт по звуку: раз в 2 секунды смотрит, играет ли на телефоне музыка, и пишет время в базу.
 * Особых разрешений не нужно — Android сообщает любому приложению, что звучит, но не говорит,
 * какое приложение и какой трек. Видео и подкасты не считаются (тип звука «фильм» и «речь»).
 * Если дан доступ к уведомлениям, точнее считает MediaListener — тогда здесь пропускаем.
 */
public final class MusicWatch extends Service {
    private static final int NOTIFICATION_ID = 7;
    private static final String CHANNEL = "watch";
    private static final long TICK_MS = 2_000;
    private static final double FLUSH_S = 15;  // как часто сохранять растущий отрезок
    private static final double MAX_GAP_S = 30;  // дольше без проверок (телефон спал) — разрыв отрезка

    static volatile boolean running;
    static volatile boolean playing;

    private Handler handler;
    private AudioManager audio;
    private Backend backend;
    private double lastOn;  // когда последний раз слышали музыку
    private double lastFlush;

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            check();
            handler.postDelayed(this, TICK_MS);
        }
    };

    static void start(Context ctx) {
        Intent i = new Intent(ctx, MusicWatch.class);
        if (Build.VERSION.SDK_INT >= 26) ctx.startForegroundService(i);
        else ctx.startService(i);
    }

    static void stop(Context ctx) {
        ctx.stopService(new Intent(ctx, MusicWatch.class));
    }

    @Override
    public void onCreate() {
        super.onCreate();
        CrashLog.install(this);
        backend = Backend.get(this);
        audio = getSystemService(AudioManager.class);
        handler = new Handler(Looper.getMainLooper());
        startInForeground();
        running = true;
        handler.post(tick);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        return START_STICKY;  // система убила — перезапустит
    }

    @Override
    public void onDestroy() {
        handler.removeCallbacks(tick);
        if (lastOn > 0) backend.soundRecorder.close(lastOn);
        running = false;
        playing = false;
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private void check() {
        try {
            double now = Backend.now();
            boolean on = !MediaListener.connected && isMusicPlaying();
            if (on) {
                if (lastOn > 0 && now - lastOn > MAX_GAP_S) backend.soundRecorder.close(lastOn);
                backend.soundRecorder.observe(true, "", "", now);
                lastOn = now;
                if (now - lastFlush >= FLUSH_S) {
                    backend.soundRecorder.flush(now);
                    lastFlush = now;
                }
            } else if (lastOn > 0) {
                backend.soundRecorder.close(lastOn);  // закрываем по последней секунде, когда музыка ещё играла
                lastOn = 0;
            }
            playing = on;
        } catch (Throwable e) {
            CrashLog.record("Учёт по звуку", e);
        }
    }

    /** Играет ли сейчас музыка: медиа-звук в состоянии «играет», не фильм и не речь. */
    private boolean isMusicPlaying() {
        if (!audio.isMusicActive()) return false;
        List<AudioPlaybackConfiguration> configs = audio.getActivePlaybackConfigurations();
        if (configs.isEmpty()) return true;  // подробностей нет — верим isMusicActive
        for (AudioPlaybackConfiguration c : configs) {
            AudioAttributes a = c.getAudioAttributes();
            if (a.getUsage() != AudioAttributes.USAGE_MEDIA) continue;
            // Состояние плеера есть только в toString(): «state:started» — играет, остальное — пауза/стоп.
            String s = c.toString();
            if (s.contains("state:") && !s.contains("state:started")) continue;
            int type = a.getContentType();
            if (type == AudioAttributes.CONTENT_TYPE_MUSIC || type == AudioAttributes.CONTENT_TYPE_UNKNOWN) return true;
        }
        return false;
    }

    private void startInForeground() {
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (Build.VERSION.SDK_INT >= 26 && nm != null) {
            NotificationChannel ch = new NotificationChannel(CHANNEL, "Учёт минут", NotificationManager.IMPORTANCE_MIN);
            ch.setShowBadge(false);
            nm.createNotificationChannel(ch);
        }
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification.Builder b = Build.VERSION.SDK_INT >= 26 ? new Notification.Builder(this, CHANNEL)
                : new Notification.Builder(this);
        Notification n = b.setSmallIcon(R.drawable.ic_logo_bars)
                .setContentTitle("MinutTreker считает минуты")
                .setContentText("Время, пока на телефоне играет музыка")
                .setContentIntent(open)
                .setOngoing(true)
                .build();
        if (Build.VERSION.SDK_INT >= 34) startForeground(NOTIFICATION_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        else startForeground(NOTIFICATION_ID, n);
    }
}
