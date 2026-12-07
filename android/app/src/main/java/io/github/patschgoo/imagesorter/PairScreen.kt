package io.github.patschgoo.imagesorter

import android.os.Build
import android.provider.Settings
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

fun deviceName(context: android.content.Context): String =
    Settings.Global.getString(context.contentResolver, "device_name")?.takeIf { it.isNotBlank() }
        ?: (Build.MANUFACTURER.replaceFirstChar { it.uppercase() } + " " + Build.MODEL).trim()

/** First start: pair with the PC by its QR code (Settings → Phone there), or by typing its address and code. */
@Composable
fun PairScreen(onPaired: () -> Unit, onBack: (() -> Unit)? = null) {
    androidx.activity.compose.BackHandler(enabled = onBack != null) { onBack?.invoke() }
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var address by remember { mutableStateOf("") }
    var code by remember { mutableStateOf("") }
    var tsInstalled by remember { mutableStateOf(Net.tailscaleInstalled(ctx)) }
    var tsOn by remember { mutableStateOf(Net.vpnOn(ctx)) }
    LaunchedEffect(Unit) {
        while (true) { delay(2000); tsInstalled = Net.tailscaleInstalled(ctx); tsOn = Net.vpnOn(ctx) }
    }

    fun pair(link: PairLink?) {
        if (link == null) { error = ctx.getString(R.string.pair_bad_code); return }
        busy = true; error = null
        scope.launch {
            try {
                val name = deviceName(ctx)
                val key = withContext(Dispatchers.IO) { Api.pair(link, name) }
                val store = Store(ctx)
                store.base = link.base; store.key = key; store.name = name
                onPaired()
            } catch (e: Api.HttpError) {
                error = e.message
            } catch (e: Exception) {
                error = ctx.getString(if (Net.vpnOn(ctx)) R.string.unreachable_pc else R.string.unreachable_tailscale)
            } finally {
                busy = false
            }
        }
    }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 24.dp, vertical = 32.dp),
        verticalArrangement = Arrangement.spacedBy(18.dp)) {
        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp)) {
            AppIcon(64)
            Text(stringResource(R.string.pair_title), color = C.strong, fontSize = 24.sp, fontWeight = FontWeight.Bold)
            Text(stringResource(R.string.pair_text), color = C.muted, textAlign = TextAlign.Center)
        }

        Group {
            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                SectionTitle(stringResource(R.string.tailscale))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Tailscale", color = C.strong, fontWeight = FontWeight.SemiBold)
                        Text(stringResource(when {
                            !tsInstalled -> R.string.ts_missing
                            !tsOn -> R.string.ts_off
                            else -> R.string.ts_on
                        }), color = if (tsInstalled && tsOn) C.good else C.warn, fontSize = 13.sp)
                    }
                    if (!tsInstalled) OutlinedButton(onClick = { Net.installTailscale(ctx) }) { Text(stringResource(R.string.install), color = C.text) }
                    else if (!tsOn) OutlinedButton(onClick = { Net.openTailscale(ctx) }) { Text(stringResource(R.string.open), color = C.text) }
                }
                Text(stringResource(R.string.ts_why), color = C.faint, fontSize = 13.sp)
            }
        }

        Button(onClick = {
            val options = GmsBarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build()
            GmsBarcodeScanning.getClient(ctx, options).startScan()
                .addOnSuccessListener { b -> pair(PairLink.fromQr(b.rawValue ?: "")) }
                .addOnFailureListener { e -> error = e.message }
        }, enabled = !busy, modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp), shape = RoundedCornerShape(12.dp),
            colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.onAccent)) {
            Text(stringResource(R.string.scan_qr), fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
        }

        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(stringResource(R.string.pair_typed), color = C.muted, fontSize = 13.sp)
            OutlinedTextField(address, { address = it }, label = { Text(stringResource(R.string.pair_address)) },
                placeholder = { Text("100.101.102.103:47380") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(code, { code = it.take(9) }, label = { Text(stringResource(R.string.pair_code)) },
                    placeholder = { Text("ABCD-EFGH") }, singleLine = true, modifier = Modifier.weight(1f),
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Characters))
                OutlinedButton(onClick = { pair(PairLink.typed(address, code)) }, enabled = !busy,
                    modifier = Modifier.heightIn(min = 52.dp)) { Text(stringResource(R.string.pair), color = C.text) }
            }
        }
        error?.let { Text(it, color = C.bad) }
        Spacer(Modifier.height(8.dp))
    }
}
