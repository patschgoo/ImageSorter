package io.github.patschgoo.imagesorter

import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.MutableFloatState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.TextUnit

// Labels in small boxes (tabs, buttons, the top switch) with the phone's text size turned up: a word that is too
// wide must not be split in the middle ("Bibliot|hek", "Ab/bre/che/n"). These fit by the real layout of the text
// as it is drawn, so font, size and weight always match what is on screen; nothing is measured separately.

/** Shared by labels that should shrink together, so a row of tabs or buttons keeps one text size. */
@Composable
fun rememberFitGroup(): MutableFloatState = remember { mutableFloatStateOf(1f) }

/**
 * Text that never splits a word: it wraps only between words (up to [maxLines]), shrinks to fit, at most back to the
 * size it has with normal system text, and only then ends in "…" on one line.
 */
@Composable
fun FitText(
    text: String, color: Color, fontSize: TextUnit, modifier: Modifier = Modifier, fontWeight: FontWeight? = null,
    maxLines: Int = 1, group: MutableFloatState? = null,
) {
    val minScale = minOf(0.85f, 1f / LocalDensity.current.fontScale)
    val own = remember(text, fontSize, maxLines) { mutableFloatStateOf(1f) }
    var scale by (group ?: own)
    var ready by remember(text, fontSize, maxLines) { mutableStateOf(false) }
    val last = scale <= minScale
    Text(
        text, color = color, fontSize = fontSize * scale, fontWeight = fontWeight, textAlign = TextAlign.Center,
        lineHeight = fontSize * scale * 1.15f,
        maxLines = if (last) 1 else maxLines, softWrap = maxLines > 1 && !last,
        overflow = if (last) TextOverflow.Ellipsis else TextOverflow.Clip,
        modifier = modifier.drawWithContent { if (ready) drawContent() },   // no flash of the too-big first try
        onTextLayout = { r ->
            val split = (0 until r.lineCount - 1).any { i ->
                val e = r.getLineEnd(i)
                e in 1 until text.length && !text[e - 1].isWhitespace() && !text[e].isWhitespace() && text[e - 1] != '-'
            }
            if ((r.didOverflowWidth || r.didOverflowHeight || split) && !last) scale = maxOf(minScale, scale * 0.9f)
            else ready = true
        },
    )
}

/** The full name when it fits on one line (“Dieses Handy”), else the short one (“Handy”), fitted like [FitText]. */
@Composable
fun FullOrShort(full: String, short: String, color: Color, fontSize: TextUnit, fontWeight: FontWeight? = null) {
    var useShort by remember(full, short, fontSize) { mutableStateOf(false) }
    if (useShort) FitText(short, color, fontSize, fontWeight = fontWeight)
    else Text(full, color = color, fontSize = fontSize, fontWeight = fontWeight, maxLines = 1, softWrap = false,
        onTextLayout = { r -> if (r.didOverflowWidth) useShort = true })
}
