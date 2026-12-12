package com.minuttreker.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.pm.PackageManager;
import android.os.Build;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.view.Window;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.io.IOException;

/**
 * Экран приложения: мобильная версия интерфейса (web/phone.html + common.js из проекта),
 * а запросы /api/v1/... обслуживает Backend прямо в приложении — компьютер не нужен.
 */
public final class MainActivity extends Activity {
    // Домен, зарезервированный Google для локального содержимого WebView: в сеть он никогда не уходит.
    static final String HOST = "appassets.androidplatform.net";
    private static final int LIGHT_BG = 0xFFF5F3FA, DARK_BG = 0xFF120E24;
    private WebView web;
    private Backend backend;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        CrashLog.install(this);
        StartupLog.previousExit(this);
        StartupLog.event(this, "Открыто приложение");
        backend = Backend.get(this);
        applyBars(false);

        web = new WebView(this);
        web.setBackgroundColor(LIGHT_BG);
        WebSettings ws = web.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);  // тема хранится в localStorage
        ws.setAllowFileAccess(false);
        ws.setAllowContentAccess(false);
        ws.setUserAgentString(ws.getUserAgentString() + " MinutTrekerAndroid/1");  // common.js: «этот телефон»
        web.addJavascriptInterface(new Bridge(), "MinutAndroid");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (!HOST.equals(uri.getHost())) return null;  // шрифты, обложки — из интернета как есть
                try {
                    String path = uri.getPath() == null ? "/" : uri.getPath();
                    if (path.startsWith("/api/v1/")) return Api.handle(backend, request.getMethod(), uri);
                    return asset(path);
                } catch (Throwable e) {
                    CrashLog.record("Запрос " + uri.getPath(), e);
                    return Api.json(500, "{\"error\":\"internal error\"}");
                }
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (HOST.equals(uri.getHost())) return false;
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, uri));  // страница входа Яндекса — в браузере
                } catch (ActivityNotFoundException ignored) {
                    // браузера нет — остаёмся в приложении
                }
                return true;
            }
        });
        setContentView(web);
        web.loadUrl("https://" + HOST + "/phone");
        try {
            SyncJob.schedule(this);
        } catch (Throwable e) {
            CrashLog.record("Планирование фоновой загрузки", e);
        }
        startSoundWatch();
        showPreviousErrors();
    }

    /** Учёт по звуку работает, пока открыта служба с уведомлением; на Android 13+ спрашиваем право на уведомления. */
    private void startSoundWatch() {
        if (!backend.soundEnabled()) return;
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission("android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 1);
        }
        try {
            MusicWatch.start(this);
        } catch (Throwable e) {
            CrashLog.record("Запуск учёта по звуку", e);
        }
    }

    /** Если в прошлый раз что-то сломалось — показываем текст ошибки, чтобы его можно было скопировать и прислать. */
    private void showPreviousErrors() {
        String report = CrashLog.takeReport(this);
        if (report.isEmpty()) return;
        new AlertDialog.Builder(this)
                .setTitle("Что-то пошло не так")
                .setMessage("Приложение продолжает работать. Если хотите помочь исправить — "
                        + "скопируйте текст ниже и пришлите разработчику.\n\n" + report)
                .setPositiveButton("Скопировать", (d, w) -> {
                    ClipboardManager cb = getSystemService(ClipboardManager.class);
                    if (cb != null) cb.setPrimaryClip(ClipData.newPlainText("MinutTreker", report));
                })
                .setNegativeButton("Закрыть", null)
                .show();
    }

    private WebResourceResponse asset(String path) {
        String name, mime;
        switch (path) {
            case "/":
            case "/phone": name = "web/phone.html"; mime = "text/html"; break;
            case "/common.js": name = "web/common.js"; mime = "text/javascript"; break;
            case "/favicon.svg": name = "web/favicon.svg"; mime = "image/svg+xml"; break;
            default: return Api.json(404, "{\"error\":\"not found\"}");
        }
        try {
            return new WebResourceResponse(mime, "utf-8", getAssets().open(name));
        } catch (IOException e) {
            return Api.json(404, "{\"error\":\"not found\"}");
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
        backend.syncIfOlder(20 * 60);  // история старше 20 минут — подтягиваем свежую
        backend.cloud.start(false);
        // Возвращение в уже открытое окно не вызывает onCreate: восстанавливаем службу и здесь.
        if (backend.soundEnabled() && !MusicWatch.running) {
            try { MusicWatch.start(this); }
            catch (RuntimeException e) {
                StartupLog.event(this, "Ошибка запуска из окна: " + e.getClass().getSimpleName());
                CrashLog.record("Восстановление счётчика из окна", e);
            }
        }
    }

    @Override
    protected void onPause() {
        web.onPause();
        super.onPause();
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    /** Строка состояния и панель навигации в цвет темы интерфейса. */
    @SuppressWarnings("deprecation")
    private void applyBars(boolean dark) {
        int bg = dark ? DARK_BG : LIGHT_BG;
        Window w = getWindow();
        w.setStatusBarColor(bg);
        w.setNavigationBarColor(bg);
        View decor = w.getDecorView();
        int flags = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        int ui = decor.getSystemUiVisibility();
        decor.setSystemUiVisibility(dark ? ui & ~flags : ui | flags);
        if (web != null) web.setBackgroundColor(bg);
        w.getDecorView().setBackgroundColor(dark ? Color.rgb(0x12, 0x0E, 0x24) : Color.rgb(0xF5, 0xF3, 0xFA));
    }

    private final class Bridge {
        @JavascriptInterface
        public void configureCloud() {
            runOnUiThread(() -> {
                android.widget.LinearLayout box = new android.widget.LinearLayout(MainActivity.this);
                box.setOrientation(android.widget.LinearLayout.VERTICAL);
                android.widget.EditText address = new android.widget.EditText(MainActivity.this);
                address.setSingleLine(true); address.setHint("https://адрес-сервера");
                address.setText(backend.cloud.prefs.getString("url", ""));
                android.widget.EditText key = new android.widget.EditText(MainActivity.this);
                key.setSingleLine(true); key.setHint("Ключ синхронизации");
                key.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD);
                box.addView(address); box.addView(key);
                AlertDialog dialog = new AlertDialog.Builder(MainActivity.this).setTitle("Общее хранилище")
                    .setMessage("Одинаковые адрес и ключ на телефоне и ПК. Пустой адрес отключает обмен.")
                    .setView(box).setPositiveButton("Сохранить", null).setNegativeButton("Отмена", null).create();
                dialog.setOnShowListener(v -> dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(button -> {
                    try {
                        backend.cloud.configure(address.getText().toString().trim(), key.getText().toString().trim());
                        dialog.dismiss();
                    } catch (Exception e) { address.setError(e.getMessage()); }
                }));
                dialog.show();
            });
        }
        @JavascriptInterface
        public void setDark(boolean dark) {
            runOnUiThread(() -> applyBars(dark));
        }
    }
}
