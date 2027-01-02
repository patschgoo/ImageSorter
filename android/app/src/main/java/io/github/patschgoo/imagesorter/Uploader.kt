package io.github.patschgoo.imagesorter

import java.io.IOException

/**
 * Sends one file to the PC in pieces of 8 MB. The upload's id is the file's content id, so after a
 * dropped connection (or the next day) it goes on where the PC says it stopped.
 */
class Uploader(private val api: Api) {
    companion object {
        const val PIECE = 8 * 1024 * 1024
    }

    private class Changed(message: String) : IOException(message)

    private val buf = ByteArray(PIECE)

    /** Where to go on after a broken connection, once the PC is ready for more (waits up to a minute). */
    private fun resume(id: String, stopped: () -> Boolean): Long {
        var failed: IOException? = null
        for (i in 1..12) {
            if (stopped()) throw InterruptedException("stopped")
            Thread.sleep(if (i == 1) 1000 else 5000)
            try {
                val r = api.partial(id)
                failed = null
                if (!r.optBoolean("busy")) return r.optLong("have", 0)
            } catch (e: Api.HttpError) {
                throw e
            } catch (e: IOException) {
                failed = e
                if (i >= 4) break          // the PC does not answer at all
            }
        }
        throw failed ?: IOException("The PC is still busy with this file")
    }

    /** Returns "saved" or "known" (the PC had it already). onBytes gets how much of the file is on the PC. */
    fun send(file: OpenFile, contentId: String, name: String, mtimeMs: Long, stopped: () -> Boolean = { false },
             onBytes: (Long) -> Unit = {}): String {
        val id = contentId.removePrefix(ContentId.PREFIX)
        val total = file.size
        var have = api.have(id)
        var tries = 0
        var breaks = 0
        while (true) {
            if (stopped()) throw InterruptedException("stopped")
            onBytes(have)
            val len = minOf(PIECE.toLong(), total - have).toInt()
            val n = file.readAt(have, buf, len)
            if (n != len) throw Changed("$name changed while it was sent")
            try {
                val r = api.piece(id, name, have, total, mtimeMs, buf, len)
                when (val status = r.optString("status")) {
                    "partial" -> { have = r.optLong("have", have + len); tries = 0; breaks = 0 }
                    else -> return status
                }
            } catch (e: Api.HttpError) {
                // A 409 without "have" is not about this file (e.g. the library folder is not connected).
                if (e.status != 409 || e.body?.has("have") != true || ++tries > 3) throw e
                have = resume(id, stopped)                    // the PC has a different amount, or the piece is still arriving
            } catch (e: IOException) {
                // The connection broke. The PC may still listen to the old one for half a minute and take nothing new
                // for this file until then: ask it, rather than give up and start over much later.
                if (e is Api.HttpError || ++breaks > 5) throw e
                have = resume(id, stopped)
            }
        }
    }
}
