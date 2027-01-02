package io.github.patschgoo.imagesorter

/** What is typed in the library's search box, against the words known about a photo (name, folder, place, dates). */
object Search {
    fun terms(query: String): List<String> = query.lowercase().split(' ', ',', '\u00a0').filter { it.isNotEmpty() }

    /** Every typed word must be there, in any order: "June 2026" finds "Sunday, June 14, 2026". */
    fun matches(words: String, terms: List<String>): Boolean = terms.all { it in words }
}
