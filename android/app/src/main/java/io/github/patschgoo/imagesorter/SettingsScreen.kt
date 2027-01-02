package io.github.patschgoo.imagesorter

import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.LifecycleResumeEffect
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Settings: the PC this phone is connected to, and app updates. */
@Composable
fun SettingsScreen(paired: Boolean, onClose: () -> Unit, onBackup: () -> Unit, onConnect: () -> Unit, onUnpair: () -> Unit) {
    val ctx = LocalContext.current
    val store = remember { Store(ctx) }
    var tick by remember { mutableIntStateOf(0) }
    DisposableEffect(Unit) { val off = store.onChange { tick++ }; onDispose { off() } }
    var canInstall by remember { mutableStateOf(AppUpdate.canInstall(ctx)) }
    LifecycleResumeEffect(Unit) { canInstall = AppUpdate.canInstall(ctx); onPauseOrDispose { } }
    BackHandler(onBack = onClose)
    val scope = rememberCoroutineScope()
    var wakeNote by remember { mutableStateOf<String?>(null) }
    var howItWorks by remember { mutableStateOf(false) }
    val scroll = rememberScrollState()       // outside of key(): a flipped switch must not jump to the top
    if (howItWorks) { HowItWorksScreen(onClose = { howItWorks = false }); return }

    key(tick) {
        Column(Modifier.fillMaxSize().background(C.bg)) {
            ScreenHeader(stringResource(R.string.settings), onClose)
            Column(Modifier.fillMaxSize().verticalScroll(scroll).padding(12.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
                Column {
                    SectionTitle(stringResource(R.string.pc))
                    Group {
                        if (paired) {
                            InfoRow(stringResource(R.string.set_connected), Uri.parse(store.base ?: "").host ?: "", subColor = C.good)
                            Divider()
                            InfoRow(stringResource(R.string.backup_title), Backup.summary(ctx, store)) {
                                OutlinedButton(onClick = onBackup) { Text(stringResource(R.string.open), color = C.text) }
                            }
                            if (Wake.known(store)) {
                                Divider()
                                InfoRow(stringResource(R.string.wake_pc), wakeNote ?: stringResource(R.string.wake_pc_sub)) {
                                    OutlinedButton(onClick = {
                                        scope.launch {
                                            val ok = withContext(Dispatchers.IO) { Wake.send(ctx, store) }
                                            wakeNote = ctx.getString(if (ok) R.string.wake_sent else R.string.wake_no_wifi)
                                        }
                                    }) { Text(stringResource(R.string.wake_send), color = C.text) }
                                }
                                Divider()
                                ToggleRow(stringResource(R.string.wake_for_backup), stringResource(R.string.wake_for_backup_sub), store.wakeForBackup) {
                                    store.wakeForBackup = it
                                }
                            }
                            Divider()
                            InfoRow(stringResource(R.string.unpair), null) {
                                OutlinedButton(onClick = onUnpair) { Text(stringResource(R.string.set_disconnect), color = C.bad) }
                            }
                        } else {
                            InfoRow(stringResource(R.string.set_not_connected), stringResource(R.string.set_not_connected_sub)) {
                                OutlinedButton(onClick = onConnect) { Text(stringResource(R.string.set_connect), color = C.text) }
                            }
                        }
                    }
                }

                Column {
                    SectionTitle(stringResource(R.string.how_section))
                    Group {
                        InfoRow(stringResource(R.string.how_title), stringResource(R.string.how_row_sub)) {
                            OutlinedButton(onClick = { howItWorks = true }) { Text(stringResource(R.string.open), color = C.text) }
                        }
                    }
                }

                Column {
                    SectionTitle(stringResource(R.string.set_updates))
                    Group {
                        InfoRow(stringResource(R.string.set_version), BuildConfig.VERSION_NAME)
                        Divider()
                        ToggleRow(stringResource(R.string.set_auto_update), stringResource(R.string.set_auto_update_sub), store.autoUpdate) {
                            store.autoUpdate = it; AppUpdate.schedule(ctx)
                        }
                        if (!canInstall) {
                            Divider()
                            InfoRow(stringResource(R.string.set_allow_installs), stringResource(R.string.set_allow_installs_sub), subColor = C.warn) {
                                OutlinedButton(onClick = { AppUpdate.allowInstalls(ctx) }) { Text(stringResource(R.string.allow), color = C.text) }
                            }
                        }
                        Divider()
                        val state = store.updateState
                        val busy = state == AppUpdate.CHECKING || state == AppUpdate.DOWNLOADING || state == AppUpdate.INSTALLING
                        val line = when (state) {
                            AppUpdate.CHECKING -> stringResource(R.string.upd_checking)
                            AppUpdate.DOWNLOADING -> stringResource(R.string.upd_downloading, store.updateVersion ?: "")
                            AppUpdate.INSTALLING -> stringResource(R.string.upd_installing)
                            AppUpdate.LATEST -> stringResource(R.string.upd_latest)
                            AppUpdate.NEEDS_OK -> stringResource(R.string.upd_needs_ok)
                            AppUpdate.NEEDS_PERMISSION -> stringResource(R.string.set_allow_installs_sub)
                            AppUpdate.FAILED -> stringResource(R.string.upd_failed, store.updateError ?: "")
                            else -> null
                        }
                        Column(Modifier.fillMaxWidth().padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                            if (line != null) Text(line, color = if (state == AppUpdate.FAILED) C.bad else C.muted, fontSize = 14.sp)
                            Button(onClick = { AppUpdate.checkNow(ctx) }, enabled = !busy,
                                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp), shape = RoundedCornerShape(12.dp),
                                colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.onAccent)) {
                                if (busy) CircularProgressIndicator(Modifier.padding(end = 10.dp).size(18.dp), color = C.onAccent, strokeWidth = 2.dp)
                                Text(stringResource(R.string.set_check_now), fontWeight = FontWeight.SemiBold)
                            }
                        }
                    }
                    Text(stringResource(R.string.set_updates_note), color = C.faint, fontSize = 13.sp, modifier = Modifier.padding(start = 4.dp, top = 8.dp))
                }
                Text(stringResource(R.string.set_language_note), color = C.faint, fontSize = 13.sp, modifier = Modifier.padding(start = 4.dp))
                Text("Made by patschgo", color = C.credit, fontSize = 13.sp, textAlign = TextAlign.Center,
                    modifier = Modifier.fillMaxWidth().padding(top = 8.dp))
            }
        }
    }
}
