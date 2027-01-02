package io.github.patschgoo.imagesorter

import android.content.Context
import android.content.Intent
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri

/** Tailscale on this phone, and the network it is on. */
object Net {
    const val TAILSCALE = "com.tailscale.ipn"

    fun tailscaleInstalled(context: Context): Boolean = try {
        context.packageManager.getPackageInfo(TAILSCALE, 0); true
    } catch (e: Exception) { false }

    private fun caps(context: Context): NetworkCapabilities? {
        val cm = context.getSystemService(ConnectivityManager::class.java) ?: return null
        return cm.getNetworkCapabilities(cm.activeNetwork)
    }

    /** A VPN is on: with Tailscale installed, that is Tailscale. */
    fun vpnOn(context: Context): Boolean = caps(context)?.hasTransport(NetworkCapabilities.TRANSPORT_VPN) == true

    fun unmetered(context: Context): Boolean =
        caps(context)?.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED) == true

    /** On any network at all (GitHub may still not answer). */
    fun online(context: Context): Boolean = caps(context) != null

    fun charging(context: Context): Boolean =
        context.getSystemService(android.os.BatteryManager::class.java)?.isCharging == true

    fun openTailscale(context: Context) {
        val launch = context.packageManager.getLaunchIntentForPackage(TAILSCALE)
        if (launch != null) context.startActivity(launch) else installTailscale(context)
    }

    fun installTailscale(context: Context) {
        val market = Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=$TAILSCALE")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        try { context.startActivity(market) } catch (e: Exception) { open(context, "https://tailscale.com/download/android") }
    }

    fun open(context: Context, url: String) {
        try { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) } catch (e: Exception) { }
    }
}
