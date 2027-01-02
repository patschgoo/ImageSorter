package io.github.patschgoo.imagesorter

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SearchTest {
    private val words = "img_0412.jpg camera lindau sunday, june 14, 2026 june 2026 2026-06-14 camera"
    private fun finds(q: String) = Search.matches(words, Search.terms(q))

    @Test fun aMonthAndYearFindADayInIt() {
        assertTrue(finds("June 2026"))
        assertTrue(finds("june 14"))
        assertTrue(finds("June 14, 2026"))
        assertTrue(finds("2026-06"))
        assertFalse(finds("July 2026"))
        assertFalse(finds("June 2025"))
    }

    @Test fun wordsInAnyOrderAndPartsOfWords() {
        assertTrue(finds("lindau june"))
        assertTrue(finds("  lin "))
        assertTrue(finds("0412"))
        assertTrue(finds(""))
        assertFalse(finds("lindau video"))
    }
}
