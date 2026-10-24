package com.minuttreker.app;

import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.List;
import java.util.Map;

/** Разбирает сохранённый ответ music-history и печатает строки account_plays в TSV для сверки с Python. */
public final class HistoryCheck {
    public static void main(String[] args) throws Exception {
        String text = new String(Files.readAllBytes(Paths.get(args[0])), StandardCharsets.UTF_8);
        History h = History.parse(new JSONObject(text), args[1]);
        StringBuilder out = new StringBuilder();
        out.append("DAYS\t").append(h.days).append('\t').append(h.missing.size()).append('\n');
        for (Map<String, Object> r : h.rows) {
            out.append(r.get("day")).append('\t').append(r.get("track_id")).append('\t').append(r.get("context"))
                    .append('\t').append(r.get("seq")).append('\t').append(r.get("title")).append('\t')
                    .append(r.get("artist")).append('\t').append(r.get("duration_s")).append('\t')
                    .append(r.get("cover")).append('\n');
        }
        for (String[] a : h.artistCovers) out.append("ART\t").append(String.join("\t", a)).append('\n');
        Files.write(Paths.get(args[2]), out.toString().getBytes(StandardCharsets.UTF_8));
    }
}
