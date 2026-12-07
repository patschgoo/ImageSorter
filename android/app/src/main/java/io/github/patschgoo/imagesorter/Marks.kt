package io.github.patschgoo.imagesorter

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONArray
import org.json.JSONObject

/** What the PC got from here of the stars and albums (MarksPlan.kt decides what to send next). */
class Marks(context: Context) : SQLiteOpenHelper(context.applicationContext, "marks.db", null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE stars (item TEXT PRIMARY KEY, cid TEXT NOT NULL)")
        db.execSQL("CREATE TABLE albums (local INTEGER PRIMARY KEY, pc INTEGER NOT NULL, name TEXT NOT NULL)")
        db.execSQL("CREATE TABLE album_items (local INTEGER NOT NULL, item TEXT NOT NULL, cid TEXT NOT NULL, PRIMARY KEY (local, item))")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {}

    private fun stars(): Map<String, String> = readableDatabase.rawQuery("SELECT item, cid FROM stars", null).use { c ->
        HashMap<String, String>().apply { while (c.moveToNext()) put(c.getString(0), c.getString(1)) }
    }

    private fun albums(): Map<Long, MarksPlan.SentAlbum> = readableDatabase.rawQuery("SELECT local, pc, name FROM albums", null).use { c ->
        HashMap<Long, MarksPlan.SentAlbum>().apply { while (c.moveToNext()) put(c.getLong(0), MarksPlan.SentAlbum(c.getInt(1), c.getString(2))) }
    }

    private fun items(): Map<Long, Map<String, String>> = readableDatabase.rawQuery("SELECT local, item, cid FROM album_items", null).use { c ->
        HashMap<Long, HashMap<String, String>>().apply {
            while (c.moveToNext()) getOrPut(c.getLong(0)) { HashMap() }[c.getString(1)] = c.getString(2)
        }
    }

    private inline fun write(block: SQLiteDatabase.() -> Unit) {
        val d = writableDatabase
        d.beginTransaction()
        try { d.block(); d.setTransactionSuccessful() } finally { d.endTransaction() }
    }

    fun clear() = write { delete("stars", null, null); delete("albums", null, null); delete("album_items", null, null) }

    /**
     * Sends the PC what changed in the stars and albums, for the photos it has. Called by each backup run.
     * A refusal (stars and albums turned off for phones on the PC) leaves it for the next run; a PC that
     * cannot be reached throws, like the rest of the backup.
     */
    fun send(context: Context, api: Api) {
        val sent = Sent(context)
        val cids = try { sent.contentIds() } finally { sent.close() }
        if (cids.isEmpty()) return
        val (stars, albums) = Library.marks(context)
        val plan = MarksPlan.plan(cids, Media.allKeys(context), stars,
            albums.map { MarksPlan.PhoneAlbum(it.id, it.name, it.keys) }, stars(), albums(), items())
        if (plan.empty) return
        write {
            plan.forgetStars.forEach { delete("stars", "item = ?", arrayOf(it)) }
            plan.forgetItems.forEach { (a, k) -> delete("album_items", "local = ? AND item = ?", arrayOf(a.toString(), k)) }
            plan.forgetAlbums.forEach {
                delete("albums", "local = ?", arrayOf(it.toString()))
                delete("album_items", "local = ?", arrayOf(it.toString()))
            }
        }
        try {
            for (chunk in plan.star.chunked(CHUNK)) {
                api.marks(JSONObject().put("star", hex(chunk)))
                write { chunk.forEach { insertWithOnConflict("stars", null, ContentValues().apply {
                    put("item", it.key); put("cid", it.cid) }, SQLiteDatabase.CONFLICT_REPLACE) } }
            }
            for (chunk in plan.unstar.chunked(CHUNK)) {
                api.marks(JSONObject().put("unstar", hex(chunk)))
                write { chunk.forEach { delete("stars", "item = ?", arrayOf(it.key)) } }
            }
            for (a in plan.albums) {
                try { sendAlbum(api, a) } catch (e: Api.HttpError) { if (e.status != 400) throw e }   // this one album only
            }
        } catch (e: Api.HttpError) {
            if (e.status == 401 || e.status >= 500) throw e      // otherwise: left for the next backup run
        }
    }

    private fun sendAlbum(api: Api, a: MarksPlan.AlbumChange) {
        var pc = a.pc
        var was = a.was
        val pieces = a.add.chunked(CHUNK).map { it to emptyList<MarksPlan.Mark>() } +
            a.remove.chunked(CHUNK).map { emptyList<MarksPlan.Mark>() to it }
        for ((add, remove) in pieces.ifEmpty { listOf(emptyList<MarksPlan.Mark>() to emptyList()) }) {
            val r = api.marks(JSONObject().put("albums", JSONArray().put(JSONObject()
                .put("pc", pc ?: JSONObject.NULL).put("name", a.name).put("was", was ?: JSONObject.NULL)
                .put("add", hex(add)).put("remove", hex(remove)))))
            val got = r.optJSONArray("albums")?.optJSONObject(0) ?: return
            if (got.isNull("pc")) return            // gone on the PC and nothing to put in
            pc = got.getInt("pc")
            was = a.name
            val local = a.local
            write {
                insertWithOnConflict("albums", null, ContentValues().apply {
                    put("local", local); put("pc", pc); put("name", a.name) }, SQLiteDatabase.CONFLICT_REPLACE)
                add.forEach { insertWithOnConflict("album_items", null, ContentValues().apply {
                    put("local", local); put("item", it.key); put("cid", it.cid) }, SQLiteDatabase.CONFLICT_REPLACE) }
                remove.forEach { delete("album_items", "local = ? AND item = ?", arrayOf(local.toString(), it.key)) }
            }
        }
    }

    private fun hex(marks: List<MarksPlan.Mark>) = JSONArray(marks.map { it.cid.removePrefix(ContentId.PREFIX) })

    companion object {
        private const val CHUNK = 500
    }
}
