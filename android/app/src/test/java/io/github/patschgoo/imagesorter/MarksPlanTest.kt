package io.github.patschgoo.imagesorter

import io.github.patschgoo.imagesorter.MarksPlan.Mark
import io.github.patschgoo.imagesorter.MarksPlan.PhoneAlbum
import io.github.patschgoo.imagesorter.MarksPlan.SentAlbum
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MarksPlanTest {
    private val cids = mapOf("i:1" to "c1:aa", "i:2" to "c1:bb", "i:3" to "c1:cc")
    private val all = setOf("i:1", "i:2", "i:3", "i:4")

    @Test
    fun sendsNewStarsOnlyForPhotosThePcHas() {
        val p = MarksPlan.plan(cids, all, setOf("i:1", "i:4"), emptyList(), emptyMap(), emptyMap(), emptyMap())
        assertEquals(listOf(Mark("i:1", "c1:aa")), p.star)       // i:4 is not on the PC yet
        assertTrue(p.unstar.isEmpty())
        val again = MarksPlan.plan(cids, all, setOf("i:1"), emptyList(), mapOf("i:1" to "c1:aa"), emptyMap(), emptyMap())
        assertTrue(again.empty)
    }

    @Test
    fun takesAStarAwayOnlyWhileThePhotoIsOnThePhone() {
        val sent = mapOf("i:1" to "c1:aa", "i:2" to "c1:bb")
        val p = MarksPlan.plan(cids, setOf("i:1"), emptySet(), emptyList(), sent, emptyMap(), emptyMap())
        assertEquals(listOf(Mark("i:1", "c1:aa")), p.unstar)
        assertEquals(listOf("i:2"), p.forgetStars)              // deleted to free up space: the PC keeps the star
    }

    @Test
    fun albumsAreMadeWithTheirFirstPhotoAndRenamed() {
        val albums = listOf(PhoneAlbum(7, "Lisbon", listOf("i:1", "i:4")), PhoneAlbum(8, "Empty", emptyList()))
        val first = MarksPlan.plan(cids, all, emptySet(), albums, emptyMap(), emptyMap(), emptyMap())
        assertEquals(listOf(MarksPlan.AlbumChange(7, null, "Lisbon", null, listOf(Mark("i:1", "c1:aa")), emptyList())), first.albums)

        val sentAlbums = mapOf(7L to SentAlbum(42, "Lisbon"))
        val sentItems = mapOf(7L to mapOf("i:1" to "c1:aa"))
        assertTrue(MarksPlan.plan(cids, all, emptySet(), albums, emptyMap(), sentAlbums, sentItems).empty)

        val renamed = listOf(PhoneAlbum(7, "Porto", listOf("i:2")))
        val p = MarksPlan.plan(cids, all, emptySet(), renamed, emptyMap(), sentAlbums, sentItems)
        assertEquals(listOf(MarksPlan.AlbumChange(7, 42, "Porto", "Lisbon", listOf(Mark("i:2", "c1:bb")), listOf(Mark("i:1", "c1:aa")))), p.albums)
    }

    @Test
    fun aDeletedPhoneAlbumIsOnlyForgotten() {
        val p = MarksPlan.plan(cids, all, emptySet(), emptyList(), emptyMap(),
            mapOf(7L to SentAlbum(42, "Lisbon")), mapOf(7L to mapOf("i:1" to "c1:aa")))
        assertTrue(p.albums.isEmpty())
        assertEquals(listOf(7L), p.forgetAlbums)
    }
}
