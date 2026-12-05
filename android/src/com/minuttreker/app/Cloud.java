package com.minuttreker.app;

import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.ConnectivityManager;
import android.net.Network;
import org.json.JSONArray;
import org.json.JSONObject;
import java.net.HttpURLConnection;
import java.net.URL;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.util.*;

/** Локальные замеры — очередь доставки. Кэш других устройств доступен без сети. */
final class Cloud {
    final Db db;
    final SharedPreferences prefs;
    volatile boolean busy;
    volatile String error = "";
    volatile double last;
    private double attempted;

    Cloud(Context ctx, Db db) {
        this.db = db;
        prefs = ctx.getSharedPreferences("cloud", Context.MODE_PRIVATE);
        last = Double.longBitsToDouble(prefs.getLong("last", 0));
        if (!prefs.contains("device")) prefs.edit().putString("device", "phone-" + UUID.randomUUID()).commit();
        db.getWritableDatabase().execSQL("CREATE TABLE IF NOT EXISTS cloud_events (grp TEXT, device TEXT, eid TEXT, payload TEXT NOT NULL, PRIMARY KEY(grp,device,eid))");
        db.getWritableDatabase().execSQL("CREATE TABLE IF NOT EXISTS cloud_sent (grp TEXT,eid TEXT,payload TEXT NOT NULL,PRIMARY KEY(grp,eid))");
        try {
            ConnectivityManager cm = ctx.getSystemService(ConnectivityManager.class);
            cm.registerDefaultNetworkCallback(new ConnectivityManager.NetworkCallback() {
                @Override public void onAvailable(Network network) { start(true); }
            });
        } catch (RuntimeException ignored) { /* повторит служба / открытие приложения */ }
    }

    static String validateUrl(String value) throws Exception {
        URL u = new URL(value);
        if (!"https".equals(u.getProtocol()) || u.getUserInfo() != null || u.getQuery() != null || u.getRef() != null)
            throw new IllegalArgumentException("Нужен HTTPS-адрес сервера без ключей в ссылке");
        return value.replaceAll("/+$", "");
    }

    synchronized void configure(String url, String key) throws Exception {
        if (busy) throw new IllegalStateException("Дождитесь окончания обмена");
        if (!url.isEmpty()) {
            url = validateUrl(url);
            if (key.length() < 32 || key.length() > 1024) throw new IllegalArgumentException("Ключ: от 32 до 1024 символов");
        }
        prefs.edit().putString("url", url).putString("key", Crypto.encrypt(url.isEmpty() ? "" : key))
            .putString("group", UUID.randomUUID().toString()).putLong("cursor", 0).putLong("last", 0).commit();
        last = 0;
        attempted = 0;
        start(true);
    }

    Map<String,Object> snapshot() {
        Map<String,Object> result = new LinkedHashMap<>();
        result.put("configured", !prefs.getString("url", "").isEmpty());
        result.put("url", prefs.getString("url", ""));
        result.put("device_id", prefs.getString("device", ""));
        List<String> devices = new ArrayList<>();
        try (Cursor c = db.getReadableDatabase().rawQuery("SELECT DISTINCT device FROM cloud_events WHERE grp=? ORDER BY device", new String[]{prefs.getString("group", "")})) {
            while (c.moveToNext()) devices.add(c.getString(0));
        }
        result.put("devices", devices); result.put("syncing", busy);
        result.put("error", error); result.put("last_sync", last);
        return result;
    }

    synchronized boolean start(boolean force) {
        if (busy || prefs.getString("url", "").isEmpty() || (!force && Backend.now()-attempted < 60)) return false;
        busy = true; attempted = Backend.now();
        new Thread(this::execute, "devices-sync").start();
        return true;
    }

    void blocking() {
        synchronized (this) {
            if (busy || prefs.getString("url", "").isEmpty()) return;
            busy = true;
        }
        execute();
    }

    private void execute() {
        try { exchange(); last = Backend.now(); prefs.edit().putLong("last", Double.doubleToLongBits(last)).commit(); error = ""; }
        catch (Exception e) { error = "Обмен не завершён. Замеры сохранены; повторю при появлении связи."; }
        finally { busy = false; }
    }

    private JSONObject request(String suffix, JSONObject body) throws Exception {
        String base = validateUrl(prefs.getString("url", ""));
        HttpURLConnection c = (HttpURLConnection) new URL(base + "/sync/v1/events" + suffix).openConnection();
        c.setConnectTimeout(15000); c.setReadTimeout(30000); c.setInstanceFollowRedirects(false);
        c.setRequestProperty("Authorization", "Bearer " + Crypto.decrypt(prefs.getString("key", "")));
        try {
            if (body != null) {
                c.setRequestMethod("POST"); c.setDoOutput(true); c.setRequestProperty("Content-Type", "application/json");
                try (java.io.OutputStream out = c.getOutputStream()) { out.write(body.toString().getBytes(StandardCharsets.UTF_8)); }
            }
            if (c.getResponseCode() != 200) throw new java.io.IOException("sync response");
            try (InputStream in = c.getInputStream(); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                byte[] buf = new byte[8192]; int n;
                while ((n = in.read(buf)) != -1) {
                    if (out.size()+n > 4*1024*1024) throw new java.io.IOException("response too large");
                    out.write(buf, 0, n);
                }
                return new JSONObject(new String(out.toByteArray(), StandardCharsets.UTF_8));
            }
        } finally { c.disconnect(); }
    }

    private void upload(JSONArray batch) throws Exception {
        JSONObject ack = request("", new JSONObject().put("device_id", prefs.getString("device", "")).put("events", batch));
        if (ack.getInt("accepted") != batch.length()) throw new java.io.IOException("missing acknowledgement");
        for (int i=0; i<batch.length(); i++) {
            JSONObject e=batch.getJSONObject(i);
            db.getWritableDatabase().execSQL("INSERT OR REPLACE INTO cloud_sent VALUES (?,?,?)",
                new Object[]{prefs.getString("group", ""),e.getString("event_id"),e.toString()});
        }
    }

    private void exchange() throws Exception {
        JSONArray batch = new JSONArray();
        Map<String,String> sent = new HashMap<>();
        try (Cursor c = db.getReadableDatabase().rawQuery("SELECT eid,payload FROM cloud_sent WHERE grp=?", new String[]{prefs.getString("group", "")})) {
            while(c.moveToNext()) sent.put(c.getString(0), c.getString(1));
        }
        try (Cursor c = db.getReadableDatabase().rawQuery("SELECT id,play_id,start_ts,end_ts,title,artist FROM phone_segments WHERE end_ts>start_ts ORDER BY id", null)) {
            while (c.moveToNext()) {
                double start = c.getDouble(2), end = c.getDouble(3);
                while (start < end) {
                    long bucket = (long)Math.floor(start/3600);
                    double stop = Math.min(end, (bucket+1)*3600.0);
                    JSONObject event = new JSONObject().put("event_id", c.getLong(0)+":"+bucket).put("start", start).put("end", stop)
                        .put("title", c.getString(4)).put("artist", c.getString(5)).put("source", "phone:"+c.getLong(1));
                    if (!event.toString().equals(sent.get(event.getString("event_id")))) batch.put(event);
                    if (batch.length() == 500) { upload(batch); batch = new JSONArray(); }
                    start = stop;
                }
            }
        }
        if (batch.length() > 0) upload(batch);
        long cursor = prefs.getLong("cursor", 0);
        while (true) {
            JSONObject reply = request("?after="+cursor, null);
            JSONArray events = reply.getJSONArray("events");
            if (events.length() == 0) break;
            long next = reply.getLong("cursor");
            if (next <= cursor) throw new java.io.IOException("invalid cursor");
            android.database.sqlite.SQLiteDatabase sql = db.getWritableDatabase();
            sql.beginTransaction();
            try {
                for (int i=0; i<events.length(); i++) {
                    JSONObject e = events.getJSONObject(i);
                    double a=e.getDouble("start"), b=e.getDouble("end");
                    if (!Double.isFinite(a) || !Double.isFinite(b) || a < 0 || b < a || b-a > 86400) throw new java.io.IOException("invalid event");
                    sql.execSQL("INSERT OR REPLACE INTO cloud_events VALUES (?,?,?,?)", new Object[]{prefs.getString("group", ""),e.getString("device_id"), e.getString("event_id"),e.toString()});
                }
                sql.setTransactionSuccessful();
            } finally { sql.endTransaction(); }
            cursor = next; prefs.edit().putLong("cursor", cursor).commit();
        }
    }

    Stats.Source source(String device) {
        List<Stats.Segment> segments = new ArrayList<>();
        Map<String,Long> plays = new HashMap<>();
        try (Cursor c = db.getReadableDatabase().rawQuery("SELECT payload FROM cloud_events WHERE grp=? AND device=?", new String[]{prefs.getString("group", ""), device})) {
            while (c.moveToNext()) {
                try {
                    JSONObject e = new JSONObject(c.getString(0));
                    String key=e.getString("source");
                    if (!plays.containsKey(key)) plays.put(key, (long)plays.size()+1);
                    segments.add(new Stats.Segment(plays.get(key), e.getDouble("start"), e.getDouble("end"), e.getString("title"), e.getString("artist")));
                } catch (Exception ex) { throw new IllegalStateException("Некорректный кэш устройства", ex); }
            }
        }
        segments.sort((a,b)->Double.compare(a.start,b.start));
        return new Stats.Source() {
            public List<Stats.Segment> segments(double a,double b) {
                List<Stats.Segment> out = new ArrayList<>();
                for (Stats.Segment s: segments) if (s.end>a && s.start<b) out.add(s);
                return out;
            }
            public List<Stats.Play> plays(LocalDate a,LocalDate b) { return Collections.emptyList(); }
            public Map<String,String> trackCovers() { return Collections.emptyMap(); }
            public Map<String,String> artistCovers() { return Collections.emptyMap(); }
        };
    }
}
