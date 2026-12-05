package com.minuttreker.app;

import java.util.ArrayList;
import java.util.List;

public final class RecorderCheck {
    static final class Sink implements Recorder.Sink {
        final List<double[]> rows = new ArrayList<>();
        public long[] begin(double start, String title, String artist, long playId) {
            rows.add(new double[]{start, start});
            long id = rows.size();
            return new long[]{id, playId == 0 ? id : playId};
        }
        public void extend(long id, double end) { rows.get((int) id - 1)[1] = end; }
    }
    public static void main(String[] args) {
        Sink sink = new Sink();
        RecordingCoordinator c = new RecordingCoordinator(sink);
        c.track(true, "", "", 0); // служба подключена, но названия нет
        if (!c.sound(true, 0)) throw new AssertionError("fallback blocked");
        c.sound.flush(10);
        c.track(true, "Song", "Artist", 10); // немедленный переход, без пересечения
        if (c.sound(true, 11)) throw new AssertionError("double recording");
        c.track.flush(20);
        c.track(false, "Song", "Artist", 20);
        c.sound(true, 20);
        c.sound.flush(30);
        c.sound(false, 30);
        c.resetTrack(30);
        double sum = 0, end = 0;
        for (double[] row : sink.rows) {
            if (row[0] < end) throw new AssertionError("overlapping intervals");
            sum += row[1] - row[0]; end = row[1];
        }
        if (sum != 30) throw new AssertionError("expected 30 seconds, got " + sum);
        c.track(true, "Song", "Artist", 40);
        c.track(false, "Song", "Artist", 45);
        c.track.flush(100); // пауза не растёт при последующих сохранениях
        if (sink.rows.get(sink.rows.size()-1)[1] != 45) throw new AssertionError("pause counted");
        System.out.println("Recorder: OK");
    }
}
