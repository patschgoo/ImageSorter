package io.github.patschgoo.imagesorter

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.app.NotificationCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.TimeUnit

/**
 * App updates from the GitHub release page: looked for twice a day (on Wi-Fi), downloaded, and installed.
 *
 * Android asks once before an app installs anything ("Allow from this source"). After the first update
 * the app installed itself, Android 12 and later let it install the next ones without asking again.
 * An update must be signed with the same key as the app on the phone, or Android refuses it.
 */
object AppUpdate {
    private const val PERIODIC = "app-update-check"
    private const val NOW = "app-update-now"
    const val CHANNEL = "updates"
    private const val NOTE_ID = 2
    private const val ACTION = "io.github.patschgoo.imagesorter.UPDATE_STATUS"

    // States shown in Settings.
    const val IDLE = "idle"
    const val CHECKING = "checking"
    const val LATEST = "latest"
    const val DOWNLOADING = "downloading"
    const val INSTALLING = "installing"
    const val NEEDS_OK = "needs_ok"
    const val NEEDS_PERMISSION = "needs_permission"
    const val FAILED = "failed"

    /** Turn the twice-a-day check on or off to match the setting. */
    fun schedule(context: Context) {
        val wm = WorkManager.getInstance(context)
        if (!Store(context).autoUpdate) { wm.cancelUniqueWork(PERIODIC); return }
        wm.enqueueUniquePeriodicWork(PERIODIC, ExistingPeriodicWorkPolicy.KEEP,
            PeriodicWorkRequestBuilder<UpdateWorker>(12, TimeUnit.HOURS)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.UNMETERED).build())
                .setInitialDelay(10, TimeUnit.MINUTES)
                .build())
    }

    /** "Check for updates" in Settings: look now, and install what is found. */
    fun checkNow(context: Context) {
        val store = Store(context)
        if (!Net.online(context)) {        // say so now, rather than wait for a network
            store.updateError = context.getString(R.string.upd_offline)
            store.updateState = FAILED
            return
        }
        store.updateState = CHECKING
        WorkManager.getInstance(context).enqueueUniqueWork(NOW, ExistingWorkPolicy.REPLACE,
            OneTimeWorkRequestBuilder<UpdateWorker>()
                .setInputData(workDataOf("now" to true))
                .build())
    }

    fun canInstall(context: Context): Boolean = context.packageManager.canRequestPackageInstalls()

    fun allowInstalls(context: Context) {
        try {
            context.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + context.packageName))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (e: Exception) { }
    }

    fun channel(context: Context) {
        context.getSystemService(NotificationManager::class.java)?.createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.channel_updates), NotificationManager.IMPORTANCE_DEFAULT))
    }

    private fun download(context: Context, version: String): File {
        val dir = File(context.cacheDir, "updates").apply { mkdirs() }
        dir.listFiles()?.forEach { if (it.name != "ImageSorter-$version.apk") it.delete() }
        val target = File(dir, "ImageSorter-$version.apk")
        if (target.exists() && target.length() > 0) return target
        val part = File(dir, "ImageSorter-$version.apk.part")
        // The name with the version first; older releases have the APK without it.
        var failure: java.io.IOException? = null
        for (url in Updates.apkUrls(version)) {
            val c = URL(url).openConnection() as HttpURLConnection
            c.connectTimeout = 15_000; c.readTimeout = 60_000
            c.instanceFollowRedirects = true
            c.setRequestProperty("User-Agent", "ImageSorter-Android")
            try {
                if (c.responseCode == 404) { failure = java.io.IOException("HTTP 404"); continue }
                if (c.responseCode != 200) throw java.io.IOException("HTTP " + c.responseCode)
                c.inputStream.use { input -> part.outputStream().use { input.copyTo(it) } }
                failure = null
                break
            } finally {
                c.disconnect()
            }
        }
        failure?.let { throw it }
        if (!part.renameTo(target)) throw java.io.IOException("Cannot save the update")
        return target
    }

    private fun install(context: Context, apk: File) {
        val installer = context.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setAppPackageName(context.packageName)
        if (Build.VERSION.SDK_INT >= 31) params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        val id = installer.createSession(params)
        try {
            installer.openSession(id).use { session ->
                session.openWrite("ImageSorter.apk", 0, apk.length()).use { out ->
                    apk.inputStream().use { it.copyTo(out) }
                    session.fsync(out)
                }
                val flags = PendingIntent.FLAG_UPDATE_CURRENT or (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
                val status = PendingIntent.getBroadcast(context, id,
                    Intent(context, UpdateReceiver::class.java).setAction(ACTION), flags)
                session.commit(status.intentSender)
            }
        } catch (e: Exception) {
            runCatching { installer.abandonSession(id) }   // no half-written session left behind
            throw e
        }
    }

    /** Asks the person to tap: Android wants an OK for this update, or the permission to install. */
    fun notify(context: Context, text: String, tap: PendingIntent) {
        channel(context)
        val n = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(context.getString(R.string.app_name))
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setContentIntent(tap)
            .setAutoCancel(true)
            .build()
        try { context.getSystemService(NotificationManager::class.java)?.notify(NOTE_ID, n) } catch (e: SecurityException) { }
    }

    fun settingsTap(context: Context): PendingIntent =
        PendingIntent.getActivity(context, 3, settingsIntent(context), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)

    /** Look for a newer version, download it and install it. */
    suspend fun run(context: Context, now: Boolean) = withContext(Dispatchers.IO) {
        val store = Store(context)
        if (now) store.updateChecked = 0
        store.updateState = CHECKING
        store.updateError = null
        val version = Updates.check(context)
        if (version == null) {
            store.updateState = if (store.updateChecked > 0) LATEST else FAILED
            if (store.updateState == FAILED) store.updateError = context.getString(R.string.upd_offline)
            return@withContext
        }
        if (!canInstall(context)) {
            store.updateState = NEEDS_PERMISSION
            if (!now) notify(context, context.getString(R.string.upd_note_permission, version), settingsTap(context))
            return@withContext
        }
        store.updateState = DOWNLOADING
        try {
            val apk = download(context, version)
            store.updateState = INSTALLING
            install(context, apk)
        } catch (e: Exception) {
            store.updateState = FAILED
            store.updateError = e.message ?: e.javaClass.simpleName
        }
    }
}

class UpdateWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        AppUpdate.run(applicationContext, inputData.getBoolean("now", false))
        return Result.success()
    }
}

/** What Android says about an update being installed. */
class UpdateReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val store = Store(context)
        when (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val confirm = (if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                    else intent.getParcelableExtra(Intent.EXTRA_INTENT)) ?: return
                confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                store.updateState = AppUpdate.NEEDS_OK
                // In front: show Android's question right away. In the background Android does not allow that: a notification instead.
                try { context.startActivity(confirm) } catch (e: Exception) { }
                AppUpdate.notify(context, context.getString(R.string.upd_note_ok, store.updateVersion ?: ""),
                    PendingIntent.getActivity(context, 4, confirm, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
            }
            PackageInstaller.STATUS_SUCCESS -> store.updateState = AppUpdate.LATEST
            else -> {
                store.updateState = AppUpdate.FAILED
                store.updateError = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)
            }
        }
    }
}

/** Opens the app on its Settings screen. */
fun settingsIntent(context: Context) =
    Intent(context, MainActivity::class.java).putExtra(MainActivity.EXTRA_SETTINGS, true).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
