package com.minuttreker.app;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Разбор ответа music-history — то же, что sync_history() в account.py на ПК.
 * Только org.json, без остального Android, чтобы проверять на обычной JVM.
 */
final class History {
    /** Строки для account_plays: account_uid, day, track_id, context, seq, title, artist, duration_s, cover. */
    final List<Map<String, Object>> rows = new ArrayList<>();
    /** Треки без полной модели: «trackId:albumId» → строки, которые надо дозаполнить через /tracks. */
    final Map<String, List<Map<String, Object>>> missing = new LinkedHashMap<>();
    /** {имя, обложка, "1" если это фото исполнителя}. */
    final List<String[]> artistCovers = new ArrayList<>();
    int days;

    static History parse(JSONObject result, String uid) throws JSONException {
        History h = new History();
        JSONArray tabs = result == null ? null : result.optJSONArray("historyTabs");
        Map<String, Integer> repeats = new HashMap<>();
        for (int i = 0; tabs != null && i < tabs.length(); i++) {
            JSONObject tab = tabs.getJSONObject(i);
            String date = str(tab, "date");
            if (date.length() < 10 || !date.substring(0, 10).matches("\\d{4}-\\d{2}-\\d{2}")) continue;
            String day = date.substring(0, 10);
            h.days++;
            JSONArray groups = tab.optJSONArray("items");
            for (int g = 0; groups != null && g < groups.length(); g++) {
                JSONObject group = groups.getJSONObject(g);
                String context = contextKey(group.optJSONObject("context"));
                JSONArray tracks = group.optJSONArray("tracks");
                for (int t = 0; tracks != null && t < tracks.length(); t++) {
                    JSONObject item = tracks.getJSONObject(t);
                    JSONObject data = item.optJSONObject("data");
                    JSONObject id = data == null ? null : data.optJSONObject("itemId");
                    if (!"track".equals(str(item, "type")) || id == null || str(id, "trackId").isEmpty()) continue;
                    String trackId = str(id, "trackId");
                    // Один трек может повторяться в дне — каждый повтор отдельная строка.
                    String key = day + "|" + trackId + "|" + context;
                    int seq = repeats.merge(key, 1, Integer::sum) - 1;
                    Map<String, Object> row = new LinkedHashMap<>();
                    row.put("account_uid", uid);
                    row.put("day", day);
                    row.put("track_id", trackId);
                    row.put("context", context);
                    row.put("seq", seq);
                    row.put("title", "");
                    row.put("artist", "");
                    row.put("duration_s", 0.0);
                    row.put("cover", "");
                    JSONObject full = data.optJSONObject("fullModel");
                    if (full != null && full.has("title")) {
                        h.fill(row, full);
                    } else {
                        String album = str(id, "albumId");
                        h.missing.computeIfAbsent(album.isEmpty() ? trackId : trackId + ":" + album,
                                k -> new ArrayList<>()).add(row);
                    }
                    h.rows.add(row);
                }
            }
        }
        return h;
    }

    void fill(Map<String, Object> row, JSONObject track) {
        String title = str(track, "title");
        if (title.isEmpty()) title = "Без названия";
        String version = str(track, "version");
        row.put("title", version.isEmpty() ? title : title + " (" + version + ")");
        JSONArray artists = track.optJSONArray("artists");
        StringBuilder names = new StringBuilder();
        for (int i = 0; artists != null && i < artists.length(); i++) {
            JSONObject a = artists.optJSONObject(i);
            if (a == null || str(a, "name").isEmpty()) continue;
            if (names.length() > 0) names.append(", ");
            names.append(str(a, "name"));
            JSONObject cover = a.optJSONObject("cover");
            if (cover != null && !str(cover, "uri").isEmpty()) {
                artistCovers.add(new String[]{str(a, "name"), str(cover, "uri"),
                        "from-artist-photos".equals(str(cover, "type")) ? "1" : "0"});
            }
        }
        row.put("artist", names.toString());
        row.put("duration_s", track.optLong("durationMs") / 1000.0);
        row.put("cover", str(track, "coverUri"));
    }

    /** Стабильный ключ источника (альбом, плейлист, волна) — как _context_key на ПК. */
    static String contextKey(JSONObject context) {
        if (context == null) return "";
        JSONObject data = context.optJSONObject("data");
        JSONObject id = data == null ? null : data.optJSONObject("itemId");
        if (id == null) return str(context, "type");
        List<String> parts = new ArrayList<>();
        for (String k : new String[]{"id", "uid", "kind"}) {
            String v = str(id, k);
            if (!v.isEmpty() && !"0".equals(v)) parts.add(v);
        }
        JSONArray seeds = id.optJSONArray("seeds");
        if (seeds != null && seeds.length() > 0) {
            List<String> s = new ArrayList<>();
            for (int i = 0; i < seeds.length(); i++) s.add(seeds.optString(i));
            parts.add(String.join(",", s));
        }
        return str(context, "type") + ":" + String.join(":", parts);
    }

    /** optString из org.json на Android возвращает "null" для JSON null — здесь пустая строка. */
    static String str(JSONObject o, String key) {
        return o == null || o.isNull(key) ? "" : o.optString(key, "");
    }
}
