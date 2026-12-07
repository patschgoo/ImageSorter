package io.github.patschgoo.imagesorter

/**
 * What the backup tells the PC so it gets the stars and albums set in the phone-only mode (Marks.kt sends it).
 *
 * Only for photos the PC has (their content id is known from the backup), and only what changed on the
 * phone since the last time, so stars and albums set on the PC itself stay. A star or album item the phone
 * takes away goes on the PC too, but only while the photo is still on the phone: a photo deleted to free up
 * space keeps its star and albums on the PC. A deleted phone album is not deleted on the PC.
 * Pure Kotlin, so it is tested on the JVM.
 */
object MarksPlan {
    /** An album in the app: its number on the phone, name, and photos (item keys). */
    data class PhoneAlbum(val id: Long, val name: String, val keys: Collection<String>)

    /** An album the PC has heard of: its number on the PC and the name last sent. */
    data class SentAlbum(val pc: Int, val name: String)

    /** (item key, content id) */
    data class Mark(val key: String, val cid: String)

    data class AlbumChange(
        val local: Long, val pc: Int?, val name: String, val was: String?,
        val add: List<Mark>, val remove: List<Mark>,
    )

    data class Plan(
        val star: List<Mark>, val unstar: List<Mark>, val albums: List<AlbumChange>,
        /** Noted as sent, but gone from the phone (and no longer starred / in the album): forget, change nothing. */
        val forgetStars: List<String>, val forgetItems: List<Pair<Long, String>>, val forgetAlbums: List<Long>,
    ) {
        val empty get() = star.isEmpty() && unstar.isEmpty() && albums.isEmpty() &&
            forgetStars.isEmpty() && forgetItems.isEmpty() && forgetAlbums.isEmpty()
    }

    /**
     * @param cids item key → content id, for the photos the PC has
     * @param present item keys of the photos still on the phone
     * @param sentStars item key → content id of each star the PC got from here
     * @param sentItems phone album → (item key → content id) the PC got from here
     */
    fun plan(
        cids: Map<String, String>, present: Set<String>, stars: Set<String>, albums: List<PhoneAlbum>,
        sentStars: Map<String, String>, sentAlbums: Map<Long, SentAlbum>, sentItems: Map<Long, Map<String, String>>,
    ): Plan {
        val star = stars.mapNotNull { k -> cids[k]?.takeIf { sentStars[k] != it }?.let { Mark(k, it) } }.sortedBy { it.key }
        val starred = stars.mapNotNullTo(HashSet()) { cids[it] }
        val unstar = ArrayList<Mark>()
        val forgetStars = ArrayList<String>()
        for ((k, cid) in sentStars.toSortedMap()) {
            if (k in stars) continue
            if (k in present && cid !in starred) unstar += Mark(k, cid) else forgetStars += k
        }

        val changes = ArrayList<AlbumChange>()
        val forgetItems = ArrayList<Pair<Long, String>>()
        for (a in albums) {
            val sent = sentAlbums[a.id]
            val had = sentItems[a.id] ?: emptyMap()
            val keys = a.keys.toHashSet()
            val add = keys.mapNotNull { k -> cids[k]?.takeIf { had[k] != it }?.let { Mark(k, it) } }.sortedBy { it.key }
            val inIt = keys.mapNotNullTo(HashSet()) { cids[it] }
            val remove = ArrayList<Mark>()
            for ((k, cid) in had.toSortedMap()) {
                if (k in keys) continue
                if (k in present && cid !in inIt) remove += Mark(k, cid) else forgetItems += a.id to k
            }
            val renamed = sent != null && sent.name != a.name
            if (sent == null && add.isEmpty()) continue          // nothing of it on the PC yet: no empty album there
            if (add.isEmpty() && remove.isEmpty() && !renamed) continue
            changes += AlbumChange(a.id, sent?.pc, a.name, sent?.name, add, remove)
        }
        val ids = albums.mapTo(HashSet()) { it.id }
        val forgetAlbums = (sentAlbums.keys + sentItems.keys).filter { it !in ids }.distinct().sorted()
        return Plan(star, unstar, changes, forgetStars, forgetItems, forgetAlbums)
    }
}
