package io.github.patschgoo.imagesorter

import androidx.compose.foundation.layout.PaddingValues
import android.Manifest
import android.os.Build
import android.text.format.DateUtils
import android.text.format.Formatter
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.res.vectorResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.work.WorkInfo
import androidx.work.WorkManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext

/** The Backup screen: what is being sent now, and what to send when. */
@Composable
fun BackupScreen(onClose: () -> Unit, onUnpair: () -> Unit) {
    val ctx = LocalContext.current
    val store = remember { Store(ctx) }
    var tick by remember { mutableIntStateOf(0) }
    DisposableEffect(Unit) { val off = store.onChange { tick++ }; onDispose { off() } }
    BackHandler(onBack = onClose)

    var canRead by remember { mutableStateOf(Media.canRead(ctx)) }
    var phoneFolders by remember { mutableStateOf<List<Media.Folder>>(emptyList()) }
    LaunchedEffect(canRead) { if (canRead) phoneFolders = withContext(Dispatchers.IO) { Media.folders(ctx) } }

    // The PC: does it answer, and may phones upload?
    var pcOk by remember { mutableStateOf<Boolean?>(null) }
    var pcUpload by remember { mutableStateOf(true) }
    var tsOn by remember { mutableStateOf(Net.vpnOn(ctx)) }
    LaunchedEffect(Unit) {
        while (true) {
            tsOn = Net.vpnOn(ctx)
            try {
                val me = withContext(Dispatchers.IO) { store.api()!!.me() }
                // The PC is back: no need to wait for the next try.
                if (pcOk != true && store.lastError == ctx.getString(R.string.err_unreachable)) Backup.now(ctx)
                pcOk = true; pcUpload = me.optBoolean("upload")
                Wake.remember(store, me)
            } catch (e: Exception) {
                pcOk = false
            }
            delay(15_000)
        }
    }

    var turnOn by remember { mutableStateOf(false) }       // asked for the photos to turn the backup on
    fun looked() {
        canRead = Media.canRead(ctx)
        if (canRead && turnOn) { turnOn = false; store.backupOn = true; store.paused = false; Backup.apply(ctx) }
    }
    val ask = rememberPhotoAccess(*(if (Build.VERSION.SDK_INT >= 33) arrayOf(Manifest.permission.POST_NOTIFICATIONS) else emptyArray())) { looked() }
    LifecycleResumeEffect(Unit) { looked(); onPauseOrDispose { } }      // back from Android's settings
    fun askToRead() { turnOn = true; ask() }
    fun change(block: Store.() -> Unit) { store.block(); Backup.apply(ctx) }

    val infos by WorkManager.getInstance(ctx).getWorkInfosForUniqueWorkFlow(Backup.RUN).collectAsState(initial = emptyList())
    val run = infos.firstOrNull { !it.state.isFinished }

    val scroll = rememberScrollState()       // outside of key(): a flipped switch must not jump to the top
    key(tick) {
    Column(Modifier.fillMaxSize().background(C.bg)) {
        Row(Modifier.fillMaxWidth().background(C.bar).padding(horizontal = 4.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onClose) {
                Icon(ImageVector.vectorResource(R.drawable.ic_back), contentDescription = stringResource(R.string.back), tint = C.text)
            }
            Text(stringResource(R.string.backup_title), color = C.strong, fontSize = 19.sp, fontWeight = FontWeight.SemiBold)
        }
        Column(Modifier.fillMaxSize().verticalScroll(scroll).padding(12.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
            StatusCard(store, run, canRead, pcUpload, onAsk = { askToRead() })

            Column {
                SectionTitle(stringResource(R.string.connection))
                Group {
                    InfoRow("Tailscale", stringResource(if (!Net.tailscaleInstalled(ctx)) R.string.ts_missing else if (tsOn) R.string.ts_on else R.string.ts_off),
                        subColor = if (tsOn) C.good else C.warn) {
                        if (!tsOn) OutlinedButton(onClick = { Net.openTailscale(ctx) }) { Text(stringResource(R.string.open), color = C.text) }
                    }
                    Divider()
                    InfoRow(stringResource(R.string.pc), when (pcOk) {
                        null -> stringResource(R.string.pc_checking)
                        true -> if (pcUpload) stringResource(R.string.pc_ok) else stringResource(R.string.err_upload_off)
                        false -> stringResource(R.string.unreachable_short)
                    }, subColor = if (pcOk == true && pcUpload) C.good else if (pcOk == null) C.muted else C.warn)
                }
            }

            Column {
                SectionTitle(stringResource(R.string.what))
                Group {
                    if (!canRead) {
                        InfoRow(stringResource(R.string.need_access), stringResource(R.string.need_access_sub)) {
                            OutlinedButton(onClick = { askToRead() }) { Text(stringResource(R.string.allow), color = C.text) }
                        }
                    } else {
                        val shown = (phoneFolders.map { it.name } + store.folders).distinct()
                        val counts = phoneFolders.associate { it.name to it.count }
                        shown.forEachIndexed { i, name ->
                            if (i > 0) Divider()
                            ToggleRow(folderLabel(name), counts[name]?.let { pluralStringResource(R.plurals.folder_count, it, it) },
                                name in store.folders) { on -> change { folders = if (on) folders + name else folders - name } }
                        }
                        if (Media.onlySome(ctx)) {
                            Divider()
                            InfoRow(stringResource(R.string.only_some), stringResource(R.string.only_some_sub)) {
                                OutlinedButton(onClick = { askToRead() }) { Text(stringResource(R.string.allow), color = C.text) }
                            }
                        }
                    }
                }
            }

            Column {
                SectionTitle(stringResource(R.string.when_title))
                Group {
                    ToggleRow(stringResource(R.string.auto), stringResource(R.string.auto_sub), store.backupOn) { on ->
                        if (on && !Media.canRead(ctx)) askToRead() else change { backupOn = on; if (on) paused = false }
                    }
                    Divider()
                    ToggleRow(stringResource(R.string.wifi_only), stringResource(R.string.wifi_only_sub), store.wifiOnly) { change { wifiOnly = it } }
                    Divider()
                    ToggleRow(stringResource(R.string.charging_only), stringResource(R.string.charging_only_sub), store.chargingOnly) { change { chargingOnly = it } }
                    Divider()
                    ToggleRow(stringResource(R.string.videos), stringResource(R.string.videos_sub), store.videos) { change { videos = it } }
                }
            }

            Column {
                SectionTitle(stringResource(R.string.where))
                Group {
                    InfoRow("Phone uploads\\" + store.name, stringResource(R.string.where_sub))
                    InfoRow(stringResource(R.string.marks_title), stringResource(R.string.marks_sub))
                }
            }

            Text(stringResource(R.string.footnote), color = C.faint, fontSize = 13.sp, modifier = Modifier.padding(horizontal = 4.dp))
            TextButton(onClick = onUnpair) { Text(stringResource(R.string.unpair), color = C.bad) }
            Spacer(Modifier.height(12.dp))
        }
    }
    }
}

@Composable
private fun folderLabel(bucket: String): String = when (bucket) {
    "Camera" -> stringResource(R.string.folder_camera)
    "Screenshots" -> stringResource(R.string.folder_screenshots)
    else -> bucket
}

@Composable
private fun StatusCard(store: Store, run: WorkInfo?, canRead: Boolean, pcUpload: Boolean, onAsk: () -> Unit) {
    val ctx = LocalContext.current
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(C.card).border(1.dp, C.line, RoundedCornerShape(16.dp))
        .padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        val p = run?.progress
        val running = run?.state == WorkInfo.State.RUNNING && (p?.getInt("total", 0) ?: 0) > 0
        val title: String
        var sub: String? = null
        var subColor = C.muted
        when {
            !store.backupOn -> { title = stringResource(R.string.st_off); sub = stringResource(R.string.st_off_sub) }
            store.paused -> { title = stringResource(R.string.st_paused); sub = stringResource(R.string.st_paused_sub) }
            !canRead -> { title = stringResource(R.string.need_access); sub = stringResource(R.string.need_access_sub) }
            running -> {
                title = stringResource(R.string.st_sending, p!!.getInt("done", 0), p.getInt("total", 0))
                sub = stringResource(R.string.st_to_pc)
            }
            run?.state == WorkInfo.State.ENQUEUED || run?.state == WorkInfo.State.BLOCKED -> {
                title = stringResource(when {
                    store.wifiOnly && !Net.unmetered(ctx) -> R.string.st_wait_wifi
                    store.chargingOnly && !Net.charging(ctx) -> R.string.st_wait_charging
                    store.lastError != null -> R.string.st_problem          // waits for its next try
                    else -> R.string.st_starting
                })
                if (title == stringResource(R.string.st_problem)) { sub = store.lastError; subColor = C.warn }
            }
            run?.state == WorkInfo.State.RUNNING -> {
                val waking = p?.getBoolean("waking", false) == true
                title = stringResource(if (waking) R.string.st_waking else R.string.st_looking)
                if (store.lastError != null) { sub = store.lastError; subColor = C.warn }
            }
            store.lastError != null -> { title = stringResource(R.string.st_problem); sub = store.lastError; subColor = C.warn }
            !pcUpload -> { title = stringResource(R.string.st_problem); sub = stringResource(R.string.err_upload_off); subColor = C.warn }
            else -> {
                title = stringResource(R.string.st_done)
                sub = when {
                    store.lastDone <= 0 -> null
                    System.currentTimeMillis() - store.lastDone < DateUtils.MINUTE_IN_MILLIS -> stringResource(R.string.st_last_now)
                    else -> stringResource(R.string.st_last, DateUtils.getRelativeTimeSpanString(store.lastDone,
                        System.currentTimeMillis(), DateUtils.MINUTE_IN_MILLIS).toString())
                }
            }
        }
        Text(title, color = C.strong, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
        if (sub != null) Text(sub, color = subColor, fontSize = 13.sp)
        if (running) {
            val done = p!!.getInt("done", 1); val total = p.getInt("total", 1)
            val size = p.getLong("size", 0); val bytes = p.getLong("bytes", 0)
            val part = if (size > 0) bytes.toFloat() / size else 0f
            LinearProgressIndicator(progress = { ((done - 1 + part) / total).coerceIn(0f, 1f) }, modifier = Modifier.fillMaxWidth().height(8.dp),
                color = C.accent, trackColor = C.line)
            Text((p.getString("name") ?: "") + " · " + Formatter.formatShortFileSize(ctx, size), color = C.muted, fontSize = 13.sp)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            if (store.backupOn) {
                val fit = rememberFitGroup()   // large system text: wrap between words, shrink together, never split a word
                OutlinedButton(onClick = { Backup.pause(ctx, !store.paused) }, modifier = Modifier.weight(1f).heightIn(min = 44.dp),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 8.dp)) {
                    FitText(stringResource(if (store.paused) R.string.resume else R.string.pause), C.text, 14.sp, maxLines = 2, group = fit)
                }
                OutlinedButton(onClick = { Backup.now(ctx) }, enabled = !store.paused && run?.state != WorkInfo.State.RUNNING,
                    modifier = Modifier.weight(1f).heightIn(min = 44.dp), contentPadding = PaddingValues(horizontal = 12.dp, vertical = 8.dp)) {
                    FitText(stringResource(R.string.send_now), C.text, 14.sp, maxLines = 2, group = fit)
                }
            } else {
                OutlinedButton(onClick = { if (canRead) { store.backupOn = true; store.paused = false; Backup.apply(ctx) } else onAsk() },
                    modifier = Modifier.fillMaxWidth().heightIn(min = 44.dp)) { Text(stringResource(R.string.turn_on), color = C.accent) }
            }
        }
        if (store.sentTotal > 0) Text(pluralStringResource(R.plurals.st_total, store.sentTotal, store.sentTotal), color = C.faint, fontSize = 13.sp)
    }
}
