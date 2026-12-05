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
            if (Backend.get(ctx).soundEnabled()) MusicWatch.start(ctx);
        } catch (Throwable e) {
            CrashLog.record("Запуск после перезагрузки", e);
        }
    }
}
