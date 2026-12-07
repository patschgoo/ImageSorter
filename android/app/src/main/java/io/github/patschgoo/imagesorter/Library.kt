package io.github.patschgoo.imagesorter

import android.content.ContentUris
import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import android.graphics.Bitmap
import android.location.Geocoder
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.ParcelFileDescriptor
import android.os.StatFs
import android.provider.MediaStore
import android.util.LruCache
import android.util.Size
import androidx.exifinterface.media.ExifInterface
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.util.Locale
import kotlin.math.floor

/** What kind of picture it is, from the folder it is in. */
enum class Kind { CAMERA, SCREENSHOTS, WHATSAPP, DOWNLOADS, OTHER }

/** One photo or video on this phone. [key] is the same as the backup's ("i:12" / "v:7"). */
data class Photo(
    val key: String, val uri: Uri, val video: Boolean, val name: String, val size: Long, val taken: Long,
    val bucket: String, val path: String, val width: Int, val height: Int, val durationMs: Long, val mime: String,
) {
    val kind: Kind = kindOf(path, bucket)

    companion object {
        fun kindOf(path: String, bucket: String): Kind {
            val p = path.lowercase(Locale.ROOT)
            val b = bucket.lowercase(Locale.ROOT)
            return when {
                "screenshot" in p || "screenshot" in b -> Kind.SCREENSHOTS
                "whatsapp" in p || "whatsapp" in b -> Kind.WHATSAPP
                p.startsWith("download") || "/download" in p || b == "download" || b == "downloads" -> Kind.DOWNLOADS
                p.startsWith("dcim/") || "/dcim/" in p || b == "camera" -> Kind.CAMERA
                else -> Kind.OTHER
            }
        }
    }
}

data class Album(val id: Long, val name: String, val keys: List<String>)

/** Everything the phone-only screens show, at one moment. */
data class Snapshot(
    val loaded: Boolean = false,
    val photos: List<Photo> = emptyList(),
    val stars: Set<String> = emptySet(),
    val albums: List<Album> = emptyList(),
    /** key → place name (or "47.55°, 9.68°" when no name could be found). */
    val places: Map<String, String> = emptyMap(),
    /** key → lat/lon, for "Open in maps". */
    val points: Map<String, Pair<Double, Double>> = emptyMap(),
    /** Photos and videos the PC has: sent by the backup and not changed since. */
    val onPc: Set<String> = emptySet(),
    /** How many photos still wait to be looked at for their place. */
    val placesLeft: Int = 0,
) {
    val byKey: Map<String, Photo> by lazy { photos.associateBy { it.key } }
    fun albumsOf(key: String) = albums.filter { key in it.keys }
}

/** The app's own small library on the phone: stars, albums, and the places found in the photos. */
private class LibraryDb(context: Context) : SQLiteOpenHelper(context.applicationContext, "library.db", null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE stars (item TEXT PRIMARY KEY, at INTEGER NOT NULL)")
        db.execSQL("CREATE TABLE albums (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, at INTEGER NOT NULL)")
        db.execSQL("CREATE TABLE album_items (album INTEGER NOT NULL, item TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY (album, item))")
        // lat/lon are null for a photo without a position; size tells when to look again.
        db.execSQL("CREATE TABLE points (item TEXT PRIMARY KEY, size INTEGER NOT NULL, lat REAL, lon REAL)")
        db.execSQL("CREATE TABLE cells (cell TEXT PRIMARY KEY, name TEXT NOT NULL)")
        db.execSQL("CREATE TABLE content_ids (item TEXT PRIMARY KEY, size INTEGER NOT NULL, cid TEXT NOT NULL)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {}
}

/** The phone's photos and videos for the phone-only screens, kept up to date by [refresh]. */
object Library {
    private val state = MutableStateFlow(Snapshot())
    val snapshot: StateFlow<Snapshot> = state
    private val lock = Mutex()
    private val placeLock = Mutex()
    private var db: LibraryDb? = null

    private fun db(context: Context): SQLiteDatabase {
        val d = db ?: LibraryDb(context).also { db = it }
        return d.writableDatabase
    }

    /** Reads the media store again (the app came back, or something was deleted). */
    suspend fun refresh(context: Context) = withContext(Dispatchers.IO) {
        lock.withLock {
            val ctx = context.applicationContext
            if (!Media.canRead(ctx) && !Media.onlySome(ctx)) {
                state.value = Snapshot(loaded = true)
                return@withLock
            }
            val photos = scan(ctx)
            val d = db(ctx)
            val sent = Sent(ctx).let { s -> try { s.all() } finally { s.close() } }
            val onPc = photos.filter { sent[it.key] == it.size }.mapTo(HashSet()) { it.key }
            val (points, places) = readPlaces(d)
            state.value = Snapshot(true, photos, readStars(d), readAlbums(d), places, points, onPc, state.value.placesLeft)
        }
        findPlaces(context.applicationContext)
    }

    private fun scan(context: Context): List<Photo> {
        val out = ArrayList<Photo>()
        val q = Build.VERSION.SDK_INT >= 29
        for (video in listOf(false, true)) {
            val uri = if (video) MediaStore.Video.Media.EXTERNAL_CONTENT_URI else MediaStore.Images.Media.EXTERNAL_CONTENT_URI
            val cols = arrayListOf(MediaStore.MediaColumns._ID, MediaStore.MediaColumns.DISPLAY_NAME, MediaStore.MediaColumns.SIZE,
                "datetaken", MediaStore.MediaColumns.DATE_MODIFIED, "bucket_display_name",
                if (q) "relative_path" else "_data", MediaStore.MediaColumns.WIDTH, MediaStore.MediaColumns.HEIGHT,
                MediaStore.MediaColumns.MIME_TYPE)
            if (video) cols += "duration"
            val where = if (q) "is_pending = 0" else null
            try {
                context.contentResolver.query(uri, cols.toTypedArray(), where, null, null)?.use { c ->
                    while (c.moveToNext()) {
                        val id = c.getLong(0)
                        val size = c.getLong(2)
                        if (size <= 0) continue
                        val taken = c.getLong(3).takeIf { it > 0 } ?: (c.getLong(4) * 1000)
                        out += Photo(
                            key = (if (video) "v:" else "i:") + id,
                            uri = ContentUris.withAppendedId(uri, id),
                            video = video,
                            name = c.getString(1) ?: "",
                            size = size,
                            taken = taken,
                            bucket = c.getString(5) ?: "",
                            path = c.getString(6) ?: "",
                            width = c.getInt(7),
                            height = c.getInt(8),
                            mime = c.getString(9) ?: (if (video) "video/*" else "image/*"),
                            durationMs = if (video) c.getLong(10) else 0,
                        )
                    }
                }
            } catch (e: Exception) {
            }
        }
        out.sortByDescending { it.taken }
        return out
    }

    private fun readStars(d: SQLiteDatabase): Set<String> =
        d.rawQuery("SELECT item FROM stars", null).use { c -> HashSet<String>().apply { while (c.moveToNext()) add(c.getString(0)) } }

    private fun readAlbums(d: SQLiteDatabase): List<Album> {
        val items = HashMap<Long, MutableList<String>>()
        d.rawQuery("SELECT album, item FROM album_items ORDER BY at DESC", null).use { c ->
            while (c.moveToNext()) items.getOrPut(c.getLong(0)) { ArrayList() } += c.getString(1)
        }
        return d.rawQuery("SELECT id, name FROM albums ORDER BY at DESC", null).use { c ->
            ArrayList<Album>().apply { while (c.moveToNext()) add(Album(c.getLong(0), c.getString(1), items[c.getLong(0)] ?: emptyList())) }
        }
    }

    private fun cellOf(lat: Double, lon: Double) = "%.2f,%.2f".format(Locale.ROOT, floor(lat * 20) / 20, floor(lon * 20) / 20)
    private fun coords(lat: Double, lon: Double) = "%.2f°, %.2f°".format(Locale.getDefault(), lat, lon)

    private fun readPlaces(d: SQLiteDatabase): Pair<Map<String, Pair<Double, Double>>, Map<String, String>> {
        val names = HashMap<String, String>()
        d.rawQuery("SELECT cell, name FROM cells", null).use { c -> while (c.moveToNext()) names[c.getString(0)] = c.getString(1) }
        val points = HashMap<String, Pair<Double, Double>>()
        val places = HashMap<String, String>()
        d.rawQuery("SELECT item, lat, lon FROM points WHERE lat IS NOT NULL", null).use { c ->
            while (c.moveToNext()) {
                val lat = c.getDouble(1); val lon = c.getDouble(2)
                points[c.getString(0)] = lat to lon
                places[c.getString(0)] = names[cellOf(lat, lon)] ?: coords(lat, lon)
            }
        }
        return points to places
    }

    /** Reads the GPS position of photos not looked at yet, and names the places (when online). */
    private suspend fun findPlaces(context: Context) {
        if (!placeLock.tryLock()) return
        try {
            val d = db(context)
            val done = HashMap<String, Long>()
            d.rawQuery("SELECT item, size FROM points", null).use { c -> while (c.moveToNext()) done[c.getString(0)] = c.getLong(1) }
            val todo = state.value.photos.filter { done[it.key] != it.size }
            var left = todo.size
            state.value = state.value.copy(placesLeft = left)
            for ((i, p) in todo.withIndex()) {
                val ll = try { positionOf(context, p) } catch (e: Exception) { null }
                d.insertWithOnConflict("points", null, ContentValues().apply {
                    put("item", p.key); put("size", p.size)
                    if (ll != null) { put("lat", ll.first); put("lon", ll.second) } else { putNull("lat"); putNull("lon") }
                }, SQLiteDatabase.CONFLICT_REPLACE)
                left--
                if (i % 100 == 99 || left == 0) {
                    nameCells(context, d)
                    val (points, places) = readPlaces(d)
                    state.value = state.value.copy(points = points, places = places, placesLeft = left)
                }
            }
            nameCells(context, d)
            val (points, places) = readPlaces(d)
            state.value = state.value.copy(points = points, places = places, placesLeft = 0)
        } finally {
            placeLock.unlock()
        }
    }

    private fun positionOf(context: Context, p: Photo): Pair<Double, Double>? {
        Media.openOriginal(context, p.uri).use { pfd ->
            if (p.video) {
                val r = MediaMetadataRetriever()
                try {
                    r.setDataSource(pfd.fileDescriptor)
                    val loc = r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_LOCATION) ?: return null
                    // ISO 6709, like "+47.5512+009.6834/"
                    val m = Regex("([+-]\\d+(?:\\.\\d+)?)([+-]\\d+(?:\\.\\d+)?)").find(loc) ?: return null
                    val lat = m.groupValues[1].toDouble(); val lon = m.groupValues[2].toDouble()
                    return if (lat == 0.0 && lon == 0.0) null else lat to lon
                } finally {
                    try { r.release() } catch (e: Exception) { }
                }
            }
            ParcelFileDescriptor.AutoCloseInputStream(pfd.dup()).use { input ->
                val ll = ExifInterface(input).latLong ?: return null
                return if (ll[0] == 0.0 && ll[1] == 0.0) null else ll[0] to ll[1]
            }
        }
    }

    /** Names the places that have none yet, with Android's geocoder (needs the internet; tried again next time). */
    @Suppress("DEPRECATION")
    private fun nameCells(context: Context, d: SQLiteDatabase) {
        if (!Geocoder.isPresent()) return
        val named = HashSet<String>()
        d.rawQuery("SELECT cell FROM cells", null).use { c -> while (c.moveToNext()) named += c.getString(0) }
        val cells = HashMap<String, Pair<Double, Double>>()
        d.rawQuery("SELECT lat, lon FROM points WHERE lat IS NOT NULL", null).use { c ->
            while (c.moveToNext()) {
                val lat = c.getDouble(0); val lon = c.getDouble(1)
                val cell = cellOf(lat, lon)
                if (cell !in named) cells.putIfAbsent(cell, lat to lon)
            }
        }
        if (cells.isEmpty()) return
        val geo = Geocoder(context, Locale.getDefault())
        for ((cell, ll) in cells) {
            val a = try { geo.getFromLocation(ll.first, ll.second, 1)?.firstOrNull() } catch (e: Exception) { return } ?: continue
            val town = a.locality ?: a.subAdminArea ?: a.adminArea ?: a.featureName
            val name = listOfNotNull(town, a.countryName).distinct().joinToString(", ")
            if (name.isEmpty()) continue
            d.insertWithOnConflict("cells", null, ContentValues().apply { put("cell", cell); put("name", name) }, SQLiteDatabase.CONFLICT_REPLACE)
        }
    }

    /** The stars and albums, read fresh (for the backup, which sends them to the PC: Marks.kt). */
    fun marks(context: Context): Pair<Set<String>, List<Album>> {
        val d = db(context.applicationContext)
        return readStars(d) to readAlbums(d)
    }

    fun setStar(context: Context, key: String, on: Boolean) {
        val d = db(context)
        if (on) d.insertWithOnConflict("stars", null, ContentValues().apply { put("item", key); put("at", System.currentTimeMillis()) },
            SQLiteDatabase.CONFLICT_REPLACE)
        else d.delete("stars", "item = ?", arrayOf(key))
        state.value = state.value.copy(stars = readStars(d))
        Backup.start(context)      // the PC gets it with the backup (Marks.kt), when the backup is on
    }

    fun newAlbum(context: Context, name: String): Long {
        val d = db(context)
        val id = d.insert("albums", null, ContentValues().apply { put("name", name.trim()); put("at", System.currentTimeMillis()) })
        state.value = state.value.copy(albums = readAlbums(d))
        return id
    }

    fun renameAlbum(context: Context, id: Long, name: String) {
        val d = db(context)
        d.update("albums", ContentValues().apply { put("name", name.trim()) }, "id = ?", arrayOf(id.toString()))
        state.value = state.value.copy(albums = readAlbums(d))
        Backup.start(context)      // the PC gets it with the backup (Marks.kt), when the backup is on
    }

    fun deleteAlbum(context: Context, id: Long) {
        val d = db(context)
        d.delete("album_items", "album = ?", arrayOf(id.toString()))
        d.delete("albums", "id = ?", arrayOf(id.toString()))
        state.value = state.value.copy(albums = readAlbums(d))
    }

    fun setInAlbum(context: Context, album: Long, keys: Collection<String>, on: Boolean) {
        val d = db(context)
        d.beginTransaction()
        try {
            for (k in keys) {
                if (on) d.insertWithOnConflict("album_items", null, ContentValues().apply {
                    put("album", album); put("item", k); put("at", System.currentTimeMillis())
                }, SQLiteDatabase.CONFLICT_IGNORE)
                else d.delete("album_items", "album = ? AND item = ?", arrayOf(album.toString(), k))
            }
            d.setTransactionSuccessful()
        } finally {
            d.endTransaction()
        }
        state.value = state.value.copy(albums = readAlbums(d))
        Backup.start(context)      // the PC gets it with the backup (Marks.kt), when the backup is on
    }

    /** Exact copies: photos and videos with the same content as an older one (same size first, then the content id). */
    suspend fun doubles(context: Context, photos: List<Photo>): List<Photo> = withContext(Dispatchers.IO) {
        val d = db(context)
        val known = HashMap<String, Pair<Long, String>>()
        d.rawQuery("SELECT item, size, cid FROM content_ids", null).use { c ->
            while (c.moveToNext()) known[c.getString(0)] = c.getLong(1) to c.getString(2)
        }
        val copies = ArrayList<Photo>()
        for (group in photos.groupBy { it.size }.values) {
            if (group.size < 2) continue
            val byCid = HashMap<String, MutableList<Photo>>()
            for (p in group) {
                val cid = known[p.key]?.takeIf { it.first == p.size }?.second ?: try {
                    OpenFile(Media.openOriginal(context, p.uri)).use { ContentId.of(it) }.also { cid ->
                        d.insertWithOnConflict("content_ids", null, ContentValues().apply {
                            put("item", p.key); put("size", p.size); put("cid", cid)
                        }, SQLiteDatabase.CONFLICT_REPLACE)
                    }
                } catch (e: Exception) { continue }
                byCid.getOrPut(cid) { ArrayList() } += p
            }
            for (same in byCid.values) {
                if (same.size < 2) continue
                // Keep the camera's own one, else the oldest; the rest are copies.
                val keep = same.minWith(compareBy<Photo>({ if (it.kind == Kind.CAMERA) 0 else 1 }, { it.taken }))
                copies += same.filter { it !== keep }
            }
        }
        copies.sortedByDescending { it.size }
    }

    /** The phone's storage: (used by photos and videos, total). */
    fun storage(photos: List<Photo>): Pair<Long, Long> =
        photos.sumOf { it.size } to try { StatFs(Environment.getDataDirectory().path).totalBytes } catch (e: Exception) { 0L }
}

/** Small pictures for the grids, from Android's own thumbnail cache. */
object Thumbs {
    private val cache = object : LruCache<String, Bitmap>((Runtime.getRuntime().maxMemory() / 8).toInt()) {
        override fun sizeOf(key: String, value: Bitmap) = value.byteCount
    }
    @OptIn(kotlinx.coroutines.ExperimentalCoroutinesApi::class)
    private val io = Dispatchers.IO.limitedParallelism(4)

    fun cached(key: String, px: Int): Bitmap? = cache.get("$key@$px")

    @Suppress("DEPRECATION")
    suspend fun load(context: Context, p: Photo, px: Int): Bitmap? = withContext(io) {
        cached(p.key, px)?.let { return@withContext it }
        val b = try {
            if (Build.VERSION.SDK_INT >= 29) context.contentResolver.loadThumbnail(p.uri, Size(px, px), null)
            else {
                val id = ContentUris.parseId(p.uri)
                if (p.video) MediaStore.Video.Thumbnails.getThumbnail(context.contentResolver, id, MediaStore.Video.Thumbnails.MINI_KIND, null)
                else MediaStore.Images.Thumbnails.getThumbnail(context.contentResolver, id, MediaStore.Images.Thumbnails.MINI_KIND, null)
            }
        } catch (e: Exception) { null }
        if (b != null) cache.put("${p.key}@$px", b)
        b
    }

    /** The photo at screen size, turned the right way. */
    suspend fun full(context: Context, p: Photo, px: Int): Bitmap? = withContext(Dispatchers.IO) {
        try {
            if (p.video) return@withContext load(context, p, 1024)
            if (Build.VERSION.SDK_INT >= 28) {
                val src = android.graphics.ImageDecoder.createSource(context.contentResolver, p.uri)
                android.graphics.ImageDecoder.decodeBitmap(src) { dec, info, _ ->
                    val w = info.size.width; val h = info.size.height
                    val scale = minOf(1f, px.toFloat() / maxOf(w, h))
                    if (scale < 1f) dec.setTargetSize(maxOf(1, (w * scale).toInt()), maxOf(1, (h * scale).toInt()))
                    dec.allocator = android.graphics.ImageDecoder.ALLOCATOR_SOFTWARE
                }
            } else {
                val o = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
                context.contentResolver.openInputStream(p.uri)?.use { android.graphics.BitmapFactory.decodeStream(it, null, o) }
                var sample = 1
                while (maxOf(o.outWidth, o.outHeight) / (sample * 2) >= px) sample *= 2
                context.contentResolver.openInputStream(p.uri)?.use {
                    android.graphics.BitmapFactory.decodeStream(it, null, android.graphics.BitmapFactory.Options().apply { inSampleSize = sample })
                }
            }
        } catch (e: Exception) { null }
    }
}
