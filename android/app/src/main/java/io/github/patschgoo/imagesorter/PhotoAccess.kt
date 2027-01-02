package io.github.patschgoo.imagesorter

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.SystemClock
import android.provider.Settings
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext

/**
 * Asks for the phone's photos. After two refusals Android no longer shows its question and says no right away;
 * then the app's page in Android's settings opens instead, the only place where it can still be allowed.
 */
@Composable
fun rememberPhotoAccess(vararg more: String, settings: Boolean = true, done: () -> Unit): () -> Unit {
    val ctx = LocalContext.current
    val before = remember { longArrayOf(0, 0) }        // when it was asked; 1: Android still had a question to show
    fun canAsk() = (ctx as? Activity)?.shouldShowRequestPermissionRationale(Media.permissions()[0]) == true
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        val quick = SystemClock.elapsedRealtime() - before[0] < 1500
        if (settings && quick && before[1] == 0L && !canAsk() && !Media.canRead(ctx)) openAppSettings(ctx)
        done()
    }
    return {
        before[0] = SystemClock.elapsedRealtime(); before[1] = if (canAsk()) 1 else 0
        launcher.launch(Media.permissions() + more)
    }
}

fun openAppSettings(context: Context) {
    Toast.makeText(context, R.string.allow_in_settings, Toast.LENGTH_LONG).show()
    try {
        context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", context.packageName, null))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    } catch (e: Exception) { }
}
