package com.minuttreker.app;

import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * Подсчёт статистики — порт storage.py и stats_payload() из версии для ПК.
 * Без android.*, чтобы проверять на обычной JVM против Python-версии.
 *
 * Источники: точные отрезки прослушивания на телефоне и история аккаунта Яндекса
 * (по дням, без времени — оценка по длине трека). В топе при совпадении
 * трек берётся из точного замера. В карточку истории входят все записи.
 */
final class Stats {
    static final int MIN_PLAY_S = 30;
    static final int TOP_N = 6;
    static final String[] MONTHS_GEN = {"января", "февраля", "марта", "апреля", "мая", "июня", "июля",
            "августа", "сентября", "октября", "ноября", "декабря"};
    static final String[] MONTHS_NOM = {"Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль",
            "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"};
    static final String[] WEEKDAYS = {"Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"};

    static final class Segment {
        final long playId;
        final double start, end;
        final String title, artist;

        Segment(long playId, double start, double end, String title, String artist) {
            this.playId = playId;
            this.start = start;
            this.end = end;
            this.title = title;
            this.artist = artist;
        }
    }

    static final class Play {
        final LocalDate day;
        final String title, artist;
        final double durationS;

        Play(LocalDate day, String title, String artist, double durationS) {
            this.day = day;
            this.title = title;
            this.artist = artist;
            this.durationS = durationS;
        }
    }

    interface Source {
        List<Segment> segments(double t0, double t1);

        /** История текущего аккаунта за [from, to). */
        List<Play> plays(LocalDate from, LocalDate to);

        /** Обложки треков по нормализованному названию. */
        Map<String, String> trackCovers();

        /** Фото исполнителей по имени в нижнем регистре. */
        Map<String, String> artistCovers();
    }

    private Stats() {}

    private static final Pattern BRACKETS = Pattern.compile("[\\(\\[].*?[\\)\\]]");

    /**
     * Ключ сопоставления треков: без регистра, скобок и знаков (как _norm на ПК).
     * Буквы и цифры отбираем вручную: флаг UNICODE_CHARACTER_CLASS Android не поддерживает
     * (Pattern.compile падает), а без него \w на обычной Java не видит кириллицу.
     */
    static String norm(String title) {
        String lower = title.toLowerCase(Locale.ROOT);
        StringBuilder sb = new StringBuilder();
        BRACKETS.matcher(lower).replaceAll("").codePoints().forEach(cp -> {
            if (isWordChar(cp)) sb.appendCodePoint(cp);
        });
        return sb.length() == 0 ? lower.trim() : sb.toString();
    }

    /** То же, что \w в Python без «_»: буквы и любые цифры/числа Юникода. */
    private static boolean isWordChar(int cp) {
        int type = Character.getType(cp);
        return Character.isLetter(cp) || type == Character.DECIMAL_DIGIT_NUMBER
                || type == Character.LETTER_NUMBER || type == Character.OTHER_NUMBER;
    }

    // --- периоды -----------------------------------------------------------

    static LocalDate[] bounds(String kind, LocalDate anchor) {
        if (kind.equals("day")) return new LocalDate[]{anchor, anchor.plusDays(1)};
        if (kind.equals("week")) {
            LocalDate start = anchor.minusDays(anchor.getDayOfWeek().getValue() - 1);
            return new LocalDate[]{start, start.plusDays(7)};
        }
        LocalDate start = anchor.withDayOfMonth(1);
        return new LocalDate[]{start, start.plusMonths(1)};
    }

    static LocalDate shift(String kind, LocalDate anchor, int step) {
        if (kind.equals("day")) return anchor.plusDays(step);
        if (kind.equals("week")) return anchor.plusDays(7L * step);
        return anchor.withDayOfMonth(1).plusMonths(step);
    }

    static String title(String kind, LocalDate start, LocalDate end, LocalDate today) {
        if (kind.equals("day")) {
            long ago = ChronoUnit.DAYS.between(start, today);
            String prefix = ago == 0 ? "Сегодня" : ago == 1 ? "Вчера" : WEEKDAYS[start.getDayOfWeek().getValue() - 1];
            return prefix + ", " + start.getDayOfMonth() + " " + MONTHS_GEN[start.getMonthValue() - 1];
        }
        if (kind.equals("week")) {
            LocalDate last = end.minusDays(1);
            if (start.getMonthValue() == last.getMonthValue()) {
                return start.getDayOfMonth() + " – " + last.getDayOfMonth() + " " + MONTHS_GEN[last.getMonthValue() - 1];
            }
            return start.getDayOfMonth() + " " + MONTHS_GEN[start.getMonthValue() - 1] + " – "
                    + last.getDayOfMonth() + " " + MONTHS_GEN[last.getMonthValue() - 1];
        }
        return MONTHS_NOM[start.getMonthValue() - 1] + " " + start.getYear();
    }

    // --- подсчёт -----------------------------------------------------------

    static final class Day {
        double pc, acc;
        int plays;
        final double[] hours = new double[24];
    }

    private static final class TrackTotal {
        double seconds;
        int plays;
        boolean estimatedPlays;
    }

    private static double ts(LocalDate d, ZoneId zone) {
        return d.atStartOfDay(zone).toEpochSecond();
    }

    /** Минуты по дням периода [start, end); по пути копит секунды треков в tracks («название\u0001исполнитель»). */
    static Map<LocalDate, Day> collect(Source src, LocalDate start, LocalDate end, ZoneId zone,
                                       Map<String, TrackTotal> tracks) {
        double t0 = ts(start, zone), t1 = ts(end, zone);
        Map<LocalDate, Day> days = new HashMap<>();
        Map<LocalDate, Set<String>> exactTitles = new HashMap<>();
        Map<String, Double> playSecs = new LinkedHashMap<>();
        Map<Long, Map<String, Double>> trackPlaySecs = new HashMap<>();

        for (Segment seg : src.segments(t0, t1)) {
            double s = Math.max(seg.start, t0), e = Math.min(seg.end, t1);
            // Режем отрезок по границам часов: так он верно ляжет и в часы, и в дни.
            while (s < e) {
                ZonedDateTime dt = Instant.ofEpochMilli(Math.round(s * 1000)).atZone(zone);
                double hourEnd = dt.truncatedTo(ChronoUnit.HOURS).plusHours(1).toEpochSecond();
                double chunk = Math.min(e, hourEnd) - s;
                LocalDate d = dt.toLocalDate();
                Day day = days.computeIfAbsent(d, k -> new Day());
                day.pc += chunk;
                day.hours[dt.getHour()] += chunk;
                // Без названия — учёт по звуку («играла музыка»): только время, без трека.
                if (!seg.title.isEmpty()) {
                    playSecs.merge(d + "\u0001" + seg.playId, chunk, Double::sum);
                    exactTitles.computeIfAbsent(d, k -> new HashSet<>()).add(norm(seg.title));
                    if (tracks != null) {
                        String track = seg.title + "\u0001" + seg.artist;
                        tracks.computeIfAbsent(track, k -> new TrackTotal()).seconds += chunk;
                        trackPlaySecs.computeIfAbsent(seg.playId, k -> new HashMap<>()).merge(track, chunk, Double::sum);
                    }
                }
                s += chunk;
            }
        }
        for (Map.Entry<String, Double> e : playSecs.entrySet()) {
            if (e.getValue() >= MIN_PLAY_S) {
                days.get(LocalDate.parse(e.getKey().substring(0, e.getKey().indexOf('\u0001')))).plays++;
            }
        }
        if (tracks != null) {
            for (Map<String, Double> byTrack : trackPlaySecs.values()) {
                for (Map.Entry<String, Double> e : byTrack.entrySet()) {
                    if (e.getValue() >= MIN_PLAY_S) tracks.get(e.getKey()).plays++;
                }
            }
        }
        // История аккаунта — отдельная оценка: во «Всего» и в число треков не входит.
        for (Play p : src.plays(start, end)) {
            Day day = days.computeIfAbsent(p.day, k -> new Day());
            day.acc += p.durationS;
            Set<String> exact = exactTitles.get(p.day);
            if (tracks != null && (exact == null || !exact.contains(norm(p.title)))) {
                TrackTotal total = tracks.computeIfAbsent(p.title + "\u0001" + p.artist, k -> new TrackTotal());
                total.seconds += p.durationS;
                total.plays++;
                total.estimatedPlays = true;
            }
        }
        return days;
    }

    /** То же, что stats_payload() на ПК: данные для getView() во фронтенде. */
    static Map<String, Object> payload(Source src, String period, LocalDate anchor, LocalDate today, ZoneId zone,
                                       int nowHour) {
        if (!"day".equals(period) && !"week".equals(period) && !"month".equals(period)) period = "day";
        if (anchor == null || anchor.isAfter(today)) anchor = today;
        LocalDate[] b = bounds(period, anchor);
        LocalDate start = b[0], end = b[1];
        Map<String, TrackTotal> tracks = new LinkedHashMap<>();
        Map<LocalDate, Day> days = collect(src, start, end, zone, tracks);

        double pc = 0, acc = 0;
        int plays = 0;
        for (Day d : days.values()) {
            pc += d.pc;
            acc += d.acc;
            plays += d.plays;
        }

        List<Object> buckets = new ArrayList<>();
        if (period.equals("day")) {
            Day d = days.get(start);
            for (int h = 0; h < 24; h++) {
                Map<String, Object> m = new LinkedHashMap<>();
                m.put("pc", (d == null ? 0 : d.hours[h]) / 60);
                m.put("other", 0.0);
                m.put("current", start.equals(today) && h == nowHour);
                m.put("date", null);
                m.put("title", String.format(Locale.ROOT, "%02d:00 – %02d:00", h, h + 1));
                buckets.add(m);
            }
        } else {
            for (LocalDate d = start; d.isBefore(end); d = d.plusDays(1)) {
                Day day = days.get(d);
                Map<String, Object> m = new LinkedHashMap<>();
                m.put("pc", (day == null ? 0 : day.pc) / 60);
                m.put("other", (day == null ? 0 : day.acc) / 60);
                m.put("current", d.equals(today));
                m.put("date", d.toString());
                m.put("title", WEEKDAYS[d.getDayOfWeek().getValue() - 1] + ", " + d.getDayOfMonth() + " "
                        + MONTHS_GEN[d.getMonthValue() - 1]);
                buckets.add(m);
            }
        }

        LocalDate[] pb = bounds(period, shift(period, anchor, -1));
        double prevTotal = 0;
        for (Day d : collect(src, pb[0], pb[1], zone, null).values()) prevTotal += d.pc;  // только точные
        LocalDate tomorrow = today.plusDays(1);
        long elapsed = Math.max(1, ChronoUnit.DAYS.between(start, end.isBefore(tomorrow) ? end : tomorrow));
        LocalDate next = shift(period, anchor, 1);

        Map<String, String> covers = src.trackCovers();
        Map<String, String> artistCovers = src.artistCovers();
        List<Map.Entry<String, TrackTotal>> ranked = new ArrayList<>(tracks.entrySet());
        ranked.sort((x, y) -> Double.compare(y.getValue().seconds, x.getValue().seconds));  // как в Python
        List<Object> topTracks = new ArrayList<>();
        Map<String, Double> artists = new LinkedHashMap<>();
        for (Map.Entry<String, TrackTotal> e : tracks.entrySet()) {
            String artist = e.getKey().substring(e.getKey().indexOf('\u0001') + 1);
            for (String name : artist.split(",")) {
                if (!name.trim().isEmpty()) artists.merge(name.trim(), e.getValue().seconds, Double::sum);
            }
        }
        for (Map.Entry<String, TrackTotal> e : ranked.subList(0, Math.min(TOP_N, ranked.size()))) {
            String[] parts = e.getKey().split("\u0001", -1);
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("name", parts[0]);
            m.put("artist", parts[1]);
            m.put("min", e.getValue().seconds / 60);
            m.put("plays", e.getValue().plays);
            m.put("estimated_plays", e.getValue().estimatedPlays);
            m.put("cover", coverUrl(covers.get(norm(parts[0]))));
            topTracks.add(m);
        }
        List<Map.Entry<String, Double>> rankedArtists = new ArrayList<>(artists.entrySet());
        rankedArtists.sort((x, y) -> Double.compare(y.getValue(), x.getValue()));
        List<Object> topArtists = new ArrayList<>();
        for (Map.Entry<String, Double> e : rankedArtists.subList(0, Math.min(TOP_N, rankedArtists.size()))) {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("name", e.getKey());
            m.put("min", e.getValue() / 60);
            m.put("cover", coverUrl(artistCovers.get(e.getKey().toLowerCase(Locale.ROOT))));
            topArtists.add(m);
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("period", period);
        out.put("date", anchor.toString());
        out.put("today", today.toString());
        out.put("nav_label", title(period, start, end, today));
        out.put("chart_title", period.equals("day") ? "По часам" : "По дням");
        out.put("prev", shift(period, anchor, -1).toString());
        out.put("next", bounds(period, next)[0].isAfter(today) ? null : next.toString());
        out.put("show_today", today.isBefore(start) || !today.isBefore(end));
        out.put("is_today", period.equals("day") && anchor.equals(today));
        out.put("pc", pc / 60);
        out.put("other", acc / 60);
        out.put("tracks_count", plays);
        out.put("prev_total", prevTotal / 60);
        out.put("days_elapsed", elapsed);
        out.put("buckets", buckets);
        out.put("tracks", topTracks);
        out.put("artists", topArtists);
        return out;
    }

    static double dayTotal(Source src, LocalDate day, ZoneId zone) {
        Day d = collect(src, day, day.plusDays(1), zone, null).get(day);
        return d == null ? 0 : d.pc;  // точные минуты; история аккаунта — отдельно
    }

    /** avatars.yandex.net/...%% → https-ссылка на картинку 200×200. */
    static String coverUrl(String uri) {
        return uri == null || uri.isEmpty() ? "" : "https://" + uri.replace("%%", "200x200");
    }
}
