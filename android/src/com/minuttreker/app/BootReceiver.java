package com.minuttreker.app;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** После перезагрузки телефона снова запускает учёт по звуку (если он включён). */
public final class BootReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context ctx, Intent intent) {
        if (!Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())
                && !Intent.ACTION_MY_PACKAGE_REPLACED.equals(intent.getAction())) return;
        try {
            CrashLog.install(ctx);
            StartupLog.event(ctx, Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())
                    ? "Получено событие перезагрузки" : "Получено событие обновления");
            // Не открываем базу и не готовим сеть до startForegroundService.
            if (ctx.getSharedPreferences("minuttreker", Context.MODE_PRIVATE)
                    .getBoolean("sound_enabled", true)) MusicWatch.start(ctx);
            else StartupLog.event(ctx, "Автозапуск пропущен: подсчёт выключен");
        } catch (Throwable e) {
            StartupLog.event(ctx, "Ошибка автозапуска: " + e.getClass().getSimpleName());
            CrashLog.record("Запуск после перезагрузки", e);
        }
    }
}
