package io.github.patschgoo.imagesorter

import android.app.DownloadManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.widget.Toast
import androidx.core.content.FileProvider
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/** Download and Share in the phone page's photo view, inside the app (a WebView does neither by itself). */
object Saving {
    private fun url(base: String, path: String) = base.trimEnd('/') + "/" + path.trimStart('/')

    /** A name that is only a file name: never a folder, never empty. */
    private fun safeName(name: String): String =
        name.substringAfterLast('/').substringAfterLast('\\').replace(Regex("[\\u0000-\\u001f:*?\"<>|]"), "_").ifBlank { "ImageSorter" }

    /** Into the phone's Downloads, with Android's own notification; it shows in the gallery when done. */
    fun download(context: Context, base: String, key: String, path: String, name: String) {
        try {
            val req = DownloadManager.Request(Uri.parse(url(base, path)))
                .addRequestHeader("X-Token", key)
                .setTitle(safeName(name))
                .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, safeName(name))
            (context.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager).enqueue(req)
        } catch (e: Exception) {
            Toast.makeText(context, R.string.save_failed, Toast.LENGTH_LONG).show()
        }
    }

    /** Fetched into the app's cache (only the last few stay), then Android's share menu. done(false) if it failed. */
    fun share(context: Context, base: String, key: String, path: String, name: String, mime: String, done: (Boolean) -> Unit) {
        val main = Handler(Looper.getMainLooper())
        Thread {
            val ok = try {
                val dir = File(context.cacheDir, "shared").apply { mkdirs() }
                dir.listFiles()?.sortedByDescending { it.lastModified() }?.drop(3)?.forEach { it.delete() }
                val file = File(dir, safeName(name))
                val c = URL(url(base, path)).openConnection() as HttpURLConnection
                c.connectTimeout = 15_000
                c.readTimeout = 120_000
                c.setRequestProperty("User-Agent", "ImageSorter-Android/" + BuildConfig.VERSION_NAME)
                c.setRequestProperty("X-Token", key)
                try {
                    if (c.responseCode != 200) throw java.io.IOException("HTTP ${c.responseCode}")
                    c.inputStream.use { input -> file.outputStream().use { input.copyTo(it) } }
                } finally {
                    c.disconnect()
                }
                main.post {
                    val uri = FileProvider.getUriForFile(context, context.packageName + ".shared", file)
                    val send = Intent(Intent.ACTION_SEND).setType(mime).putExtra(Intent.EXTRA_STREAM, uri)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    context.startActivity(Intent.createChooser(send, null).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
                }
                true
            } catch (e: Exception) {
                main.post { Toast.makeText(context, R.string.save_failed, Toast.LENGTH_LONG).show() }
                false
            }
            main.post { done(ok) }
        }.start()
    }
}
