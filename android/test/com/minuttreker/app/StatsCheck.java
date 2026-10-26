package com.minuttreker.app;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Сверка Java-порта статистики с Python-версией (android/test/check_stats.py):
 * читает данные и запросы из TSV, печатает ответы payload() по одному JSON на строку.
 */
public final class StatsCheck {
    public static void main(String[] args) throws IOException {
        List<Stats.Segment> segs = new ArrayList<>();
        List<Stats.Play> plays = new ArrayList<>();
        Map<String, String> covers = new HashMap<>();
        Map<String, String> artistCovers = new HashMap<>();
        for (String line : Files.readAllLines(Paths.get(args[0]), StandardCharsets.UTF_8)) {
            String[] f = line.split("\t", -1);
            switch (f[0]) {
                case "S": segs.add(new Stats.Segment(Long.parseLong(f[1]), Double.parseDouble(f[2]),
                        Double.parseDouble(f[3]), f[4], f[5])); break;
                case "P": plays.add(new Stats.Play(LocalDate.parse(f[1]), f[2], f[3], Double.parseDouble(f[4]))); break;
                case "C": covers.put(f[1], f[2]); break;
                case "A": artistCovers.put(f[1], f[2]); break;
                default: break;
            }
        }
        Stats.Source src = new Stats.Source() {
            public List<Stats.Segment> segments(double t0, double t1) {
                List<Stats.Segment> out = new ArrayList<>();
                for (Stats.Segment s : segs) if (s.end > t0 && s.start < t1) out.add(s);
                out.sort((a, b) -> Double.compare(a.start, b.start));  // как Db: ORDER BY start_ts
                return out;
            }

            public List<Stats.Play> plays(LocalDate from, LocalDate to) {
                List<Stats.Play> out = new ArrayList<>();
                for (Stats.Play p : plays) if (!p.day.isBefore(from) && p.day.isBefore(to)) out.add(p);
                return out;
            }

            public Map<String, String> trackCovers() { return covers; }

            public Map<String, String> artistCovers() { return artistCovers; }
        };
        StringBuilder out = new StringBuilder();
        for (String line : Files.readAllLines(Paths.get(args[1]), StandardCharsets.UTF_8)) {
            String[] q = line.split("\t", -1);
            out.append(Json.write(Stats.payload(src, q[0], q[1].isEmpty() ? null : LocalDate.parse(q[1]),
                    LocalDate.parse(q[2]), ZoneId.systemDefault(), Integer.parseInt(q[3])))).append('\n');
        }
        out.append("NORM\t").append(Stats.norm("Кино [Live] — Группа крови (Remix)")).append('\n');
        Files.write(Paths.get(args[2]), out.toString().getBytes(StandardCharsets.UTF_8));
    }
}
