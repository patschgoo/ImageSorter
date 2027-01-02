package io.github.patschgoo.imagesorter

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.pm.ServiceInfo
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.ForegroundInfo
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.Operation
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.IOException
import java.util.concurrent.TimeUnit

/**
 * The backup: new photos and videos go to the PC by themselves, also when the app is closed.
 *
 * Android wakes the app when the media store changes (a photo was taken) and once an hour anyway;
 * each time, the one backup run ("backup") starts if it is not running, when Wi-Fi and charging allow.
 */
object Backup {
    const val RUN = "backup"
    private const val OLD_WATCH = "backup-watch"       // up to 0.17.1; WatchJob does this now
    private const val HOURLY = "backup-hourly"
    const val CHANNEL = "backup"
    private const val NOTE_ID = 1

    fun constraints(store: Store): Constraints = Constraints.Builder()
        .setRequiredNetworkType(if (store.wifiOnly) NetworkType.UNMETERED else NetworkType.CONNECTED)
        .setRequiresCharging(store.chargingOnly)
        .build()

    /** Set up (or take down) the backup to match the settings. Call after any change. */
    fun apply(context: Context) {
        val store = Store(context)
        val wm = WorkManager.getInstance(context)
        if (!store.paired || !store.backupOn) {
            wm.cancelUniqueWork(RUN)
            wm.cancelUniqueWork(OLD_WATCH)
            WatchJob.cancel(context)
            wm.cancelUniqueWork(HOURLY)
            report(context)
            return
        }
        wm.enqueueUniquePeriodicWork(HOURLY, ExistingPeriodicWorkPolicy.UPDATE,
            PeriodicWorkRequestBuilder<KickWorker>(1, TimeUnit.HOURS).build())
        watch(context)
        if (!store.paused) start(context, ExistingWorkPolicy.REPLACE)
        report(context)
    }

    /** Wake up when a photo or video is added. */
    fun watch(context: Context) {
        WorkManager.getInstance(context).cancelUniqueWork(OLD_WATCH)
        WatchJob.schedule(context)
    }

    fun start(context: Context, policy: ExistingWorkPolicy = ExistingWorkPolicy.KEEP): Operation? {
        val store = Store(context)
        if (!store.paired || !store.backupOn || store.paused) return null
        return WorkManager.getInstance(context).enqueueUniqueWork(RUN, policy,
            OneTimeWorkRequestBuilder<BackupWorker>().setConstraints(constraints(store))
                .setBackoffCriteria(BackoffPolicy.LINEAR, 30, TimeUnit.SECONDS).build())
    }

    /** "Send now": also when a run waits for its next try. */
    fun now(context: Context) {
        Store(context).lastError = null
        start(context, ExistingWorkPolicy.REPLACE)
    }

    fun pause(context: Context, paused: Boolean) {
        Store(context).paused = paused
        if (paused) WorkManager.getInstance(context).cancelUniqueWork(RUN) else start(context, ExistingWorkPolicy.REPLACE)
        report(context)
    }

    /** "Camera, Screenshots, videos too, only on Wi-Fi": what the PC shows next to this phone. */
    fun summary(context: Context, store: Store): String {
        val parts = mutableListOf(store.folders.sorted().joinToString(", "))
        if (store.videos) parts += context.getString(R.string.sum_videos)
        if (store.wifiOnly) parts += context.getString(R.string.sum_wifi)
        if (store.chargingOnly) parts += context.getString(R.string.sum_charging)
        if (store.paused) parts += context.getString(R.string.sum_paused)
        return parts.joinToString(", ")
    }

    /** Tell the PC (in the background; a PC that is not reachable now hears it next time). */
    fun report(context: Context) {
        val app = context.applicationContext
        Thread {
            val store = Store(app)
            try { store.api()?.report(store.backupOn, summary(app, store)) } catch (e: Exception) { }
        }.start()
    }

    fun channel(context: Context) {
        if (Build.VERSION.SDK_INT >= 26) {
            val nm = context.getSystemService(NotificationManager::class.java)
            nm.createNotificationChannel(NotificationChannel(CHANNEL, context.getString(R.string.channel_backup),
                NotificationManager.IMPORTANCE_LOW))
        }
    }

    fun foregroundInfo(context: Context, text: String, done: Int, total: Int): ForegroundInfo {
        channel(context)
        val n = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(context.getString(R.string.app_name))
            .setContentText(text)
            .setProgress(total, done, total == 0)
            .setOngoing(true)
            .setSilent(true)
            .build()
        return if (Build.VERSION.SDK_INT >= 29) ForegroundInfo(NOTE_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        else ForegroundInfo(NOTE_ID, n)
    }
}

/** The hourly timer: starts the backup run, in case a new photo went unnoticed. */
class KickWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val store = Store(applicationContext)
        if (store.paired && store.backupOn) {
            Backup.start(applicationContext)
            if (!WatchJob.waiting(applicationContext)) Backup.watch(applicationContext)
        }
        return Result.success()
    }
}

/** One backup run: everything in the chosen folders that the PC does not have yet. */
class BackupWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    /** Try again after 30 seconds, 1 minute, 1½ and so on; after about half an hour the hourly look takes over. */
    private fun again(): Result = if (isStopped || runAttemptCount < 10) Result.retry() else Result.success()

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val ctx = applicationContext
        val store = Store(ctx)
        val api = store.api() ?: return@withContext Result.success()
        if (!store.backupOn || store.paused || !Media.canRead(ctx)) return@withContext Result.success()
        val sent = Sent(ctx)
        try {
            val me = try {
                api.me()
            } catch (e: IOException) {
                // The PC may be asleep: at home, wake it when there is something to send (Wake.kt).
                if (e is Api.HttpError || !store.wakeForBackup || !Wake.known(store) || !Wake.onWifi(ctx)) throw e
                val sentBefore = sent.all()
                val pending = Media.items(ctx, store.folders, store.videos).any { sentBefore[it.key] != it.size }
                if (!pending) throw e
                store.lastError = ctx.getString(R.string.err_unreachable)
                setProgress(workDataOf("waking" to true))
                if (!Wake.andWait(ctx, store, api) { isStopped }) throw e
                setProgress(workDataOf())
                api.me()
            }
            Wake.remember(store, me)
            if (!me.optBoolean("upload")) {
                store.lastError = ctx.getString(R.string.err_upload_off)
                return@withContext Result.success()
            }
            val done = sent.all()
            val todo = Media.items(ctx, store.folders, store.videos).filter { done[it.key] != it.size }
            var n = 0
            var newOnPc = 0
            var refused: String? = null          // a file the PC would not take (the others still went)
            val uploader = Uploader(api)
            for (batch in todo.chunked(100)) {
                // Which of these does the PC have already (sent before, or found there some other way)?
                val ids = HashMap<String, String>()
                for (item in batch) {
                    if (isStopped) return@withContext Result.retry()
                    try {
                        OpenFile(Media.openOriginal(ctx, item.uri)).use { ids[item.key] = ContentId.of(it) }
                    } catch (e: IOException) {
                    } catch (e: SecurityException) {
                    }
                }
                val known = api.known(ids.values.toList())
                for (item in batch) {
                    val cid = ids[item.key] ?: continue
                    n++
                    if (cid in known) { sent.mark(item.key, item.size, cid); continue }
                    if (isStopped) return@withContext Result.retry()
                    val text = ctx.getString(R.string.note_sending, n, todo.size)
                    try { setForeground(Backup.foregroundInfo(ctx, text, n, todo.size)) } catch (e: Exception) { }
                    setProgress(workDataOf("done" to n, "total" to todo.size, "name" to item.name, "bytes" to 0L, "size" to item.size))
                    try {
                        OpenFile(Media.openOriginal(ctx, item.uri)).use { f ->
                            val status = uploader.send(f, cid, item.name, item.modifiedMs, { isStopped }) { bytes ->
                                setProgressAsync(workDataOf("done" to n, "total" to todo.size, "name" to item.name,
                                    "bytes" to bytes, "size" to f.size))
                            }
                            if (status == "saved") newOnPc++
                        }
                    } catch (e: Api.HttpError) {
                        // The PC refused this one file (too big, not a photo...): note it and go on with the
                        // others, so one file does not hold back every later backup. Other answers stop the run.
                        if (e.status !in 400..499 || e.status in listOf(401, 403, 409)) throw e
                        refused = item.name + ": " + e.message
                        continue
                    } catch (e: java.io.FileNotFoundException) {
                        continue        // deleted on the phone while the backup ran
                    } catch (e: SecurityException) {
                        continue        // no access to this file any more
                    }
                    sent.mark(item.key, item.size, cid)
                    store.sentTotal = store.sentTotal + 1
                }
            }
            // Stars and albums set in the app, for the photos the PC has now.
            if (me.optBoolean("edit", true)) {
                val marks = Marks(ctx)
                try { marks.send(ctx, api) } finally { marks.close() }
            }
            store.lastDone = System.currentTimeMillis()
            store.lastError = refused
            Backup.report(ctx)
            Result.success()
        } catch (e: InterruptedException) {
            Result.retry()
        } catch (e: Api.HttpError) {
            store.lastError = when (e.status) {
                401 -> ctx.getString(R.string.err_unpaired)
                403 -> ctx.getString(R.string.err_upload_off)
                507 -> e.message
                else -> e.message
            }
            if (e.status >= 500 && e.status != 507) again() else Result.success()
        } catch (e: IOException) {
            // Stopped because the Wi-Fi went away: that is no problem with the PC, the run goes on when it is back.
            if (!isStopped) store.lastError = ctx.getString(R.string.err_unreachable)
            again()
        } finally {
            sent.close()
        }
    }
}
