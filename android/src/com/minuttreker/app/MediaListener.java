package com.minuttreker.app;

import android.content.ComponentName;
import android.media.MediaMetadata;
import android.media.session.MediaController;
import android.media.session.MediaSessionManager;
import android.media.session.PlaybackState;
import android.os.Handler;
import android.os.Looper;
import android.service.notification.NotificationListenerService;
import android.util.Log;

import java.util.ArrayList;
import java.util.List;

/**
 * Точный учёт на телефоне. Android показывает чужие медиа-сессии только приложениям с доступом
 * к уведомлениям, поэтому это NotificationListenerService. Сами уведомления не читаются —
 * нужны только сессии приложения Яндекс Музыки: играет / пауза / сменился трек.
 */
public final class MediaListener extends NotificationListenerService {
    private static final String YANDEX_MUSIC = "ru.yandex.music";
    private static final long FLUSH_MS = 15_000;  // как часто сохранять растущий отрезок
    /** Доступ к уведомлениям есть и сервис подключён — учёт по звуку (MusicWatch) тогда молчит. */
    static volatile boolean connected;
    // Подавляем запасной счётчик только когда действительно записываем трек.
    static volatile boolean recordingTrack;

    private MediaSessionManager sessions;
    private Backend backend;
    private Handler handler;
    private final List<MediaController> controllers = new ArrayList<>();
    private final MediaSessionManager.OnActiveSessionsChangedListener onSessions = this::attach;

    private final Runnable flusher = new Runnable() {
        @Override
        public void run() {
            refresh(); // перечитываем состояние: пропущенное событие паузы не добавляет часы
            backend.recorder.flush(Backend.now());
            handler.removeCallbacks(this);
            handler.postDelayed(this, FLUSH_MS);
        }
    };

    private final MediaController.Callback callback = new MediaController.Callback() {
        @Override
        public void onPlaybackStateChanged(PlaybackState state) {
            refresh();
        }

        @Override
        public void onMetadataChanged(MediaMetadata metadata) {
            refresh();
        }

        @Override
        public void onSessionDestroyed() {
            try {
                attach(sessions.getActiveSessions(new ComponentName(MediaListener.this, MediaListener.class)));
            } catch (RuntimeException e) {
                backend.resetTrack(Backend.now());
                recordingTrack = false;
            }
        }
    };

    @Override
    public void onListenerConnected() {
        CrashLog.install(this);
        backend = Backend.get(this);
        // Android может переподключить слушатель независимо от BOOT_COMPLETED.
        // Фоновый старт разрешён при снятой оптимизации батареи; без этого не пытаемся обходить запрет.
        if (backend.soundEnabled() && !MusicWatch.running && backend.batteryUnrestricted()) {
            try {
                StartupLog.event(this, "Восстановление службы при подключении Android к медиа-сессиям");
                MusicWatch.start(this);
            } catch (RuntimeException e) {
                StartupLog.event(this, "Ошибка восстановления: " + e.getClass().getSimpleName());
                CrashLog.record("Восстановление через медиа-сессии", e);
            }
        }
        if (handler != null) handler.removeCallbacks(flusher);
        handler = new Handler(Looper.getMainLooper());
        sessions = getSystemService(MediaSessionManager.class);
        ComponentName me = new ComponentName(this, MediaListener.class);
        try {
            sessions.addOnActiveSessionsChangedListener(onSessions, me);
            attach(sessions.getActiveSessions(me));
            connected = true;
        } catch (SecurityException e) {
            connected = false;
            recordingTrack = false;
            Log.w("MinutTreker", "Нет доступа к медиа-сессиям", e);
        }
    }

    @Override
    public void onListenerDisconnected() {
        connected = false;
        recordingTrack = false;
        if (sessions != null) sessions.removeOnActiveSessionsChangedListener(onSessions);
        detach();
        if (backend != null) {
            backend.resetTrack(Backend.now());
            backend.setNow("closed", "", "");
        }
        if (handler != null) handler.removeCallbacks(flusher);
    }

    private void attach(List<MediaController> active) {
        detach();
        if (active != null) {
            for (MediaController c : active) {
                if (c.getPackageName() != null && c.getPackageName().startsWith(YANDEX_MUSIC)) {
                    c.registerCallback(callback, handler);
                    controllers.add(c);
                }
            }
        }
        refresh();
    }

    private void detach() {
        for (MediaController c : controllers) c.unregisterCallback(callback);
        controllers.clear();
    }

    /** Смотрит, что сейчас в Яндекс Музыке, и передаёт в Recorder. Ошибка не должна ронять приложение. */
    private void refresh() {
        try {
            update();
        } catch (Throwable e) {
            recordingTrack = false;
            if (backend != null) backend.resetTrack(Backend.now());
            CrashLog.record("Учёт на телефоне", e);
        }
    }

    private void update() {
        double now = Backend.now();
        MediaController playing = null, any = null;
        for (MediaController c : controllers) {
            PlaybackState st = c.getPlaybackState();
            if (st != null && st.getState() == PlaybackState.STATE_PLAYING) playing = c;
            any = c;
        }
        MediaController c = playing != null ? playing : any;
        if (c == null) {
            recordingTrack = false;
            backend.resetTrack(now);
            backend.setNow("closed", "", "");
            handler.removeCallbacks(flusher);
            return;
        }
        MediaMetadata md = c.getMetadata();
        String title = md == null || md.getString(MediaMetadata.METADATA_KEY_TITLE) == null
                ? "" : md.getString(MediaMetadata.METADATA_KEY_TITLE).trim();
        String artist = md == null || md.getString(MediaMetadata.METADATA_KEY_ARTIST) == null
                ? "" : md.getString(MediaMetadata.METADATA_KEY_ARTIST).trim();
        boolean isPlaying = playing != null;
        backend.observeTrack(isPlaying, title, artist, now);
        backend.setNow(isPlaying ? "playing" : title.isEmpty() ? "closed" : "paused", title, artist);
        handler.removeCallbacks(flusher);
        if (isPlaying) handler.postDelayed(flusher, FLUSH_MS);
    }
}
