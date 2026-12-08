package io.github.patschgoo.imagesorter

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class UpdatesTest {
    @Test
    fun findsTheApkWithTheVersionInItsName() {
        val assets = listOf("ImageSorter-0.17.0-setup.exe", "ImageSorter-0.17.0-android.apk", "ImageSorter-android.apk")
        assertEquals("ImageSorter-0.17.0-android.apk", Updates.apkName("0.17.0", assets))
    }

    @Test
    fun findsTheApkOfOlderReleases() {
        assertEquals("ImageSorter-android.apk", Updates.apkName("0.16.1", listOf("ImageSorter-0.16.1-setup.exe", "ImageSorter-android.apk")))
    }

    @Test
    fun noApkNoUpdate() {
        assertNull(Updates.apkName("0.17.0", listOf("ImageSorter-0.17.0-setup.exe", "ImageSorter-0.16.0-android.apk")))
    }

    @Test
    fun urlsTryTheVersionedNameFirst() {
        assertEquals(listOf(
            "https://github.com/patschgoo/ImageSorter/releases/download/v0.17.0/ImageSorter-0.17.0-android.apk",
            "https://github.com/patschgoo/ImageSorter/releases/download/v0.17.0/ImageSorter-android.apk"),
            Updates.apkUrls("0.17.0"))
    }
}
