package io.github.patschgoo.imagesorter

import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

/** The phone side of ImageSorter's API on the PC (the phone page's routes, with the phone's key). */
class Api(private val base: String, private val key: String?) {

    class HttpError(val status: Int, message: String, val body: JSONObject?) : IOException(message)

    private fun open(path: String, method: String, timeoutMs: Int): HttpURLConnection {
        val c = URL(base + path).openConnection() as HttpURLConnection
        c.requestMethod = method
        c.connectTimeout = 15_000
        c.readTimeout = timeoutMs
        c.useCaches = false
        c.setRequestProperty("User-Agent", "ImageSorter-Android/" + BuildConfig.VERSION_NAME)
        if (key != null) c.setRequestProperty("X-Token", key)
        return c
    }

    private fun answer(c: HttpURLConnection): JSONObject {
        try {
            val status = c.responseCode
            val stream = if (status < 400) c.inputStream else c.errorStream
            val text = stream?.use { it.readBytes().toString(Charsets.UTF_8) } ?: ""
            val json = try { JSONObject(text) } catch (e: Exception) { null }
            if (status >= 400) throw HttpError(status, json?.optString("error")?.takeIf { it.isNotEmpty() } ?: "HTTP $status", json)
            return json ?: JSONObject()
        } finally {
            c.disconnect()
        }
    }

    fun call(method: String, path: String, body: JSONObject? = null, timeoutMs: Int = 30_000): JSONObject {
        val c = open(path, method, timeoutMs)
        if (body != null) {
            val raw = body.toString().toByteArray(Charsets.UTF_8)
            c.doOutput = true
            c.setRequestProperty("Content-Type", "application/json")
            c.setFixedLengthStreamingMode(raw.size)
            c.outputStream.use { it.write(raw) }
        }
        return answer(c)
    }

    fun me(): JSONObject = call("GET", "api/phone/me", timeoutMs = 15_000)

    /** Which of these content ids the PC has already. */
    fun known(ids: List<String>): Set<String> {
        if (ids.isEmpty()) return emptySet()
        val r = call("POST", "api/phone/known", JSONObject().put("ids", JSONArray(ids)))
        val a = r.optJSONArray("known") ?: return emptySet()
        return (0 until a.length()).map { a.getString(it) }.toSet()
    }

    /** How much of an upload has arrived on the PC. */
    fun have(uploadId: String): Long = partial(uploadId).optLong("have", 0)

    /** The same with "busy": the PC still waits for the rest of a piece (the connection it came on may be gone). */
    fun partial(uploadId: String): JSONObject = call("GET", "api/phone/upload/have?id=$uploadId", timeoutMs = 15_000)

    /** Disconnect: the PC takes this phone off its list. */
    fun leave() { call("POST", "api/phone/leave", JSONObject(), timeoutMs = 15_000) }

    /** One piece of a file; the answer has "status": "partial" (with "have"), "saved" or "known". */
    fun piece(uploadId: String, name: String, offset: Long, total: Long, mtimeMs: Long, data: ByteArray, len: Int): JSONObject {
        val q = "id=$uploadId&offset=$offset&total=$total&mtime=$mtimeMs&name=" + URLEncoder.encode(name, "UTF-8")
        val c = open("api/phone/upload?$q", "POST", 120_000)
        c.doOutput = true
        c.setRequestProperty("Content-Type", "application/octet-stream")
        c.setFixedLengthStreamingMode(len)
        c.outputStream.use { it.write(data, 0, len) }
        return answer(c)
    }

    fun report(on: Boolean, summary: String) {
        call("POST", "api/phone/backup", JSONObject().put("app", "Android " + BuildConfig.VERSION_NAME)
            .put("on", on).put("summary", summary))
    }

    /** Stars and albums set in the app's phone-only mode (Marks.kt); the answer has each album's PC number. */
    fun marks(body: JSONObject): JSONObject = call("POST", "api/phone/marks", body)

    data class Album(val id: Int, val name: String)

    fun albums(): List<Album> {
        val a = call("GET", "api/albums").optJSONArray("albums") ?: return emptyList()
        return (0 until a.length()).map { a.getJSONObject(it) }.map { Album(it.getInt("id"), it.getString("name")) }
    }

    /** Adds photos (content ids) to an album. */
    fun albumAdd(albumId: Int, ids: List<String>) {
        call("POST", "api/albums/$albumId", JSONObject().put("add", JSONArray(ids.map { it.removePrefix(ContentId.PREFIX) })))
    }

    fun albumNew(name: String): Int = call("POST", "api/albums", JSONObject().put("name", name)).getInt("id")

    companion object {
        /** Trades the one-time code for a key of this phone's own. */
        fun pair(link: PairLink, name: String): String =
            Api(link.base, null).call("POST", "api/phone/pair", JSONObject().put("code", link.code).put("name", name))
                .getString("key")
    }
}
