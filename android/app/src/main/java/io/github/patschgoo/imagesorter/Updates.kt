package io.github.patschgoo.imagesorter

import android.content.Context
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** A newer app on GitHub: looked for twice a day; installing it opens the download in the browser. */
object Updates {
    private const val DOWNLOADS = "https://github.com/patschgoo/ImageSorter/releases/download/"
    private const val LATEST = "https://api.github.com/repos/patschgoo/ImageSorter/releases/latest"

    /** The newer version, or null. Runs on a background thread. */
    fun check(context: Context): String? {
        val store = Store(context)
        if (System.currentTimeMillis() - store.updateChecked > 12 * 3600_000L) {
            try {
                val c = URL(LATEST).openConnection() as HttpURLConnection
                c.connectTimeout = 10_000; c.readTimeout = 10_000
                c.setRequestProperty("User-Agent", "ImageSorter-Android")
                c.setRequestProperty("Accept", "application/vnd.github+json")
                val r = JSONObject(c.inputStream.use { it.readBytes().toString(Charsets.UTF_8) })
                c.disconnect()
                val assets = r.optJSONArray("assets")
                val version = r.optString("tag_name").removePrefix("v")
                val names = if (assets == null) emptyList() else (0 until assets.length()).map { assets.getJSONObject(it).optString("name") }
                store.updateVersion = if (apkName(version, names) != null) version else null
                store.updateChecked = System.currentTimeMillis()
            } catch (e: Exception) {
                return null
            }
        }
        val v = store.updateVersion ?: return null
        return if (newer(v, BuildConfig.VERSION_NAME)) v else null
    }

    /** The APK file on a release: "ImageSorter-<version>-android.apk"; releases before that name was
     *  used have "ImageSorter-android.apk". Null when the release has no Android app. */
    fun apkName(version: String, assets: Collection<String>): String? =
        apkNames(version).firstOrNull { it in assets }

    /** The names an APK of this version may have, the current one first. */
    fun apkNames(version: String) = listOf("ImageSorter-$version-android.apk", "ImageSorter-android.apk")

    /** Where the APK of this version may be, the current name first. */
    fun apkUrls(version: String) = apkNames(version).map { "${DOWNLOADS}v$version/$it" }

    fun newer(a: String, b: String): Boolean {
        val x = a.split(".").map { p -> p.takeWhile { it.isDigit() }.toIntOrNull() ?: 0 }
        val y = b.split(".").map { p -> p.takeWhile { it.isDigit() }.toIntOrNull() ?: 0 }
        for (i in 0 until maxOf(x.size, y.size)) {
            val d = (x.getOrElse(i) { 0 }).compareTo(y.getOrElse(i) { 0 })
            if (d != 0) return d > 0
        }
        return false
    }
}
