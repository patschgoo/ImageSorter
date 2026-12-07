package io.github.patschgoo.imagesorter

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

/** The photos and videos that are on the PC already (sent, or found there), so they are not looked at again. */
class Sent(context: Context) : SQLiteOpenHelper(context.applicationContext, "sent.db", null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE sent (item TEXT PRIMARY KEY, size INTEGER NOT NULL, content_id TEXT, at INTEGER NOT NULL)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {}

    /** item key → size, for every item done. A changed size (edited in place) means: look again. */
    fun all(): Map<String, Long> {
        val out = HashMap<String, Long>()
        readableDatabase.rawQuery("SELECT item, size FROM sent", null).use { c ->
            while (c.moveToNext()) out[c.getString(0)] = c.getLong(1)
        }
        return out
    }

    /** item key → content id, for the items whose content id is known. */
    fun contentIds(): Map<String, String> {
        val out = HashMap<String, String>()
        readableDatabase.rawQuery("SELECT item, content_id FROM sent WHERE content_id IS NOT NULL", null).use { c ->
            while (c.moveToNext()) out[c.getString(0)] = c.getString(1)
        }
        return out
    }

    fun mark(item: String, size: Long, contentId: String?) {
        writableDatabase.insertWithOnConflict("sent", null, ContentValues().apply {
            put("item", item); put("size", size); put("content_id", contentId); put("at", System.currentTimeMillis())
        }, SQLiteDatabase.CONFLICT_REPLACE)
    }

    fun clear() {
        writableDatabase.delete("sent", null, null)
    }
}
