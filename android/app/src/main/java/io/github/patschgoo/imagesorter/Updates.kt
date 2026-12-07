package io.github.patschgoo.imagesorter

import android.content.Context
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** A newer app on GitHub: looked for twice a day; installing it opens the download in the browser. */
object Updates {
    const val APK = "https://github.com/patschgoo/ImageSorter/releases/latest/download/ImageSorter-android.apk"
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
                val hasApk = assets != null && (0 until assets.length()).any { assets.getJSONObject(it).optString("name") == "ImageSorter-android.apk" }
                store.updateVersion = if (hasApk) r.optString("tag_name").removePrefix("v") else null
                store.updateChecked = System.currentTimeMillis()
            } catch (e: Exception) {
                return null
            }
        }
        val v = store.updateVersion ?: return null
        return if (newer(v, BuildConfig.VERSION_NAME)) v else null
    }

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
