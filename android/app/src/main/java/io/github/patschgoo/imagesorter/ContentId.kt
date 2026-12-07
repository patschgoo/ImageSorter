package io.github.patschgoo.imagesorter

/**
 * The content id ImageSorter gives a file (content_id.py on the PC): BLAKE2b with a 16-byte digest over
 * the size (8 bytes, little-endian) and the whole file up to 8 MB, or, for larger files, the first and
 * last 256 KB and six 64 KB blocks in between. The phone works it out the same way, so it can ask the PC
 * which photos it has already, before sending anything.
 */
object ContentId {
    const val PREFIX = "c1:"
    private const val WHOLE_FILE_LIMIT = 8L * 1024 * 1024
    private const val EDGE = 256 * 1024
    private const val BLOCK = 64 * 1024
    private const val INNER_BLOCKS = 6

    /** Something that can be read at any position: a file on the phone. */
    interface Source {
        val size: Long
        /** Reads exactly buf.size bytes at offset, or fewer only at the end. Returns how many were read. */
        fun readAt(offset: Long, buf: ByteArray): Int
    }

    fun spans(size: Long): List<Pair<Long, Int>> {
        val out = mutableListOf(0L to EDGE)
        for (i in 1..INNER_BLOCKS) {
            val off = (size * i / (INNER_BLOCKS + 1)) / 4096 * 4096
            out += off to BLOCK
        }
        out += (size - EDGE) to EDGE
        return out
    }

    fun of(src: Source): String {
        val h = Blake2b(16)
        val size = src.size
        val le = ByteArray(8) { i -> (size ushr (8 * i)).toByte() }
        h.update(le, 0, 8)
        if (size <= WHOLE_FILE_LIMIT) return wholeFile(src, h)
        for ((off, len) in spans(size)) {
            val data = ByteArray(len)
            if (src.readAt(off, data) != len) throw java.io.IOException("The file changed while it was read")
            h.update(data, 0, len)
        }
        return PREFIX + hex(h.digest())
    }

    /** Small files are hashed whole (after the size, which `of` has hashed already). */
    private fun wholeFile(src: Source, h: Blake2b): String {
        val size = src.size
        val buf = ByteArray(1024 * 1024)
        var off = 0L
        while (off < size) {
            val want = minOf(buf.size.toLong(), size - off).toInt()
            val chunk = if (want == buf.size) buf else ByteArray(want)
            val n = src.readAt(off, chunk)
            if (n != want) throw java.io.IOException("The file changed while it was read")
            h.update(chunk, 0, n)
            off += n
        }
        return PREFIX + hex(h.digest())
    }

    fun hex(b: ByteArray): String = b.joinToString("") { "%02x".format(it.toInt() and 0xff) }
}

/** BLAKE2b (RFC 7693), unkeyed, with a digest of 1 to 64 bytes. */
class Blake2b(private val outLen: Int = 64) {
    private val h = LongArray(8)
    private val buf = ByteArray(128)
    private var bufLen = 0
    private var t0 = 0L
    private var t1 = 0L

    init {
        require(outLen in 1..64)
        for (i in 0 until 8) h[i] = IV[i]
        h[0] = h[0] xor (0x01010000L or outLen.toLong())
    }

    fun update(data: ByteArray, off: Int = 0, len: Int = data.size) {
        var i = off
        val end = off + len
        while (i < end) {
            if (bufLen == 128) {
                addCount(128)
                compress(buf, false)
                bufLen = 0
            }
            val n = minOf(128 - bufLen, end - i)
            System.arraycopy(data, i, buf, bufLen, n)
            bufLen += n
            i += n
        }
    }

    fun digest(): ByteArray {
        addCount(bufLen.toLong())
        for (i in bufLen until 128) buf[i] = 0
        compress(buf, true)
        val out = ByteArray(outLen)
        for (i in 0 until outLen) out[i] = (h[i / 8] ushr (8 * (i % 8))).toByte()
        return out
    }

    private fun addCount(n: Long) {
        val before = t0
        t0 += n
        if (java.lang.Long.compareUnsigned(t0, before) < 0) t1++
    }

    private fun compress(block: ByteArray, last: Boolean) {
        val m = LongArray(16)
        for (i in 0 until 16) {
            var w = 0L
            for (j in 7 downTo 0) w = (w shl 8) or (block[i * 8 + j].toLong() and 0xff)
            m[i] = w
        }
        val v = LongArray(16)
        for (i in 0 until 8) { v[i] = h[i]; v[i + 8] = IV[i] }
        v[12] = v[12] xor t0
        v[13] = v[13] xor t1
        if (last) v[14] = v[14].inv()
        for (r in 0 until 12) {
            val s = SIGMA[r % 10]
            g(v, 0, 4, 8, 12, m[s[0]], m[s[1]])
            g(v, 1, 5, 9, 13, m[s[2]], m[s[3]])
            g(v, 2, 6, 10, 14, m[s[4]], m[s[5]])
            g(v, 3, 7, 11, 15, m[s[6]], m[s[7]])
            g(v, 0, 5, 10, 15, m[s[8]], m[s[9]])
            g(v, 1, 6, 11, 12, m[s[10]], m[s[11]])
            g(v, 2, 7, 8, 13, m[s[12]], m[s[13]])
            g(v, 3, 4, 9, 14, m[s[14]], m[s[15]])
        }
        for (i in 0 until 8) h[i] = h[i] xor v[i] xor v[i + 8]
    }

    private fun g(v: LongArray, a: Int, b: Int, c: Int, d: Int, x: Long, y: Long) {
        v[a] = v[a] + v[b] + x; v[d] = java.lang.Long.rotateRight(v[d] xor v[a], 32)
        v[c] = v[c] + v[d]; v[b] = java.lang.Long.rotateRight(v[b] xor v[c], 24)
        v[a] = v[a] + v[b] + y; v[d] = java.lang.Long.rotateRight(v[d] xor v[a], 16)
        v[c] = v[c] + v[d]; v[b] = java.lang.Long.rotateRight(v[b] xor v[c], 63)
    }

    companion object {
        private val IV = longArrayOf(
            0x6a09e667f3bcc908L, -0x4498517a7b3558c5L, 0x3c6ef372fe94f82bL, -0x5ab00ac5a0e2c90fL,
            0x510e527fade682d1L, -0x64fa9773d4c193e1L, 0x1f83d9abfb41bd6bL, 0x5be0cd19137e2179L,
        )
        private val SIGMA = arrayOf(
            intArrayOf(0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15),
            intArrayOf(14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3),
            intArrayOf(11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4),
            intArrayOf(7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8),
            intArrayOf(9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13),
            intArrayOf(2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9),
            intArrayOf(12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11),
            intArrayOf(13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10),
            intArrayOf(6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5),
            intArrayOf(10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0),
        )
    }
}
