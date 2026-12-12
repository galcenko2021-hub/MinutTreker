package com.minuttreker.app;

import android.app.ActivityManager;
import android.app.ApplicationExitInfo;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/** Небольшой журнал жизненного цикла, сохраняемый между запусками; без токенов и данных треков. */
final class StartupLog {
    private static SharedPreferences prefs(Context ctx) {
        return ctx.getSharedPreferences("startup", Context.MODE_PRIVATE);
    }

    static synchronized void event(Context ctx, String message) {
        SharedPreferences p = prefs(ctx);
        String old = p.getString("events", "");
        String[] lines = old.isEmpty() ? new String[0] : old.split("\n");
        StringBuilder text = new StringBuilder();
        for (int i = Math.max(0, lines.length - 11); i < lines.length; i++) text.append(lines[i]).append('\n');
        text.append(new SimpleDateFormat("dd.MM HH:mm:ss", Locale.ROOT).format(new Date()))
                .append(" — ").append(message);
        // Receiver может завершиться сразу после возврата; запись должна уже находиться на диске.
        p.edit().putString("events", text.toString()).commit();
    }

    static void previousExit(Context ctx) {
        if (Build.VERSION.SDK_INT < 30) return;
        try {
            ActivityManager am = ctx.getSystemService(ActivityManager.class);
            List<ApplicationExitInfo> exits = am.getHistoricalProcessExitReasons(null, 0, 1);
            if (exits.isEmpty()) return;
            ApplicationExitInfo exit = exits.get(0);
            SharedPreferences p = prefs(ctx);
            if (exit.getTimestamp() <= p.getLong("exit_time", 0)) return;
            p.edit().putLong("exit_time", exit.getTimestamp()).apply();
            String reason;
            switch (exit.getReason()) {
                case ApplicationExitInfo.REASON_LOW_MEMORY: reason = "нехватка памяти"; break;
                case ApplicationExitInfo.REASON_CRASH:
                case ApplicationExitInfo.REASON_CRASH_NATIVE: reason = "сбой приложения"; break;
                case ApplicationExitInfo.REASON_ANR: reason = "приложение не отвечало"; break;
                case ApplicationExitInfo.REASON_USER_REQUESTED: reason = "остановка по запросу пользователя или системы"; break;
                default: reason = "код Android " + exit.getReason();
            }
            event(ctx, "Предыдущее завершение: " + reason + " ("
                    + new SimpleDateFormat("dd.MM HH:mm:ss", Locale.ROOT).format(new Date(exit.getTimestamp())) + ")");
        } catch (RuntimeException ignored) {
            // Некоторые прошивки не предоставляют историю завершений.
        }
    }

    static String report(Context ctx) {
        return prefs(ctx).getString("events", "");
    }
}
