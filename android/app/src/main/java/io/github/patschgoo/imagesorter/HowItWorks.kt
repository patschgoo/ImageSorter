package io.github.patschgoo.imagesorter

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Settings → How it works: the app in six parts, two sentences each. */
@Composable
fun HowItWorksScreen(onClose: () -> Unit) {
    BackHandler(onBack = onClose)
    val parts = listOf(
        R.string.how_backup to R.string.how_backup_sub,
        R.string.how_share to R.string.how_share_sub,
        R.string.how_phone to R.string.how_phone_sub,
        R.string.how_free to R.string.how_free_sub,
        R.string.how_wake to R.string.how_wake_sub,
        R.string.how_updates to R.string.how_updates_sub,
    )
    Column(Modifier.fillMaxSize().background(C.bg)) {
        ScreenHeader(stringResource(R.string.how_title), onClose)
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(stringResource(R.string.how_lead), color = C.muted, fontSize = 15.sp, modifier = Modifier.padding(start = 4.dp, bottom = 4.dp))
            parts.forEachIndexed { i, (title, sub) ->
                Row(Modifier.fillMaxWidth().background(C.raised, RoundedCornerShape(12.dp)).padding(12.dp),
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Box(Modifier.size(36.dp).background(C.accentBg, CircleShape), contentAlignment = Alignment.Center) {
                        Text("${i + 1}", color = C.accent, fontWeight = FontWeight.Bold)
                    }
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(stringResource(title), color = C.strong, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                        Text(stringResource(sub), color = C.text, fontSize = 14.sp, lineHeight = 20.sp)
                    }
                }
            }
            Text(stringResource(R.string.how_more), color = C.faint, fontSize = 13.sp, modifier = Modifier.padding(start = 4.dp, top = 4.dp))
        }
    }
}
