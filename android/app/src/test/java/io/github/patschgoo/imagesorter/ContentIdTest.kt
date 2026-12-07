package io.github.patschgoo.imagesorter

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ContentIdTest {
    private fun data(n: Int) = ByteArray(n) { i -> (((i.toLong() * 31 + 7) % 251).toInt()).toByte() }

    private class Bytes(val b: ByteArray) : ContentId.Source {
        override val size: Long get() = b.size.toLong()
        override fun readAt(offset: Long, buf: ByteArray): Int {
            val n = minOf(buf.size.toLong(), size - offset).toInt()
            System.arraycopy(b, offset.toInt(), buf, 0, n)
            return n
        }
    }

    /** The same ids content_id.py on the PC gives these files (worked out there). */
    @Test
    fun sameIdsAsThePc() {
        val all = data(20 * 1024 * 1024 + 123)
        val cases = listOf(
            1L to "c1:969bce4ff494a9e3ee02fbb7bbc73439",
            1000L to "c1:a6b8abe17337c00943b626cbf5350c33",
            128L to "c1:8721ce3c7addec206417de956ded117e",
            129L to "c1:f1b1a9bbac02b6cdad94d388860e3dd1",
            8388608L to "c1:d72c14a832d4a7b3c6058c87aa71663a",
            8388609L to "c1:a7666d8cff91e6ff47e2c21d8fe824b5",
            20971643L to "c1:e7a16f0b66668be0f5613c5a09c176ed",
        )
        for ((n, id) in cases) assertEquals("size $n", id, ContentId.of(Bytes(all.copyOf(n.toInt()))))
    }

    @Test
    fun blake2bKnownAnswer() {
        // RFC 7693, appendix A: BLAKE2b-512 of "abc".
        assertEquals(
            "ba80a53f981c4d0d6a2797b69f12f6e94c212f14685ac4b74b12bb6fdbffa2d1" +
                "7d87c5392aab792dc252d5de4533cc9518d38aa8dbf1925ab92386edd4009923",
            ContentId.hex(Blake2b(64).also { it.update("abc".toByteArray()) }.digest()),
        )
    }

    @Test
    fun pairingLinks() {
        assertEquals(PairLink("http://100.64.1.2:47380/", "ABCD2345"), PairLink.fromQr("http://100.64.1.2:47380/#pair=ABCD2345"))
        assertEquals(PairLink("https://pc.tail1234.ts.net:47380/", "ABCD2345"),
            PairLink.fromQr("https://pc.tail1234.ts.net:47380/#pair=abcd-2345"))
        assertNull(PairLink.fromQr("https://example.com/"))
        assertNull(PairLink.fromQr("ftp://x/#pair=ABCD2345"))
        assertEquals(PairLink("http://my-pc.tail1234.ts.net:47380/", "ABCD2345"), PairLink.typed("my-pc.tail1234.ts.net", "abcd-2345"))
        assertEquals(PairLink("http://100.64.1.2:5000/", "ABCD2345"), PairLink.typed(" 100.64.1.2:5000 ", "ABCD2345"))
        assertNull(PairLink.typed("pc", "12"))
    }
}
