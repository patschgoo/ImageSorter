package io.github.patschgoo.imagesorter

import android.annotation.SuppressLint
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.webkit.JavascriptInterface
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity() {
    /** A screen asked for from outside (a notification): "backup" or "settings". */
    private val asked = mutableStateOf<String?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Backup.channel(this)
        AppUpdate.channel(this)
        asked.value = screenOf(intent)
        setContent { IsTheme { AppRoot(asked) } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        screenOf(intent)?.let { asked.value = it }
    }

    private fun screenOf(intent: Intent?): String? = when {
        intent?.getBooleanExtra(EXTRA_BACKUP, false) == true -> "backup"
        intent?.getBooleanExtra(EXTRA_SETTINGS, false) == true -> "settings"
        else -> null
    }

    companion object {
        const val EXTRA_BACKUP = "backup"
        const val EXTRA_SETTINGS = "settings"
    }
}

@Composable
fun AppRoot(asked: MutableState<String?>) {
    val ctx = LocalContext.current
    val store = remember { Store(ctx) }
    var paired by remember { mutableStateOf(store.paired) }
    var mode by remember { mutableStateOf(store.mode) }
    var view by remember { mutableStateOf(store.view) }
    var overlay by rememberSaveable { mutableStateOf<String?>(null) }
    var immersive by remember { mutableStateOf(false) }
    var update by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) {
        AppUpdate.schedule(ctx)
        update = withContext(Dispatchers.IO) { Updates.check(ctx) }
    }
    LaunchedEffect(asked.value) { asked.value?.let { overlay = it; asked.value = null } }

    fun show(v: String) { view = v; store.view = v }
    val unpair = {
        store.forget()
        Sent(ctx).apply { clear(); close() }
        Marks(ctx).apply { clear(); close() }
        Backup.apply(ctx)
        overlay = null
        paired = false
        show("phone")
    }
    Column(Modifier.fillMaxSize().background(C.bg).safeDrawingPadding()) {
        if (!immersive) update?.let { v -> UpdateBanner(v) { AppUpdate.checkNow(ctx); overlay = "settings" } }
        Box(Modifier.weight(1f)) {
            if (mode == null) {
                StartScreen(onPhone = { store.mode = "phone"; mode = "phone"; show("phone") },
                    onPc = { store.mode = "pc"; mode = "pc"; show("pc") })
            } else {
                Column(Modifier.fillMaxSize()) {
                    if (!immersive) TopSwitch(view, onView = { show(it) }, onSettings = { overlay = "settings" })
                    Box(Modifier.weight(1f)) {
                        if (view == "pc") {
                            if (!paired) PairScreen(onPaired = { paired = true; overlay = "backup" }, onBack = { show("phone") })
                            else WebPane(store, onBackup = { overlay = "backup" }, onUnpaired = unpair, active = overlay == null)
                        } else {
                            PhoneApp(paired, active = overlay == null, onImmersive = { immersive = it })
                        }
                    }
                }
            }
            when (overlay) {
                "backup" -> if (paired) BackupScreen(onClose = { overlay = null }, onUnpair = unpair) else LaunchedEffect(Unit) { overlay = null }
                "settings" -> SettingsScreen(paired, onClose = { overlay = null }, onBackup = { overlay = "backup" },
                    onConnect = { overlay = null; show("pc") }, onUnpair = unpair)
            }
        }
    }
}

@Composable
fun UpdateBanner(version: String, onInstall: () -> Unit) {
    Row(Modifier.fillMaxWidth().background(C.accentBg).padding(horizontal = 14.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Text(stringResource(R.string.update_ready, version), color = C.text, fontSize = 14.sp, modifier = Modifier.weight(1f))
        TextButton(onClick = onInstall) { Text(stringResource(R.string.update_install), color = C.accent, fontWeight = FontWeight.SemiBold) }
    }
}

/** The phone page from the PC, signed in with this phone's key. Its upload button opens the Backup screen. */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun WebPane(store: Store, onBackup: () -> Unit, onUnpaired: () -> Unit, active: Boolean) {
    val ctx = LocalContext.current
    var web by remember { mutableStateOf<WebView?>(null) }
    var failed by remember { mutableStateOf<String?>(null) }
    val base = store.base ?: return
    val start = base + "#key=" + store.key

    BackHandler(enabled = active) {
        val w = web
        if (w != null && w.canGoBack()) w.goBack() else (ctx as? android.app.Activity)?.finish()
    }

    Box(Modifier.fillMaxSize()) {
        AndroidView(modifier = Modifier.fillMaxSize(), factory = { c ->
            WebView(c).apply {
                setBackgroundColor(android.graphics.Color.parseColor("#0E1013"))
                settings.javaScriptEnabled = true
                settings.domStorageEnabled = true
                settings.mediaPlaybackRequiresUserGesture = false
                val main = Handler(Looper.getMainLooper())
                addJavascriptInterface(object {
                    @JavascriptInterface fun openBackup() { main.post { onBackup() } }
                    @JavascriptInterface fun unpaired() { main.post { onUnpaired() } }
                    // Download and Share in the photo view: paths on the PC, fetched with this phone's key.
                    @JavascriptInterface fun download(path: String, name: String) {
                        main.post { Saving.download(ctx, base, store.key ?: return@post, path, name) }
                    }
                    @JavascriptInterface fun share(path: String, name: String, mime: String) {
                        main.post {
                            Saving.share(ctx, base, store.key ?: return@post, path, name, mime) { ok ->
                                evaluateJavascript("window.appShared && appShared(${ok})", null)
                            }
                        }
                    }
                }, "ImageSorterApp")
                webViewClient = object : WebViewClient() {
                    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                        val u = request.url
                        if (u.host == Uri.parse(base).host) return false
                        Net.open(ctx, u.toString())          // a link elsewhere (a map, a help page): the browser
                        return true
                    }

                    override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                        if (request.isForMainFrame) failed = error.description?.toString() ?: "?"
                    }

                    override fun onPageFinished(view: WebView, url: String) {
                        if (failed == null) view.visibility = android.view.View.VISIBLE
                    }
                }
                loadUrl(start)
                web = this
            }
        })
        failed?.let { why ->
            Column(Modifier.fillMaxSize().background(C.bg).padding(24.dp), verticalArrangement = Arrangement.spacedBy(14.dp, Alignment.CenterVertically),
                horizontalAlignment = Alignment.CenterHorizontally) {
                AppIcon(56)
                Text(stringResource(R.string.unreachable_title), color = C.strong, fontSize = 20.sp, fontWeight = FontWeight.SemiBold, textAlign = TextAlign.Center)
                Text(stringResource(if (Net.vpnOn(ctx)) R.string.unreachable_pc else R.string.unreachable_tailscale),
                    color = C.muted, textAlign = TextAlign.Center)
                Text(why, color = C.faint, fontSize = 12.sp, textAlign = TextAlign.Center)
                Button(onClick = { failed = null; web?.loadUrl(start) },
                    colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.onAccent)) {
                    Text(stringResource(R.string.try_again))
                }
                if (!Net.vpnOn(ctx)) TextButton(onClick = { Net.openTailscale(ctx) }) { Text(stringResource(R.string.open_tailscale), color = C.accent) }
                TextButton(onClick = onBackup) { Text(stringResource(R.string.backup_title), color = C.accent) }
            }
        }
    }
}

/** Opens the app on its Backup screen (from the notification). */
fun backupIntent(context: android.content.Context) =
    Intent(context, MainActivity::class.java).putExtra(MainActivity.EXTRA_BACKUP, true).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
