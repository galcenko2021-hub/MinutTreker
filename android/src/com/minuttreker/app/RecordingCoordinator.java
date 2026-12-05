package com.minuttreker.app;

/** Согласует переходы между источниками. Один момент времени принадлежит одному источнику. */
final class RecordingCoordinator {
    final Recorder track;
    final Recorder sound;
    private boolean trackActive;

    RecordingCoordinator(Recorder.Sink sink) {
        track = new Recorder(sink);
        sound = new Recorder(sink, true);
    }

    synchronized boolean track(boolean playing, String title, String artist, double now) {
        boolean valid = playing && title != null && !title.isEmpty();
        if (valid) sound.close(now);
        track.observe(valid, title, artist, now);
        trackActive = valid;
        return valid;
    }

    synchronized boolean sound(boolean playing, double now) {
        boolean count = playing && !trackActive;
        sound.observe(count, "", "", now);
        return count;
    }

    synchronized void resetTrack(double now) {
        track.reset(now);
        trackActive = false;
    }
}
