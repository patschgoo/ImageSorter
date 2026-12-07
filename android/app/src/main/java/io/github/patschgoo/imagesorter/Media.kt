package io.github.patschgoo.imagesorter

import android.Manifest
import android.content.ContentUris
import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.ParcelFileDescriptor
import android.provider.MediaStore
import androidx.core.content.ContextCompat
import java.io.FileInputStream
import java.io.IOException
import java.nio.ByteBuffer

/** The phone's photos and videos, from Android's media store. */
object Media {
    data class Item(val key: String, val uri: Uri, val name: String, val size: Long, val modifiedMs: Long, val bucket: String)
    data class Folder(val name: String, val count: Int)

    private val COLLECTIONS: List<Pair<String, Uri>>
        get() = listOf("i" to MediaStore.Images.Media.EXTERNAL_CONTENT_URI, "v" to MediaStore.Video.Media.EXTERNAL_CONTENT_URI)

    /** The media permissions to ask for (Android 13 and later split photos and videos). */
    fun permissions(): Array<String> = when {
        Build.VERSION.SDK_INT >= 33 -> arrayOf(Manifest.permission.READ_MEDIA_IMAGES, Manifest.permission.READ_MEDIA_VIDEO,
            Manifest.permission.ACCESS_MEDIA_LOCATION)
        Build.VERSION.SDK_INT >= 29 -> arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE, Manifest.permission.ACCESS_MEDIA_LOCATION)
        // Android 8 and 9: deleting from Clean up needs the write permission too.
        else -> arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE, Manifest.permission.WRITE_EXTERNAL_STORAGE)
    }

    private fun granted(context: Context, p: String) = ContextCompat.checkSelfPermission(context, p) == PackageManager.PERMISSION_GRANTED

    fun canRead(context: Context): Boolean =
        if (Build.VERSION.SDK_INT >= 33) granted(context, Manifest.permission.READ_MEDIA_IMAGES)
        else granted(context, Manifest.permission.READ_EXTERNAL_STORAGE)

    /** Android 14 and later: the person allowed only some photos ("Select photos"). */
    fun onlySome(context: Context): Boolean =
        Build.VERSION.SDK_INT >= 34 && !granted(context, Manifest.permission.READ_MEDIA_IMAGES) &&
            granted(context, Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED)

    /** The photo folders on the phone, the biggest first. */
    fun folders(context: Context): List<Folder> {
        val counts = HashMap<String, Int>()
        for ((_, uri) in COLLECTIONS) {
            context.contentResolver.query(uri, arrayOf("bucket_display_name"), null, null, null)?.use { c ->
                while (c.moveToNext()) {
                    val b = c.getString(0) ?: continue
                    counts[b] = (counts[b] ?: 0) + 1
                }
            }
        }
        return counts.map { Folder(it.key, it.value) }.sortedByDescending { it.count }
    }

    /** The keys ("i:12", "v:7") of every photo and video on the phone that the app may see (none without access). */
    fun allKeys(context: Context): Set<String> {
        val out = HashSet<String>()
        for ((kind, uri) in COLLECTIONS) {
            try {
                context.contentResolver.query(uri, arrayOf(MediaStore.MediaColumns._ID), null, null, null)?.use { c ->
                    while (c.moveToNext()) out += "$kind:" + c.getLong(0)
                }
            } catch (e: SecurityException) {
            }
        }
        return out
    }

    /** Every photo (and video, if wanted) in these folders, the newest first. */
    fun items(context: Context, folders: Set<String>, videos: Boolean): List<Item> {
        if (folders.isEmpty()) return emptyList()
        val out = ArrayList<Item>()
        val cols = arrayOf(MediaStore.MediaColumns._ID, MediaStore.MediaColumns.DISPLAY_NAME, MediaStore.MediaColumns.SIZE,
            MediaStore.MediaColumns.DATE_MODIFIED, "bucket_display_name")
        val where = StringBuilder("bucket_display_name IN (" + folders.joinToString(",") { "?" } + ")")
        if (Build.VERSION.SDK_INT >= 29) where.append(" AND is_pending = 0")
        for ((kind, uri) in COLLECTIONS) {
            if (kind == "v" && !videos) continue
            context.contentResolver.query(uri, cols, where.toString(), folders.toTypedArray(),
                MediaStore.MediaColumns.DATE_MODIFIED + " DESC")?.use { c ->
                while (c.moveToNext()) {
                    val id = c.getLong(0)
                    val name = c.getString(1) ?: continue
                    val size = c.getLong(2)
                    if (size <= 0) continue
                    out += Item("$kind:$id", ContentUris.withAppendedId(uri, id), name, size, c.getLong(3) * 1000, c.getString(4) ?: "")
                }
            }
        }
        return out.sortedByDescending { it.modifiedMs }
    }

    /** The file as it is, with its GPS position (Android takes it out unless the original is asked for). */
    fun openOriginal(context: Context, uri: Uri): ParcelFileDescriptor {
        if (Build.VERSION.SDK_INT >= 29 && uri.authority == MediaStore.AUTHORITY &&
            granted(context, Manifest.permission.ACCESS_MEDIA_LOCATION)) {
            try {
                return context.contentResolver.openFileDescriptor(MediaStore.setRequireOriginal(uri), "r")
                    ?: throw IOException("Cannot open $uri")
            } catch (e: SecurityException) {
            } catch (e: UnsupportedOperationException) {
            }
        }
        return context.contentResolver.openFileDescriptor(uri, "r") ?: throw IOException("Cannot open $uri")
    }
}

/** A file that is open on the phone, read at any position (for its content id, and in pieces for the upload). */
class OpenFile(private val pfd: ParcelFileDescriptor) : ContentId.Source, AutoCloseable {
    private val stream = FileInputStream(pfd.fileDescriptor)
    private val channel = stream.channel
    override val size: Long = pfd.statSize.takeIf { it >= 0 } ?: channel.size()

    override fun readAt(offset: Long, buf: ByteArray): Int = readAt(offset, buf, buf.size)

    fun readAt(offset: Long, buf: ByteArray, len: Int): Int {
        val bb = ByteBuffer.wrap(buf, 0, len)
        var pos = offset
        while (bb.hasRemaining()) {
            val n = channel.read(bb, pos)
            if (n < 0) break
            pos += n
        }
        return bb.position()
    }

    override fun close() {
        try { stream.close() } catch (e: IOException) { }
        try { pfd.close() } catch (e: IOException) { }
    }
}
