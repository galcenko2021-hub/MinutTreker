package com.minuttreker.app;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** SQLite на телефоне: точные отрезки, история аккаунта, обложки — та же схема, что на ПК. */
final class Db extends SQLiteOpenHelper implements Stats.Source, Recorder.Sink {
    volatile String accountUid = "";  // чью историю показывать
    private Map<String, String> coverCache;
    private String coverCacheUid;

    Db(Context ctx) {
        super(ctx, "minuttreker.db", null, 1);
    }

    @Override
    public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE phone_segments (id INTEGER PRIMARY KEY, play_id INTEGER NOT NULL DEFAULT 0,"
                + " start_ts REAL NOT NULL, end_ts REAL NOT NULL, title TEXT NOT NULL, artist TEXT NOT NULL DEFAULT '')");
        db.execSQL("CREATE INDEX phone_segments_start ON phone_segments(start_ts)");
        db.execSQL("CREATE TABLE account_plays (account_uid TEXT NOT NULL, day TEXT NOT NULL, track_id TEXT NOT NULL,"
                + " context TEXT NOT NULL, seq INTEGER NOT NULL DEFAULT 0, title TEXT NOT NULL,"
                + " artist TEXT NOT NULL DEFAULT '', duration_s REAL NOT NULL DEFAULT 0, first_seen REAL NOT NULL,"
                + " cover TEXT NOT NULL DEFAULT '', PRIMARY KEY (account_uid, day, track_id, context, seq))");
        db.execSQL("CREATE TABLE artists (name TEXT PRIMARY KEY, cover TEXT NOT NULL DEFAULT '',"
                + " is_photo INTEGER NOT NULL DEFAULT 0)");
        db.execSQL("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)");
    }

    @Override
    public void onUpgrade(SQLiteDatabase db, int oldVersion, int newVersion) {}

    // --- точные отрезки ------------------------------------------------------

    @Override
    public long[] begin(double start, String title, String artist, long playId) {
        SQLiteDatabase db = getWritableDatabase();
        ContentValues v = new ContentValues();
        v.put("play_id", playId);
        v.put("start_ts", start);
        v.put("end_ts", start);
        v.put("title", title);
        v.put("artist", artist);
        long id = db.insert("phone_segments", null, v);
        if (playId == 0) {
            playId = id;
            db.execSQL("UPDATE phone_segments SET play_id = ? WHERE id = ?", new Object[]{id, id});
        }
        return new long[]{id, playId};
    }

    @Override
    public void extend(long segId, double end) {
        getWritableDatabase().execSQL("UPDATE phone_segments SET end_ts = MAX(end_ts, start_ts, ?) WHERE id = ?", new Object[]{end, segId});
    }

    @Override
    public List<Stats.Segment> segments(double t0, double t1) {
        List<Stats.Segment> out = new ArrayList<>();
        try (Cursor c = getReadableDatabase().rawQuery("SELECT play_id, start_ts, end_ts, title, artist FROM phone_segments"
                + " WHERE end_ts > ? AND start_ts < ? ORDER BY start_ts", new String[]{num(t0), num(t1)})) {
            while (c.moveToNext()) {
                out.add(new Stats.Segment(c.getLong(0), c.getDouble(1), c.getDouble(2), c.getString(3), c.getString(4)));
            }
        }
        return out;
    }

    // --- история аккаунта ----------------------------------------------------

    @Override
    public List<Stats.Play> plays(LocalDate from, LocalDate to) {
        List<Stats.Play> out = new ArrayList<>();
        try (Cursor c = getReadableDatabase().rawQuery("SELECT day, title, artist, duration_s FROM account_plays"
                        + " WHERE account_uid = ? AND day >= ? AND day < ? ORDER BY rowid",
                new String[]{accountUid, from.toString(), to.toString()})) {
            while (c.moveToNext()) {
                out.add(new Stats.Play(LocalDate.parse(c.getString(0)), c.getString(1), c.getString(2), c.getDouble(3)));
            }
        }
        return out;
    }

    /** Сохраняет треки из истории; возвращает, сколько новых. У уже известных дописывает обложку. */
    int addPlays(List<ContentValues> rows) {
        SQLiteDatabase db = getWritableDatabase();
        int added = 0;
        db.beginTransaction();
        try {
            for (ContentValues v : rows) {
                if (db.insertWithOnConflict("account_plays", null, v, SQLiteDatabase.CONFLICT_IGNORE) != -1) {
                    added++;
                } else if (!v.getAsString("cover").isEmpty()) {
                    db.execSQL("UPDATE account_plays SET cover = ? WHERE account_uid = ? AND day = ? AND track_id = ?"
                                    + " AND context = ? AND seq = ? AND cover = ''",
                            new Object[]{v.getAsString("cover"), v.getAsString("account_uid"), v.getAsString("day"),
                                    v.getAsString("track_id"), v.getAsString("context"), v.getAsInteger("seq")});
                }
            }
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
        synchronized (this) {
            coverCache = null;
        }
        return added;
    }

    /** Фото исполнителя важнее обложки альбома. */
    void addArtistCover(String name, String cover, boolean isPhoto) {
        if (name.isEmpty() || cover.isEmpty()) return;
        SQLiteDatabase db = getWritableDatabase();
        try (Cursor c = db.rawQuery("SELECT cover, is_photo FROM artists WHERE name = ?", new String[]{name})) {
            if (!c.moveToFirst()) {
                ContentValues v = new ContentValues();
                v.put("name", name);
                v.put("cover", cover);
                v.put("is_photo", isPhoto ? 1 : 0);
                db.insert("artists", null, v);
            } else if ((isPhoto && c.getInt(1) == 0) || c.getString(0).isEmpty()) {
                db.execSQL("UPDATE artists SET cover = ?, is_photo = ? WHERE name = ?", new Object[]{cover, isPhoto ? 1 : 0, name});
            }
        }
    }

    @Override
    public synchronized Map<String, String> trackCovers() {
        if (coverCache == null || !accountUid.equals(coverCacheUid)) {
            Map<String, String> m = new HashMap<>();
            try (Cursor c = getReadableDatabase().rawQuery("SELECT title, cover FROM account_plays"
                    + " WHERE account_uid = ? AND cover != '' ORDER BY rowid", new String[]{accountUid})) {
                while (c.moveToNext()) m.put(Stats.norm(c.getString(0)), c.getString(1));
            }
            coverCache = m;
            coverCacheUid = accountUid;
        }
        return coverCache;
    }

    @Override
    public Map<String, String> artistCovers() {
        Map<String, String> m = new HashMap<>();
        try (Cursor c = getReadableDatabase().rawQuery("SELECT name, cover FROM artists", null)) {
            while (c.moveToNext()) m.put(c.getString(0).toLowerCase(Locale.ROOT), c.getString(1));
        }
        return m;
    }

    // --- служебное -----------------------------------------------------------

    String meta(String key) {
        try (Cursor c = getReadableDatabase().rawQuery("SELECT value FROM meta WHERE key = ?", new String[]{key})) {
            return c.moveToFirst() ? c.getString(0) : "";
        }
    }

    void setMeta(String key, String value) {
        getWritableDatabase().execSQL("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", new Object[]{key, value});
    }

    private static String num(double d) {
        return Double.toString(d);
    }
}
