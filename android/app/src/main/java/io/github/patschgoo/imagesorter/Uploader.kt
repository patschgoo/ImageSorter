package io.github.patschgoo.imagesorter

/**
 * Sends one file to the PC in pieces of 8 MB. The upload's id is the file's content id, so after a
 * dropped connection (or the next day) it goes on where the PC says it stopped.
 */
class Uploader(private val api: Api) {
    companion object {
        const val PIECE = 8 * 1024 * 1024
    }

    private val buf = ByteArray(PIECE)

    /** Returns "saved" or "known" (the PC had it already). onBytes gets how much of the file is on the PC. */
    fun send(file: OpenFile, contentId: String, name: String, mtimeMs: Long, stopped: () -> Boolean = { false },
             onBytes: (Long) -> Unit = {}): String {
        val id = contentId.removePrefix(ContentId.PREFIX)
        val total = file.size
        var have = api.have(id)
        var tries = 0
        while (true) {
            if (stopped()) throw InterruptedException("stopped")
            onBytes(have)
            val len = minOf(PIECE.toLong(), total - have).toInt()
            val n = file.readAt(have, buf, len)
            if (n != len) throw java.io.IOException("$name changed while it was sent")
            try {
                val r = api.piece(id, name, have, total, mtimeMs, buf, len)
                when (val status = r.optString("status")) {
                    "partial" -> have = r.optLong("have", have + len)
                    else -> return status
                }
            } catch (e: Api.HttpError) {
                // A 409 without "have" is not about this file (e.g. the library folder is not connected).
                if (e.status != 409 || e.body?.has("have") != true || ++tries > 3) throw e
                have = e.body?.optLong("have", 0) ?: 0        // the PC has a different amount: go on from there
                Thread.sleep(1000L * tries)                   // the same piece may still be arriving
            }
        }
    }
}
