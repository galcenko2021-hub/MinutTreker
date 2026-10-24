package com.minuttreker.app;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.Map;

/**
 * HTTP-запросы к Яндексу — те же, что делает версия для ПК через библиотеку yandex-music:
 * вход по коду (OAuth Device Flow) и неофициальный API Яндекс Музыки.
 */
final class Yandex {
    // Публичные OAuth-данные официального Android-приложения Яндекс Музыки.
    static final String CLIENT_ID = "23cabbbdc6cd418abb4b39c32c41195d";
    static final String CLIENT_SECRET = "53bc75238f0c4d08a118e51fe9203300";
    // Каталог музыки и чтение своих плейлистов и истории — больше ничего.
    static final String SCOPE = "music:content music:read";
    static final String OAUTH = "https://oauth.yandex.ru";
    static final String API = "https://api.music.yandex.net";

    static final class Response {
        final int code;
        final JSONObject json;

        Response(int code, JSONObject json) {
            this.code = code;
            this.json = json;
        }
    }

    /** Яндекс не принял токен: вход нужно выполнить заново. */
    static final class Unauthorized extends IOException {
        Unauthorized() {
            super("unauthorized");
        }
    }

    private Yandex() {}

    static Response post(String url, Map<String, String> form, String token) throws IOException {
        return request("POST", url, form(form), token);
    }

    static Response get(String url, String token) throws IOException {
        return request("GET", url, null, token);
    }

    /** Результат запроса к API Музыки (поле result); 401/403 — Unauthorized. */
    static JSONObject api(Response r) throws IOException {
        if (r.code == 401 || r.code == 403) throw new Unauthorized();
        if (r.code >= 400) throw new IOException("HTTP " + r.code);
        return r.json;
    }

    private static Response request(String method, String url, String body, String token) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setRequestMethod(method);
        c.setConnectTimeout(20_000);
        c.setReadTimeout(30_000);
        c.setRequestProperty("User-Agent", "MinutTreker-Android/1.0");
        c.setRequestProperty("X-Yandex-Music-Client", "YandexMusicAndroid/24023621");
        if (token != null && !token.isEmpty()) c.setRequestProperty("Authorization", "OAuth " + token);
        if (body != null) {
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/x-www-form-urlencoded; charset=utf-8");
            try (OutputStream os = c.getOutputStream()) {
                os.write(body.getBytes(StandardCharsets.UTF_8));
            }
        }
        int code = c.getResponseCode();
        InputStream in = code >= 400 ? c.getErrorStream() : c.getInputStream();
        String text = in == null ? "" : read(in);
        c.disconnect();
        JSONObject json;
        try {
            json = text.isEmpty() ? new JSONObject() : new JSONObject(text);
        } catch (JSONException e) {
            json = new JSONObject();
        }
        return new Response(code, json);
    }

    private static String read(InputStream in) throws IOException {
        try (InputStream s = in; ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buf = new byte[16 * 1024];
            int n;
            while ((n = s.read(buf)) > 0) out.write(buf, 0, n);
            return out.toString("UTF-8");
        }
    }

    private static String form(Map<String, String> data) throws IOException {
        StringBuilder sb = new StringBuilder();
        for (Map.Entry<String, String> e : data.entrySet()) {
            if (sb.length() > 0) sb.append('&');
            sb.append(URLEncoder.encode(e.getKey(), "UTF-8")).append('=').append(URLEncoder.encode(e.getValue(), "UTF-8"));
        }
        return sb.toString();
    }
}
