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
import android.os.PowerManager;

import java.util.List;

/**
 * Учёт по звуку: раз в 2 секунды смотрит, играет ли на телефоне музыка, и пишет время в базу.
 * Особых разрешений не нужно — Android сообщает любому приложению, что звучит, но не говорит,
 * какое приложение и какой трек. Неизвестный тип звука может принадлежать и видео.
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
    static volatile double lastCheck, lastSave;
    static volatile String lastError = "";

    private Handler handler;
    private AudioManager audio;
    private Backend backend;
    private PowerManager.WakeLock playbackLock;
    private double lastOn;  // когда последний раз слышали музыку
    private double lastFlush;
    private final AudioManager.AudioPlaybackCallback playbackChanges = new AudioManager.AudioPlaybackCallback() {
        @Override public void onPlaybackConfigChanged(List<AudioPlaybackConfiguration> configs) {
            check(); // событие паузы/старта обрабатываем сразу, не ждём очередного опроса
        }
    };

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
        // Android отсчитывает срок с startForegroundService, включая холодный старт процесса.
        // Уведомление должно появиться до базы, синхронизации и остальных зависимостей.
        try { startInForeground(); }
        catch (RuntimeException e) {
            lastError = "Android отклонил запуск службы: " + e.getClass().getSimpleName();
            StartupLog.event(this, lastError);
            CrashLog.record("Запуск службы с уведомлением", e);
            stopSelf();
            return;
        }
        StartupLog.event(this, "Служба запущена с уведомлением");
        try {
            backend = Backend.get(this);
            audio = getSystemService(AudioManager.class);
            PowerManager pm = getSystemService(PowerManager.class);
            playbackLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "MinutTreker:counting");
            playbackLock.setReferenceCounted(false);
            handler = new Handler(Looper.getMainLooper());
            try { audio.registerAudioPlaybackCallback(playbackChanges, handler); }
            catch (RuntimeException e) { lastError = "Нет событий звука; используется периодическая проверка"; }
            running = true;
            handler.post(tick);
        } catch (RuntimeException e) {
            running = false;
            lastError = "Ошибка подготовки счётчика: " + e.getClass().getSimpleName();
            StartupLog.event(this, lastError);
            CrashLog.record("Подготовка счётчика", e);
            stopSelf();
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent == null) StartupLog.event(this, "Android восстановил службу после остановки процесса");
        if (!running || backend == null || !backend.soundEnabled()) {
            stopSelf();
            return START_NOT_STICKY;
        }
        return START_STICKY;  // запрос на восстановление; система не гарантирует немедленный запуск
    }

    @Override
    public void onDestroy() {
        running = false;
        playing = false;
        if (handler != null) handler.removeCallbacks(tick);
        if (audio != null) {
            try { audio.unregisterAudioPlaybackCallback(playbackChanges); }
            catch (RuntimeException ignored) { /* Регистрация могла не завершиться. */ }
        }
        if (playbackLock != null && playbackLock.isHeld()) playbackLock.release();
        if (lastOn > 0 && backend != null) backend.soundRecorder.close(lastOn);
        StartupLog.event(this, "Служба остановлена");
        super.onDestroy();
    }

    @Override public void onTaskRemoved(Intent rootIntent) {
        StartupLog.event(this, "Окно убрано из недавних приложений");
        super.onTaskRemoved(rootIntent);
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private void check() {
        try {
            double now = Backend.now();
            lastCheck = now;
            backend.cloud.start(false);
            boolean on = !MediaListener.recordingTrack && isMusicPlaying();
            // Handler сам не будит процессор. Во время воспроизведения поддерживаем
            // опрос при погашенном экране; таймаут ограничивает удержание при сбое.
            if (on || MediaListener.recordingTrack) playbackLock.acquire(60_000);
            else if (playbackLock.isHeld()) playbackLock.release();
            if (on) {
                if (lastOn > 0 && now - lastOn > MAX_GAP_S) backend.soundRecorder.close(lastOn);
                on = backend.observeSound(true, now);
                lastOn = now;
                if (now - lastFlush >= FLUSH_S) {
                    backend.soundRecorder.flush(now);
                    lastFlush = now;
                    lastSave = now;
                }
            } else if (lastOn > 0) {
                backend.soundRecorder.close(lastOn);  // закрываем по последней секунде, когда музыка ещё играла
                lastOn = 0;
            }
            playing = on;
            lastError = "";
        } catch (Throwable e) {
            if (playbackLock != null && playbackLock.isHeld()) playbackLock.release();
            playing = false;
            lastError = "Не удалось прочитать воспроизведение: " + e.getClass().getSimpleName();
            if (lastOn > 0) backend.soundRecorder.close(lastOn);
            lastOn = 0;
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
            // Список содержит активные конфигурации. Формат toString() не является API.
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
