package io.github.patschgoo.imagesorter

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.Image
import androidx.compose.foundation.border

/** The colours of the phone page (ui/m.css), so the app looks like ImageSorter. */
object C {
    val bg = Color(0xFF0E1013)
    val bar = Color(0xFF121419)
    val card = Color(0xFF15181E)
    val raised = Color(0xFF1C2027)
    val field = Color(0xFF171A20)
    val line = Color(0xFF22262E)
    val edge = Color(0xFF343A46)
    val text = Color(0xFFE7E9EE)
    val strong = Color(0xFFF3F4F7)
    val muted = Color(0xFFA3ABB9)
    val faint = Color(0xFF8C94A3)
    val accent = Color(0xFFF5A524)
    val onAccent = Color(0xFF1A1206)
    val accentBg = Color(0xFF2A2416)
    val good = Color(0xFF7FDCA5)
    val warn = Color(0xFFFFD08A)
    val bad = Color(0xFFFF7A6B)
    val credit = Color(0xFFC4B5FD)    // "Made by patschgo" in Settings
}

@Composable
fun IsTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = C.accent, onPrimary = C.onAccent, background = C.bg, onBackground = C.text,
            surface = C.card, onSurface = C.text, surfaceVariant = C.raised, onSurfaceVariant = C.muted,
            outline = C.edge, error = C.bad,
        ),
        content = content,
    )
}

@Composable
fun AppIcon(size: Int = 64) {
    val shape = RoundedCornerShape((size * 0.22f).dp)
    // The launcher icon's dark tile, with a rim so it stands out on the app's dark background.
    Box(Modifier.size(size.dp).clip(shape).background(Brush.verticalGradient(listOf(Color(0xFF2A2F39), Color(0xFF14171C))))
        .border(1.dp, Color(0xFF59616F), shape), contentAlignment = Alignment.Center) {
        Image(painterResource(R.drawable.ic_launcher_foreground), contentDescription = null, modifier = Modifier.size((size * 1.5f).dp))
    }
}

@Composable
fun SectionTitle(text: String) {
    Text(text.uppercase(), color = C.muted, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.5.sp,
        modifier = Modifier.padding(start = 4.dp, bottom = 8.dp))
}

/** A rounded box of rows, like the lists on the phone page. */
@Composable
fun Group(content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(C.card).border(1.dp, C.line, RoundedCornerShape(12.dp)),
        content = content)
}

@Composable
fun Divider() = HorizontalDivider(color = C.line, thickness = 1.dp)

@Composable
fun ToggleRow(title: String, sub: String?, checked: Boolean, enabled: Boolean = true, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(horizontal = 14.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, color = if (enabled) C.strong else C.faint, fontSize = 15.sp)
            if (sub != null) Text(sub, color = C.muted, fontSize = 13.sp)
        }
        Spacer(Modifier.width(12.dp))
        Switch(checked = checked, onCheckedChange = onChange, enabled = enabled,
            colors = SwitchDefaults.colors(checkedThumbColor = C.onAccent, checkedTrackColor = C.accent,
                uncheckedThumbColor = C.muted, uncheckedTrackColor = C.edge, uncheckedBorderColor = C.edge))
    }
}

@Composable
fun InfoRow(title: String, sub: String?, subColor: Color = C.muted, trailing: @Composable (() -> Unit)? = null) {
    val words: @Composable () -> Unit = {
        Text(title, color = C.strong, fontSize = 15.sp)
        if (sub != null) Text(sub, color = subColor, fontSize = 13.sp)
    }
    // With very large system text the button goes under the words: next to them it would leave too little room.
    if (trailing != null && LocalDensity.current.fontScale > 1.5f) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 10.dp)) {
            words(); Spacer(Modifier.height(8.dp)); trailing()
        }
        return
    }
    Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(horizontal = 14.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) { words() }
        if (trailing != null) { Spacer(Modifier.width(12.dp)); trailing() }
    }
}

/** Asks before this phone is disconnected from the PC. */
@Composable
fun UnpairDialog(onYes: () -> Unit, onNo: () -> Unit) {
    AlertDialog(onDismissRequest = onNo, title = { Text(stringResource(R.string.unpair_ask)) },
        text = { Text(stringResource(R.string.unpair_ask_sub)) },
        confirmButton = { TextButton(onClick = onYes) { Text(stringResource(R.string.set_disconnect), color = C.bad) } },
        dismissButton = { TextButton(onClick = onNo) { Text(stringResource(R.string.cancel)) } })
}
