package com.minuttreker.app;

import android.app.NotificationManager;
import android.content.ComponentName;
import android.content.ContentValues;
import android.os.Build;
import android.os.PowerManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.provider.Settings;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.time.LocalDate;
import java.time.LocalTime;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/**
 * Логика приложения — та же, что backend.py и account.py на ПК, только данные хранятся на телефоне:
 * вход в Яндекс по коду, загрузка истории аккаунта, статус и статистика для веб-интерфейса.
 */
final class Backend {
    private static final long CLOCK_WALL = System.currentTimeMillis();
    private static final long CLOCK_ELAPSED = android.os.SystemClock.elapsedRealtime();
    private static final String TAG = "MinutTreker";
    private static final long REFRESH_BEFORE_S = 14L * 24 * 3600;
    private static Backend instance;

    final Context ctx;
    final Db db;
    final Cloud cloud;
    final Updates updates;
    final Recorder recorder;  // по трекам Яндекс Музыки (доступ к уведомлениям)
    final Recorder soundRecorder;  // по звуку музыки (без разрешений)
    final LoginFlow login = new LoginFlow();
    private final SharedPreferences prefs;
    private volatile boolean syncing;
    private volatile String syncError = "";
    private volatile String nowState = "closed", nowTitle = "", nowArtist = "";
    private final RecordingCoordinator recording;

    /** Оба источника используют один замок: интервалы на стыке не накладываются. */
    synchronized void observeTrack(boolean playing, String title, String artist, double now) {
        MediaListener.recordingTrack = recording.track(playing, title, artist, now);
    }

    synchronized boolean observeSound(boolean playing, double now) {
        return recording.sound(playing, now);
    }

    synchronized void resetTrack(double now) {
        recording.resetTrack(now);
        MediaListener.recordingTrack = false;
    }

    static synchronized Backend get(Context c) {
        if (instance == null) instance = new Backend(c.getApplicationContext());
        return instance;
    }

    private Backend(Context ctx) {
        this.ctx = ctx;
        db = new Db(ctx);
        recording = new RecordingCoordinator(db);
        recorder = recording.track;
        soundRecorder = recording.sound;
        prefs = ctx.getSharedPreferences("minuttreker", Context.MODE_PRIVATE);
        db.accountUid = prefs.getString("uid", "");
        cloud = new Cloud(ctx, db);
        updates = new Updates(ctx);
    }

    // --- чтение для API --------------------------------------------------------

    String stats(String period, String date) {
        return stats(period, date, "");
    }

    String stats(String period, String date, String device) {
        LocalDate anchor = null;
        try {
            if (date != null && !date.isEmpty()) anchor = LocalDate.parse(date);
        } catch (RuntimeException ignored) {
            // неверная дата — показываем сегодня
        }
        ZoneId zone = ZoneId.systemDefault();
        Stats.Source source = device != null && !device.isEmpty() && !device.equals(cloud.prefs.getString("device", ""))
                ? cloud.source(device) : db;
        return Json.write(Stats.payload(source, period == null ? "day" : period, anchor, LocalDate.now(zone), zone,
                LocalTime.now(zone).getHour()));
    }

    String status() {
        Map<String, Object> now = new LinkedHashMap<>();
        boolean bySound = !MediaListener.recordingTrack && MusicWatch.playing;
        now.put("state", bySound ? "playing" : nowState);
        now.put("title", bySound ? "" : nowTitle);
        now.put("artist", bySound ? "" : nowArtist);
        now.put("source", bySound ? "sound" : "app");
        Map<String, Object> sound = new LinkedHashMap<>();
        sound.put("enabled", soundEnabled());
        sound.put("running", MusicWatch.running);
        sound.put("playing", MusicWatch.playing);
        sound.put("battery_ok", batteryUnrestricted());
        sound.put("last_check", MusicWatch.lastCheck);
        sound.put("last_save", MusicWatch.lastSave);
        sound.put("error", MusicWatch.lastError);
        sound.put("startup_report", StartupLog.report(ctx));
        sound.put("listener_connected", MediaListener.connected);
        sound.put("recording_track", MediaListener.recordingTrack);
        Map<String, Object> account = new LinkedHashMap<>();
        String lastSync = db.meta("last_sync");
        account.put("logged_in", !prefs.getString("token", "").isEmpty());
        account.put("login", prefs.getString("login", ""));
        account.put("last_sync", lastSync.isEmpty() ? null : Double.parseDouble(lastSync));
        account.put("syncing", syncing);
        account.put("sync_error", syncError);
        Map<String, Object> lan = new LinkedHashMap<>();
        lan.put("enabled", false);
        lan.put("url", "");
        ZoneId zone = ZoneId.systemDefault();
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("now", now);
        out.put("account", account);
        out.put("autostart", false);
        out.put("lan", lan);
        out.put("today_min", Stats.dayTotal(db, LocalDate.now(zone), zone) / 60);
        out.put("phone_access", phoneAccess());
        out.put("phone_sound", sound);
        out.put("cloud", cloud.snapshot());
        out.put("updates", updates.snapshot());
        return Json.write(out);
    }

    void setNow(String state, String title, String artist) {
        nowState = state;
        nowTitle = title;
        nowArtist = artist;
    }

    /** Есть ли у приложения доступ к уведомлениям (через него видны медиа-сессии Яндекс Музыки). */
    boolean phoneAccess() {
        try {
            if (Build.VERSION.SDK_INT >= 27) {
                NotificationManager nm = ctx.getSystemService(NotificationManager.class);
                return nm != null && nm.isNotificationListenerAccessGranted(new ComponentName(ctx, MediaListener.class));
            }
            String enabled = Settings.Secure.getString(ctx.getContentResolver(), "enabled_notification_listeners");
            return enabled != null && enabled.contains(ctx.getPackageName());
        } catch (RuntimeException e) {
            return false;
        }
    }

    void openPhoneAccess() {
        ctx.startActivity(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
    }

    // --- учёт по звуку --------------------------------------------------------

    boolean soundEnabled() {
        return prefs.getBoolean("sound_enabled", true);
    }

    void setSoundEnabled(boolean on) {
        prefs.edit().putBoolean("sound_enabled", on).apply();
        if (on) MusicWatch.start(ctx);
        else MusicWatch.stop(ctx);
    }

    /** Разрешена ли работа в фоне без ограничений батареи (иначе Xiaomi и др. останавливают подсчёт). */
    boolean batteryUnrestricted() {
        PowerManager pm = ctx.getSystemService(PowerManager.class);
        return pm != null && pm.isIgnoringBatteryOptimizations(ctx.getPackageName());
    }

    void openBatterySettings() {
        Intent ask = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                android.net.Uri.parse("package:" + ctx.getPackageName())).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        try {
            ctx.startActivity(ask);
        } catch (RuntimeException e) {  // на некоторых прошивках нет такого окна — открываем общий список
            ctx.startActivity(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        }
    }

    /** «О приложении»: там в меню ⋮ Android прячет «Разрешить ограниченные настройки» для установленных из файла. */
    void openAppInfo() {
        ctx.startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                android.net.Uri.fromParts("package", ctx.getPackageName(), null)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
    }

    static double now() {
        // Ручная смена часов не добавляет/отнимает прослушанные минуты в живом процессе.
        return (CLOCK_WALL + android.os.SystemClock.elapsedRealtime() - CLOCK_ELAPSED) / 1000.0;
    }

    // --- аккаунт ------------------------------------------------------------

    private String deviceId() {
        String id = prefs.getString("device_id", "");
        if (id.isEmpty()) {
            id = UUID.randomUUID().toString().replace("-", "");
            prefs.edit().putString("device_id", id).apply();
        }
        return id;
    }

    /** Токен доступа; за 14 дней до истечения обновляется по refresh-токену. */
    private String token() {
        String token = Crypto.decrypt(prefs.getString("token", ""));
        String refresh = Crypto.decrypt(prefs.getString("refresh", ""));
        long expires = prefs.getLong("expires", 0);
        if (!token.isEmpty() && !refresh.isEmpty() && expires > 0 && expires - now() < REFRESH_BEFORE_S) {
            try {
                Map<String, String> form = new LinkedHashMap<>();
                form.put("grant_type", "refresh_token");
                form.put("refresh_token", refresh);
                form.put("client_id", Yandex.CLIENT_ID);
                form.put("client_secret", Yandex.CLIENT_SECRET);
                Yandex.Response r = Yandex.post(Yandex.OAUTH + "/token", form, null);
                if (r.code == 200) {
                    token = str(r.json, "access_token");
                    String newRefresh = str(r.json, "refresh_token");
                    prefs.edit().putString("token", Crypto.encrypt(token))
                            .putString("refresh", Crypto.encrypt(newRefresh.isEmpty() ? refresh : newRefresh))
                            .putLong("expires", (long) now() + r.json.optLong("expires_in")).apply();
                }
            } catch (Exception e) {
                Log.w(TAG, "Не удалось обновить токен, работаем со старым", e);
            }
        }
        return token;
    }

    private JSONObject account(String token) throws Exception {
        JSONObject result = Yandex.api(Yandex.get(Yandex.API + "/account/status", token)).optJSONObject("result");
        JSONObject account = result == null ? null : result.optJSONObject("account");
        if (account == null || !account.has("uid")) throw new LoginError("Яндекс не сообщил, в какой аккаунт выполнен вход.");
        return account;
    }

    private String saveLogin(JSONObject token) throws Exception {
        String access = str(token, "access_token");
        JSONObject account;
        try {
            account = account(access);
        } catch (Yandex.Unauthorized e) {
            throw new LoginError("Яндекс не принял токен.");
        }
        String login = str(account, "login");
        if (login.isEmpty()) login = str(account, "displayName");
        if (login.isEmpty()) login = "аккаунт Яндекса";
        String uid = String.valueOf(account.optLong("uid"));
        long expiresIn = token.optLong("expires_in");
        prefs.edit().putString("token", Crypto.encrypt(access))
                .putString("refresh", Crypto.encrypt(str(token, "refresh_token")))
                .putLong("expires", expiresIn > 0 ? (long) now() + expiresIn : 0)
                .putString("login", login)
                .putString("uid", uid).apply();
        db.accountUid = uid;  // мог войти другой аккаунт — статистика переключится на его историю
        Log.i(TAG, "Вход выполнен, права токена: " + str(token, "scope"));
        return login;
    }

    void logout() {
        login.cancel();
        final String token = Crypto.decrypt(prefs.getString("token", ""));
        // uid остаётся: уже загруженная история этого аккаунта продолжает показываться.
        prefs.edit().remove("token").remove("refresh").remove("expires").remove("login").apply();
        syncError = "";
        if (!token.isEmpty()) {
            new Thread(() -> {
                try {
                    Map<String, String> form = new LinkedHashMap<>();
                    form.put("access_token", token);
                    form.put("client_id", Yandex.CLIENT_ID);
                    form.put("client_secret", Yandex.CLIENT_SECRET);
                    Yandex.post(Yandex.OAUTH + "/revoke_token", form, null);
                } catch (Exception e) {
                    Log.w(TAG, "Не удалось отозвать токен", e);
                }
            }).start();
        }
    }

    // --- синхронизация истории ----------------------------------------------

    boolean sync() {
        if (prefs.getString("token", "").isEmpty()) return false;
        synchronized (this) {
            if (syncing) return false;
            syncing = true;
        }
        new Thread(() -> {
            try {
                syncBlocking();
                syncError = "";
            } catch (Yandex.Unauthorized e) {
                syncError = "Вход в Яндекс устарел — войдите заново.";
            } catch (java.io.IOException e) {
                Log.w(TAG, "Не удалось загрузить историю аккаунта", e);
                syncError = "Не удалось обновить историю (нет связи с Яндексом?). Повторю позже.";
            } catch (Throwable e) {
                CrashLog.record("Загрузка истории", e);
                syncError = "Не удалось обработать историю аккаунта — ошибка сохранена для разработчика.";
            } finally {
                syncing = false;
            }
        }, "account-sync").start();
        return true;
    }

    boolean syncIfOlder(double maxAgeS) {
        String last = db.meta("last_sync");
        if (!last.isEmpty() && now() - Double.parseDouble(last) < maxAgeS) return false;
        return sync();
    }

    /** Забирает историю прослушиваний (Яндекс отдаёт последние 10 дней) и дописывает новое в базу. */
    void syncBlocking() throws Exception {
        String token = token();
        if (token.isEmpty()) return;
        String uid = prefs.getString("uid", "");
        if (uid.isEmpty()) {
            uid = String.valueOf(account(token).optLong("uid"));
            prefs.edit().putString("uid", uid).apply();
        }
        db.accountUid = uid;
        JSONObject result = Yandex.api(Yandex.get(Yandex.API + "/music-history?fullModelsCount=500", token))
                .optJSONObject("result");
        History h = History.parse(result, uid);

        // Треки без полной модели дозаполняем через /tracks пачками по 100.
        List<String> refs = new ArrayList<>(h.missing.keySet());
        for (int i = 0; i < refs.size(); i += 100) {
            List<String> batch = refs.subList(i, Math.min(refs.size(), i + 100));
            Map<String, String> form = new LinkedHashMap<>();
            form.put("track-ids", String.join(",", batch));
            form.put("with-positions", "True");
            JSONArray found = Yandex.api(Yandex.post(Yandex.API + "/tracks", form, token)).optJSONArray("result");
            Map<String, JSONObject> byId = new HashMap<>();
            for (int j = 0; found != null && j < found.length(); j++) {
                JSONObject tr = found.getJSONObject(j);
                byId.put(str(tr, "id"), tr);
            }
            for (String ref : batch) {
                JSONObject tr = byId.get(ref.split(":")[0]);
                if (tr != null) for (Map<String, Object> row : h.missing.get(ref)) h.fill(row, tr);
            }
        }

        double seen = now();
        List<ContentValues> named = new ArrayList<>();
        for (Map<String, Object> row : h.rows) {
            if (((String) row.get("title")).isEmpty()) continue;
            ContentValues v = new ContentValues();
            for (Map.Entry<String, Object> e : row.entrySet()) {
                Object val = e.getValue();
                if (val instanceof Integer) v.put(e.getKey(), (Integer) val);
                else if (val instanceof Double) v.put(e.getKey(), (Double) val);
                else v.put(e.getKey(), (String) val);
            }
            v.put("first_seen", seen);
            named.add(v);
        }
        int added = db.addPlays(named);
        for (String[] a : h.artistCovers) db.addArtistCover(a[0], a[1], "1".equals(a[2]));
        db.setMeta("last_sync", Double.toString(now()));
        Log.i(TAG, "История аккаунта: дней " + h.days + ", треков " + named.size() + ", новых " + added);
    }

    static String str(JSONObject o, String key) {
        return History.str(o, key);
    }

    static final class LoginError extends Exception {
        LoginError(String message) {
            super(message);
        }
    }

    /** Вход по коду (OAuth Device Flow); интерфейс опрашивает snapshot(). Истёкший код меняется сам. */
    final class LoginFlow {
        private String state = "idle";  // idle | starting | waiting | done | error
        private String userCode = "", url = "", loginName = "", error = "";
        private double deadline;
        private volatile boolean cancelled;
        private Thread thread;

        synchronized void start() {
            if (thread != null && thread.isAlive() && !cancelled) return;  // уже ждём — тот же код
            cancelled = false;
            state = "starting";
            userCode = url = error = "";
            thread = new Thread(this::run, "login");
            thread.start();
        }

        synchronized void cancel() {
            cancelled = true;
            if (state.equals("starting") || state.equals("waiting")) state = "idle";
        }

        synchronized String snapshot() {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("state", state);
            m.put("user_code", userCode);
            m.put("url", url);
            m.put("seconds_left", userCode.isEmpty() ? 0 : Math.max(0, (long) (deadline - now())));
            m.put("login", loginName);
            m.put("error", error);
            return Json.write(m);
        }

        private synchronized void finish(String newState, String login, String err) {
            if (cancelled) return;
            state = newState;
            loginName = login;
            error = err;
        }

        private void run() {
            try {
                while (true) {
                    Map<String, String> form = new LinkedHashMap<>();
                    form.put("client_id", Yandex.CLIENT_ID);
                    form.put("device_id", deviceId());
                    form.put("device_name", "MinutTreker Android");
                    form.put("scope", Yandex.SCOPE);
                    Yandex.Response code = Yandex.post(Yandex.OAUTH + "/device/code", form, null);
                    if (code.code != 200) throw new LoginError("Яндекс не выдал код: " + str(code.json, "error"));
                    long expiresIn = code.json.optLong("expires_in", 300);
                    long interval = Math.max(1, code.json.optLong("interval", 5));
                    String base = str(code.json, "verification_url");
                    synchronized (this) {
                        if (cancelled) return;
                        userCode = str(code.json, "user_code");
                        url = (base.isEmpty() ? "https://ya.ru/device" : base) + "?code=" + userCode;
                        deadline = now() + expiresIn;
                        state = "waiting";
                    }
                    double nextPoll = now() + interval;
                    while (now() < deadline) {
                        if (cancelled) return;
                        Thread.sleep(200);
                        if (now() < nextPoll) continue;
                        nextPoll = now() + interval;
                        Map<String, String> poll = new LinkedHashMap<>();
                        poll.put("grant_type", "device_code");
                        poll.put("code", str(code.json, "device_code"));
                        poll.put("client_id", Yandex.CLIENT_ID);
                        poll.put("client_secret", Yandex.CLIENT_SECRET);
                        Yandex.Response t;
                        try {
                            t = Yandex.post(Yandex.OAUTH + "/token", poll, null);
                        } catch (java.io.IOException e) {
                            continue;  // нет связи — попробуем на следующем шаге
                        }
                        if (t.code == 200) {
                            finish("done", saveLogin(t.json), "");
                            syncError = "";
                            sync();
                            SyncJob.schedule(ctx);
                            return;
                        }
                        String err = str(t.json, "error");
                        if ("authorization_pending".equals(err)) continue;
                        if ("expired_token".equals(err)) break;
                        if ("access_denied".equals(err)) throw new LoginError("Вход отклонён на странице Яндекса.");
                        throw new LoginError(err.isEmpty() ? "HTTP " + t.code : err);
                    }
                }
            } catch (LoginError e) {
                finish("error", "", e.getMessage());
            } catch (java.io.IOException e) {
                Log.w(TAG, "Вход не удался", e);
                finish("error", "", "Не получилось связаться с Яндексом. Проверьте интернет и попробуйте ещё раз.");
            } catch (Throwable e) {
                CrashLog.record("Вход в Яндекс", e);
                finish("error", "", "Не получилось войти — ошибка сохранена для разработчика. Попробуйте ещё раз.");
            }
        }
    }
}
