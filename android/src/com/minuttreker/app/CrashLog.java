package com.minuttreker.app;

import android.content.Context;
import android.os.Build;
import android.util.Log;

import java.io.File;
import java.io.FileOutputStream;
import java.io.PrintWriter;
import java.io.StringWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/**
 * Записывает ошибки в файл, чтобы при следующем запуске показать их пользователю:
 * логи телефона без компьютера не достать, а текст ошибки можно скопировать и прислать.
 */
final class CrashLog implements Thread.UncaughtExceptionHandler {
    private static final String FILE = "crash.txt";
    private static Context app;
    private final Thread.UncaughtExceptionHandler next;

    private CrashLog(Thread.UncaughtExceptionHandler next) {
        this.next = next;
    }

    static synchronized void install(Context ctx) {
        app = ctx.getApplicationContext();
        Thread.UncaughtExceptionHandler current = Thread.getDefaultUncaughtExceptionHandler();
        if (!(current instanceof CrashLog)) Thread.setDefaultUncaughtExceptionHandler(new CrashLog(current));
    }

    @Override
    public void uncaughtException(Thread t, Throwable e) {
        record("Сбой в потоке " + t.getName(), e);
        if (next != null) next.uncaughtException(t, e);
    }

    /** Сохраняет ошибку (и при падении приложения, и когда её удалось перехватить). */
    static synchronized void record(String where, Throwable e) {
        Log.e("MinutTreker", where, e);
        if (app == null) return;
        StringWriter sw = new StringWriter();
        PrintWriter pw = new PrintWriter(sw);
        pw.println(new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.ROOT).format(new Date()) + " — " + where);
        pw.println("MinutTreker " + version() + ", Android " + Build.VERSION.RELEASE
                + " (API " + Build.VERSION.SDK_INT + "), " + Build.MANUFACTURER + " " + Build.MODEL);
        e.printStackTrace(pw);
        pw.println();
        try (FileOutputStream out = new FileOutputStream(new File(app.getFilesDir(), FILE), true)) {
            out.write(sw.toString().getBytes(StandardCharsets.UTF_8));
        } catch (Exception ignored) {
            // нечего делать: записать ошибку не удалось
        }
    }

    /** Текст сохранённых ошибок (и очистка файла) — показываем один раз. */
    static String takeReport(Context ctx) {
        File f = new File(ctx.getFilesDir(), FILE);
        if (!f.exists()) return "";
        try {
            String text = new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8);
            return text.length() > 6000 ? text.substring(text.length() - 6000) : text;
        } catch (Exception e) {
            return "";
        } finally {
            //noinspection ResultOfMethodCallIgnored
            f.delete();
        }
    }

    private static String version() {
        try {
            return app.getPackageManager().getPackageInfo(app.getPackageName(), 0).versionName;
        } catch (Exception e) {
            return "?";
        }
    }
}
