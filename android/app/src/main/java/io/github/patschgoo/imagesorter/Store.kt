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

    /** How the app was set up on first start: "phone" (this phone's photos) or "pc"; null before the choice. */
    var mode: String?
        get() = p.getString("mode", null) ?: if (paired) "pc" else null
        set(v) = p.edit().putString("mode", v).apply()
    /** What the app shows: "phone" or "pc". */
    var view: String
        get() = p.getString("view", null) ?: mode ?: "phone"
        set(v) = p.edit().putString("view", v).apply()

    /** Look for app updates twice a day and install them. */
    var autoUpdate: Boolean
        get() = p.getBoolean("auto_update", true)
        set(v) = p.edit().putBoolean("auto_update", v).apply()
    var updateState: String
        get() = p.getString("update_state", null) ?: "idle"
        set(v) = p.edit().putString("update_state", v).apply()
    var updateError: String?
        get() = p.getString("update_error", null)
        set(v) = p.edit().putString("update_error", v).apply()

    /** The PC's network cards, for waking it (Wake.kt): MAC addresses and broadcast addresses. */
    var wakeMacs: String
        get() = p.getString("wake_macs", null) ?: ""
        set(v) = p.edit().putString("wake_macs", v).apply()
    var wakeBroadcasts: String
        get() = p.getString("wake_broadcasts", null) ?: ""
        set(v) = p.edit().putString("wake_broadcasts", v).apply()
    /** Wake the PC before a backup when it is asleep and there are new photos (at home only). */
    var wakeForBackup: Boolean
        get() = p.getBoolean("wake_for_backup", true)
        set(v) = p.edit().putBoolean("wake_for_backup", v).apply()
    var wakeTried: Long
        get() = p.getLong("wake_tried", 0)
        set(v) = p.edit().putLong("wake_tried", v).apply()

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
