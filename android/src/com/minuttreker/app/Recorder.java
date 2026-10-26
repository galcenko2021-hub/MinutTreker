package com.minuttreker.app;

/**
 * Превращает события «играет / пауза / сменился трек» в отрезки в базе.
 * То же, что PlaybackRecorder в версии для ПК, только по событиям Android, а не опросом.
 */
final class Recorder {
    interface Sink {
        /** Начинает отрезок; playId == 0 — новое проигрывание. Возвращает {id отрезка, id проигрывания}. */
        long[] begin(double start, String title, String artist, long playId);

        void extend(long segId, double end);
    }

    private final Sink sink;
    private final boolean untitled;  // учёт по звуку: время без названия трека
    private long segId = -1;
    private long playId = 0;
    private String key;  // трек текущего или последнего отрезка

    Recorder(Sink sink) {
        this(sink, false);
    }

    Recorder(Sink sink, boolean untitled) {
        this.sink = sink;
        this.untitled = untitled;
    }

    synchronized void observe(boolean playing, String title, String artist, double now) {
        if (!playing || (!untitled && (title == null || title.isEmpty()))) {
            close(now);
            return;
        }
        String k = title + '\u0001' + (artist == null ? "" : artist);
        if (segId >= 0 && !k.equals(key)) close(now);
        if (segId < 0) {
            long resume = k.equals(key) ? playId : 0;  // тот же трек после паузы — то же проигрывание
            long[] ids = sink.begin(now, title, artist == null ? "" : artist, resume);
            segId = ids[0];
            playId = ids[1];
            key = k;
        }
    }

    /** Периодически сохраняет растущий отрезок, чтобы не потерять время, если процесс убьют. */
    synchronized void flush(double now) {
        if (segId >= 0) sink.extend(segId, now);
    }

    synchronized void close(double now) {
        if (segId >= 0) {
            sink.extend(segId, now);
            segId = -1;
        }
    }

    /** Плеер закрыт: следующий запуск того же трека — новое проигрывание. */
    synchronized void reset(double now) {
        close(now);
        key = null;
    }
}
