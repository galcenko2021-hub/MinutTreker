package com.minuttreker.app;

import android.net.Uri;
import android.webkit.WebResourceResponse;

import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;

/** /api/v1/... внутри приложения — тот же API, что отдаёт веб-сервер на ПК, поэтому common.js не меняется. */
final class Api {
    private Api() {}

    static WebResourceResponse handle(Backend b, String method, Uri uri) {
        String route = uri.getPath() == null ? "" : uri.getPath().substring("/api/v1/".length());
        try {
            switch (method + " " + route) {
                case "GET stats":
                    return json(200, b.stats(uri.getQueryParameter("period"), uri.getQueryParameter("date"), uri.getQueryParameter("device")));
                case "GET status":
                    return json(200, b.status());
                case "GET login/status":
                    return json(200, b.login.snapshot());
                case "POST login/start":
                    b.login.start();
                    return json(200, b.login.snapshot());
                case "POST login/cancel":
                    b.login.cancel();
                    return json(200, "{\"ok\":true}");
                case "POST logout":
                    b.logout();
                    return json(200, "{\"ok\":true}");
                case "POST sync":
                    return json(200, "{\"started\":" + b.sync() + "}");
                case "POST cloud/sync":
                    return json(200, "{\"started\":" + b.cloud.start(true) + "}");
                case "POST updates/check":
                    return json(200, "{\"started\":" + b.updates.start() + "}");
                case "POST updates/open":
                    b.updates.install();
                    return json(200, "{\"ok\":true}");
                case "POST phone-access":
                    b.openPhoneAccess();
                    return json(200, "{\"ok\":true}");
                case "POST app-info":
                    b.openAppInfo();
                    return json(200, "{\"ok\":true}");
                // Тело POST в WebView недоступно, поэтому вкл/выкл — разными адресами.
                case "POST phone-sound/on":
                    b.setSoundEnabled(true);
                    return json(200, "{\"ok\":true}");
                case "POST phone-sound/off":
                    b.setSoundEnabled(false);
                    return json(200, "{\"ok\":true}");
                case "POST battery":
                    b.openBatterySettings();
                    return json(200, "{\"ok\":true}");
                default:
                    return json(404, "{\"error\":\"not found\"}");
            }
        } catch (Throwable e) {  // и Error тоже: иначе падает всё приложение
            CrashLog.record("Ошибка API " + route, e);
            return json(500, "{\"error\":\"internal error\"}");
        }
    }

    static WebResourceResponse json(int status, String body) {
        Map<String, String> headers = new HashMap<>();
        headers.put("Cache-Control", "no-store");
        return new WebResourceResponse("application/json", "utf-8", status, status == 200 ? "OK" : "Error", headers,
                new ByteArrayInputStream(body.getBytes(StandardCharsets.UTF_8)));
    }
}
