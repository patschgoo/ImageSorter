package io.github.patschgoo.imagesorter

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress

/** The "magic packet" that switches a PC on (Wake-on-LAN): six 0xFF bytes, then its MAC address 16 times. */
object WakePacket {
    fun of(mac: String): ByteArray {
        val hex = mac.filter { it.isLetterOrDigit() }
        require(hex.length == 12) { "A MAC address has 6 bytes." }
        val addr = ByteArray(6) { hex.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
        val out = ByteArray(6 + 16 * 6) { 0xFF.toByte() }
        for (i in 0 until 16) addr.copyInto(out, 6 + i * 6)
        return out
    }

    /** Where to send it: the home network's broadcast addresses the PC told, and everyone on this network. */
    fun targets(broadcasts: List<String>): List<String> = (broadcasts.filter { it.isNotBlank() } + "255.255.255.255").distinct()
}

/**
 * Waking the PC from the phone, at home: the PC tells its network cards (MAC and broadcast address)
 * in /api/phone/me; the app sends the magic packet over the Wi-Fi. Away from home this cannot work:
 * a sleeping PC is not on Tailscale.
 */
object Wake {
    /** Note what the PC said about its network cards. */
    fun remember(store: Store, me: JSONObject) {
        val a = me.optJSONArray("wake") ?: return
        if (a.length() == 0) return
        val macs = mutableListOf<String>()
        val broadcasts = mutableListOf<String>()
        for (i in 0 until a.length()) {
            val o = a.optJSONObject(i) ?: continue
            o.optString("mac").takeIf { it.isNotEmpty() }?.let { macs += it }
            o.optString("broadcast").takeIf { it.isNotEmpty() }?.let { broadcasts += it }
        }
        if (macs.isNotEmpty()) {
            store.wakeMacs = macs.joinToString(",")
            store.wakeBroadcasts = broadcasts.joinToString(",")
        }
    }

    fun known(store: Store): Boolean = store.wakeMacs.isNotEmpty()

    @Suppress("DEPRECATION")
    private fun wifi(context: Context): Network? {
        val cm = context.getSystemService(ConnectivityManager::class.java) ?: return null
        return cm.allNetworks.firstOrNull {
            val c = cm.getNetworkCapabilities(it)
            c != null && (c.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || c.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET))
                && !c.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
        }
    }

    fun onWifi(context: Context): Boolean = wifi(context) != null

    /** Sends the magic packet over the Wi-Fi (not through Tailscale). Call off the main thread. */
    fun send(context: Context, store: Store): Boolean {
        val net = wifi(context) ?: return false
        val macs = store.wakeMacs.split(",").filter { it.isNotBlank() }
        if (macs.isEmpty()) return false
        val targets = WakePacket.targets(store.wakeBroadcasts.split(","))
        var sent = false
        DatagramSocket().use { s ->
            try { net.bindSocket(s) } catch (e: Exception) { }
            s.broadcast = true
            for (mac in macs) {
                val p = try { WakePacket.of(mac) } catch (e: IllegalArgumentException) { continue }
                for (addr in targets) for (port in listOf(9, 7)) {
                    try {
                        s.send(DatagramPacket(p, p.size, InetAddress.getByName(addr), port))
                        sent = true
                    } catch (e: Exception) { }
                }
            }
        }
        return sent
    }

    /** For the backup: wake the PC and wait until it answers (up to 2 minutes). Tried at most once an hour. */
    fun andWait(context: Context, store: Store, api: Api, stopped: () -> Boolean = { false }): Boolean {
        val now = System.currentTimeMillis()
        if (now - store.wakeTried < 60 * 60 * 1000L) return false
        store.wakeTried = now
        if (!send(context, store)) return false
        repeat(12) {
            Thread.sleep(10_000)
            if (stopped()) return false
            try { api.me(); return true } catch (e: Exception) { }
        }
        return false
    }
}
