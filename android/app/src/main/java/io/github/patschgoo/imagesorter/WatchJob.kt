package io.github.patschgoo.imagesorter

import android.app.Application
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.provider.MediaStore
import java.util.concurrent.TimeUnit

/**
 * Wakes the backup when a photo or video is added, also after the app was swiped away.
 *
 * This is a job of the app's own, not one of WorkManager's: when the app starts again after being swiped away,
 * WorkManager takes that for a "force stop" and plans all its work anew, and the run that Android had just
 * started for the new photo is lost with it. Android itself keeps this job.
 */
class WatchJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        Thread {
            val store = Store(this)
            if (store.paired && store.backupOn) {
                // Wait until the run is written down: Android may end the process once this job is over.
                try { Backup.start(this)?.result?.get(30, TimeUnit.SECONDS) } catch (e: Exception) { }
                schedule(this)        // Android allows one wake-up for each request: ask again
            }
            jobFinished(params, false)
        }.start()
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = false

    companion object {
        // Ids are shared with WorkManager, which counts up from 0.
        private const val ID = 2_000_000_001

        fun schedule(context: Context) {
            val flags = JobInfo.TriggerContentUri.FLAG_NOTIFY_FOR_DESCENDANTS
            val job = JobInfo.Builder(ID, ComponentName(context, WatchJob::class.java))
                .addTriggerContentUri(JobInfo.TriggerContentUri(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, flags))
                .addTriggerContentUri(JobInfo.TriggerContentUri(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, flags))
                .setTriggerContentUpdateDelay(TimeUnit.SECONDS.toMillis(10))
                .setTriggerContentMaxDelay(TimeUnit.MINUTES.toMillis(2))
                .build()
            try { scheduler(context)?.schedule(job) } catch (e: Exception) { }      // the hourly look still runs
        }

        fun cancel(context: Context) { scheduler(context)?.cancel(ID) }

        fun waiting(context: Context): Boolean = scheduler(context)?.getPendingJob(ID) != null

        private fun scheduler(context: Context) = context.getSystemService(JobScheduler::class.java)
    }
}

/** Runs whenever Android starts the app, also in the background: after a restart of the phone the watch is gone. */
class App : Application() {
    override fun onCreate() {
        super.onCreate()
        val store = Store(this)
        if (store.paired && store.backupOn && !WatchJob.waiting(this)) Backup.watch(this)
    }
}
