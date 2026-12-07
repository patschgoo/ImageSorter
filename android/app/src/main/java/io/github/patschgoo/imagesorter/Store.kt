package io.github.patschgoo.imagesorter

import android.content.Context

/** What the app keeps: the PC it is paired with, and the backup's settings and state. */
class Store(context: Context) {
    private val p = context.applicationContext.getSharedPreferences("imagesorter", Context.MODE_PRIVATE)

    var base: String?
        get() = p.getString("base", null)
        set(v) = p.edit().putString("base", v).apply()
    var key: String?
        get() = p.getString("key", null)
        set(v) = p.edit().putString("key", v).apply()
    var name: String
        get() = p.getString("name", null) ?: "Phone"
        set(v) = p.edit().putString("name", v).apply()

    val paired: Boolean get() = base != null && key != null

    /** Send new photos by themselves. */
    var backupOn: Boolean
        get() = p.getBoolean("backup_on", false)
        set(v) = p.edit().putBoolean("backup_on", v).apply()
    /** Paused by hand (Pause on the Backup screen) until Resume. */
    var paused: Boolean
        get() = p.getBoolean("paused", false)
        set(v) = p.edit().putBoolean("paused", v).apply()
    /** The phone's photo folders (MediaStore buckets) that are sent. */
    var folders: Set<String>
        get() = p.getStringSet("folders", null) ?: setOf("Camera")
        set(v) = p.edit().putStringSet("folders", v).apply()
    var wifiOnly: Boolean
        get() = p.getBoolean("wifi_only", true)
        set(v) = p.edit().putBoolean("wifi_only", v).apply()
    var chargingOnly: Boolean
        get() = p.getBoolean("charging_only", false)
        set(v) = p.edit().putBoolean("charging_only", v).apply()
    var videos: Boolean
        get() = p.getBoolean("videos", true)
        set(v) = p.edit().putBoolean("videos", v).apply()

    /** When the last backup run finished with everything sent (ms), and how many files went so far. */
    var lastDone: Long
        get() = p.getLong("last_done", 0)
        set(v) = p.edit().putLong("last_done", v).apply()
    var sentTotal: Int
        get() = p.getInt("sent_total", 0)
        set(v) = p.edit().putInt("sent_total", v).apply()
    /** The last problem the backup ran into, in words, or null. */
    var lastError: String?
        get() = p.getString("last_error", null)
        set(v) = p.edit().putString("last_error", v).apply()
    /** When the app last looked for a new version on GitHub (ms). */
    var updateChecked: Long
        get() = p.getLong("update_checked", 0)
        set(v) = p.edit().putLong("update_checked", v).apply()
    var updateVersion: String?
        get() = p.getString("update_version", null)
        set(v) = p.edit().putString("update_version", v).apply()

    fun api(): Api? = if (paired) Api(base!!, key) else null

    fun forget() {
        p.edit().remove("base").remove("key").putBoolean("backup_on", false).remove("last_error").apply()
    }

    fun onChange(listener: () -> Unit): () -> Unit {
        val l = android.content.SharedPreferences.OnSharedPreferenceChangeListener { _, _ -> listener() }
        p.registerOnSharedPreferenceChangeListener(l)
        return { p.unregisterOnSharedPreferenceChangeListener(l) }
    }
}
