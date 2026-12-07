package io.github.patschgoo.imagesorter

import java.net.URI

/** Where the PC is and the one-time pairing code, from the QR code in Settings → Phone or typed in. */
data class PairLink(val base: String, val code: String) {
    companion object {
        const val DEFAULT_PORT = 47380
        private val CODE = Regex("^[A-Za-z0-9]{4}-?[A-Za-z0-9]{4}$")

        /** The QR code holds the phone page's address with "#pair=CODE" at the end. */
        fun fromQr(text: String): PairLink? {
            val t = text.trim()
            val hash = t.indexOf("#pair=")
            if (hash < 0) return null
            val base = baseOf(t.substring(0, hash)) ?: return null
            val code = t.substring(hash + 6).trim()
            if (!CODE.matches(code)) return null
            return PairLink(base, normalCode(code))
        }

        /** Typed in: "100.101.102.103:47380" or "my-pc.tail1234.ts.net", and the code under the QR code. */
        fun typed(address: String, code: String): PairLink? {
            val base = baseOf(address) ?: return null
            if (!CODE.matches(code.trim())) return null
            return PairLink(base, normalCode(code.trim()))
        }

        fun normalCode(code: String) = code.replace("-", "").uppercase()

        /** "http://host:port/": the scheme (http unless given), the host, and the port (47380 unless given). */
        fun baseOf(address: String): String? {
            var a = address.trim()
            if (a.isEmpty() || a.any { it.isWhitespace() }) return null
            if (!a.contains("://")) a = "http://$a"
            val u = try { URI(a) } catch (e: Exception) { return null }
            val scheme = u.scheme?.lowercase()
            if (scheme != "http" && scheme != "https") return null
            val host = u.host ?: return null
            val port = if (u.port > 0) u.port else DEFAULT_PORT
            val h = if (host.contains(":") && !host.startsWith("[")) "[$host]" else host
            return "$scheme://$h:$port/"
        }
    }
}
