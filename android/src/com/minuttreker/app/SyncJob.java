package com.minuttreker.app;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;

/**
 * Фоновая загрузка истории аккаунта раз в 6 часов: Яндекс хранит её 10 дней,
 * так что минуты не потеряются, даже если долго не открывать приложение.
 */
public final class SyncJob extends JobService {
    private static final int JOB_ID = 1;

    static void schedule(Context ctx) {
        JobScheduler js = ctx.getSystemService(JobScheduler.class);
        if (js == null || js.getPendingJob(JOB_ID) != null) return;
        js.schedule(new JobInfo.Builder(JOB_ID, new ComponentName(ctx, SyncJob.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPeriodic(6 * 3600 * 1000L)
                .setPersisted(true)
                .build());
    }

    @Override
    public boolean onStartJob(JobParameters params) {
        new Thread(() -> {
            try {
                CrashLog.install(this);
                Backend.get(this).syncBlocking();
            } catch (java.io.IOException ignored) {
                // нет связи — повторим в следующий раз
            } catch (Throwable e) {
                CrashLog.record("Фоновая загрузка истории", e);
            }
            Backend.get(this).cloud.blocking();
            jobFinished(params, false);
        }, "sync-job").start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return true;
    }
}
