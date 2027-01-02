package io.github.patschgoo.imagesorter

import android.app.RecoverableSecurityException
import android.content.Context
import android.content.Intent
import android.content.IntentSender
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import android.text.format.Formatter
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableFloatState
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shadow
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.res.vectorResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.LifecycleResumeEffect
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.util.Locale

// ---------------------------------------------------------------- small parts

@Composable
fun Ico(id: Int, tint: Color = C.text, size: Int = 22, label: String? = null) =
    Icon(ImageVector.vectorResource(id), contentDescription = label, tint = tint, modifier = Modifier.size(size.dp))

@Composable
fun Chip(text: String, on: Boolean, count: String? = null, onClick: () -> Unit) {
    Row(Modifier.heightIn(min = 40.dp).clip(RoundedCornerShape(50)).background(if (on) C.accent else C.raised)
        .border(1.dp, if (on) C.accent else C.edge, RoundedCornerShape(50)).clickable(onClick = onClick).padding(horizontal = 14.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        FitText(text, if (on) C.onAccent else C.text, 14.sp, Modifier.weight(1f, fill = false), FontWeight.SemiBold)
        if (count != null) Text(count, color = if (on) C.onAccent else C.faint, fontSize = 14.sp, maxLines = 1, softWrap = false)
    }
}

@Composable
fun ScreenHeader(title: String, onBack: (() -> Unit)? = null, sub: String? = null, actions: @Composable () -> Unit = {}) {
    Column(Modifier.fillMaxWidth().background(C.bar).padding(start = if (onBack != null) 4.dp else 16.dp, end = 4.dp, top = 8.dp, bottom = 8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (onBack != null) IconButton(onClick = onBack) { Ico(R.drawable.ic_back, label = stringResource(R.string.back)) }
            Text(title, color = C.strong, fontSize = 21.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f),
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            actions()
        }
        if (sub != null) Text(sub, color = C.muted, fontSize = 14.sp,
            modifier = Modifier.padding(start = if (onBack != null) 12.dp else 0.dp, end = 12.dp, top = 2.dp))
    }
}

@Composable
fun Thumb(p: Photo, px: Int, modifier: Modifier = Modifier) {
    val ctx = LocalContext.current
    val bmp by produceState(Thumbs.cached(p.key, px), p.key) { if (value == null) value = Thumbs.load(ctx, p, px) }
    Box(modifier.background(C.raised)) {
        bmp?.let { Image(it.asImageBitmap(), contentDescription = null, modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
    }
}

private val shadow = TextStyle(shadow = Shadow(Color(0xB3000000), Offset(0f, 1f), 3f))

fun duration(ms: Long): String {
    val s = ms / 1000
    return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s / 60 % 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
}

@Composable
fun Tile(p: Photo, star: Boolean, onPc: Boolean, selected: Boolean? = null, onClick: () -> Unit) {
    // For screen readers: "Photo, 14 June 2026", and whether it is chosen.
    val chosen = selected
    val spoken = stringResource(if (p.video) R.string.a_video else R.string.a_photo) + ", " + dayOf(p.taken).format(fullDate)
    Box(Modifier.aspectRatio(1f).clip(RoundedCornerShape(6.dp)).clickable(onClick = onClick)
        .semantics { contentDescription = spoken; if (chosen != null) this.selected = chosen }) {
        Thumb(p, 256, Modifier.fillMaxSize())
        if (p.video) Text("▶ " + duration(p.durationMs), color = Color.White, fontSize = 11.sp, fontWeight = FontWeight.SemiBold, style = shadow,
            modifier = Modifier.align(Alignment.BottomStart).padding(5.dp))
        if (star) Box(Modifier.align(Alignment.TopEnd).padding(4.dp)) { Ico(R.drawable.ic_star, C.accent, 15) }
        if (onPc) Box(Modifier.align(Alignment.BottomEnd).padding(4.dp).size(18.dp).clip(CircleShape).background(Color(0xBF0E1013)),
            contentAlignment = Alignment.Center) { Ico(R.drawable.ic_check, C.good, 12) }
        if (selected != null) {
            if (!selected) Box(Modifier.fillMaxSize().background(Color(0x660E1013)))
            Box(Modifier.align(Alignment.TopStart).padding(5.dp).size(24.dp).clip(CircleShape)
                .background(if (selected) C.accent else Color(0x990E1013)).border(2.dp, if (selected) C.accent else Color.White, CircleShape),
                contentAlignment = Alignment.Center) { if (selected) Ico(R.drawable.ic_check, C.onAccent, 15) }
        }
    }
}

fun kindLabel(ctx: Context, k: Kind): String = ctx.getString(when (k) {
    Kind.CAMERA -> R.string.kind_camera
    Kind.SCREENSHOTS -> R.string.kind_screenshots
    Kind.WHATSAPP -> R.string.kind_whatsapp
    Kind.DOWNLOADS -> R.string.kind_downloads
    Kind.OTHER -> R.string.kind_other
})

fun fmtSize(ctx: Context, bytes: Long): String = Formatter.formatShortFileSize(ctx, bytes)

private fun dayOf(ms: Long): LocalDate = Instant.ofEpochMilli(ms).atZone(ZoneId.systemDefault()).toLocalDate()
private val fullDate: DateTimeFormatter get() = DateTimeFormatter.ofLocalizedDate(FormatStyle.FULL).withLocale(Locale.getDefault())
private val monthYear: DateTimeFormatter get() = DateTimeFormatter.ofPattern("LLLL yyyy", Locale.getDefault())

fun dayLabel(ctx: Context, ms: Long): String {
    val d = dayOf(ms)
    val today = LocalDate.now()
    return when (d) {
        today -> ctx.getString(R.string.today)
        today.minusDays(1) -> ctx.getString(R.string.yesterday)
        else -> d.format(fullDate)
    }
}

// ---------------------------------------------------------------- deleting

/** Deleting goes through Android, which asks first; from Android 11 on, into the phone's trash (30 days). */
object Trash {
    val toTrash: Boolean get() = Build.VERSION.SDK_INT >= 30

    /** Android 10 asks about one photo at a time: the photos still to delete once it said yes. */
    var left: List<Photo> = emptyList()

    /** Android's question to ask, or null when it was done right away. */
    fun request(context: Context, photos: List<Photo>): IntentSender? {
        left = emptyList()
        if (photos.isEmpty()) return null
        if (Build.VERSION.SDK_INT >= 30) return MediaStore.createTrashRequest(context.contentResolver, photos.map { it.uri }, true).intentSender
        for ((i, p) in photos.withIndex()) {
            try {
                context.contentResolver.delete(p.uri, null, null)
            } catch (e: SecurityException) {
                if (Build.VERSION.SDK_INT >= 29 && e is RecoverableSecurityException) {
                    left = photos.drop(i)          // this one again (now allowed) and the rest
                    return e.userAction.actionIntent.intentSender
                }
            }
        }
        return null
    }
}

/** A way to delete from a screen: call it with the photos, [done] runs after Android said yes. */
@Composable
fun rememberDeleter(done: () -> Unit): (List<Photo>) -> Unit {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val again = remember { arrayOf<((IntentSender) -> Unit)?>(null) }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { r ->
        val ok = r.resultCode == android.app.Activity.RESULT_OK
        if (ok && Trash.left.isNotEmpty()) {
            // Android 10: the OK was for one photo; delete it now and go on with the rest.
            val next = try { Trash.request(ctx, Trash.left) } catch (e: Exception) { null }
            if (next != null) { again[0]?.invoke(next); return@rememberLauncherForActivityResult }
        }
        Trash.left = emptyList()
        scope.launch { Library.refresh(ctx) }
        if (ok) done()
    }
    again[0] = { sender -> launcher.launch(IntentSenderRequest.Builder(sender).build()) }
    return { photos ->
        val ask = try { Trash.request(ctx, photos) } catch (e: Exception) { null }
        if (ask != null) launcher.launch(IntentSenderRequest.Builder(ask).build())
        else { scope.launch { Library.refresh(ctx) }; done() }
    }
}

/** The photos the PC confirms it has right now (by content id); null when the PC cannot be asked. */
fun confirmedOnPc(context: Context, photos: List<Photo>): List<Photo>? {
    val api = Store(context).api() ?: return null
    val sent = Sent(context)
    val ids = try { sent.contentIds() } finally { sent.close() }
    val wanted = photos.mapNotNull { p -> ids[p.key]?.let { p to it } }
    return try {
        val known = HashSet<String>()
        for (chunk in wanted.map { it.second }.distinct().chunked(500)) known += api.known(chunk)
        wanted.filter { it.second in known }.map { it.first }
    } catch (e: Exception) {
        null
    }
}

// ---------------------------------------------------------------- first start

@Composable
fun StartScreen(onPhone: () -> Unit, onPc: () -> Unit) {
    val ctx = LocalContext.current
    val ask = rememberPhotoAccess(settings = false) { onPhone() }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 18.dp, vertical = 40.dp),
        verticalArrangement = Arrangement.spacedBy(18.dp)) {
        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
            AppIcon(72)
            Text("ImageSorter", color = C.muted, fontWeight = FontWeight.SemiBold)
            Text(stringResource(R.string.start_title), color = C.strong, fontSize = 23.sp, fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
        }
        StartCard(R.drawable.ic_phone, stringResource(R.string.start_phone), stringResource(R.string.start_phone_sub),
            stringResource(R.string.start_phone_badge), true) {
            if (Media.canRead(ctx)) onPhone() else ask()
        }
        StartCard(R.drawable.ic_pc, stringResource(R.string.start_pc), stringResource(R.string.start_pc_sub),
            stringResource(R.string.start_pc_badge), false, onPc)
        Text(stringResource(R.string.start_later), color = C.muted, fontSize = 14.sp, modifier = Modifier.padding(horizontal = 4.dp))
        Text(stringResource(R.string.start_permission), color = C.faint, fontSize = 13.sp, modifier = Modifier.padding(horizontal = 4.dp))
    }
}

@Composable
private fun StartCard(icon: Int, title: String, sub: String, badge: String, primary: Boolean, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).background(C.card)
        .border(2.dp, if (primary) C.accent else C.edge, RoundedCornerShape(18.dp)).clickable(onClick = onClick).padding(18.dp),
        horizontalArrangement = Arrangement.spacedBy(14.dp)) {
        Box(Modifier.size(52.dp).clip(RoundedCornerShape(14.dp)).background(if (primary) C.accentBg else C.raised), contentAlignment = Alignment.Center) {
            Ico(icon, if (primary) C.accent else C.muted, 28)
        }
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(title, color = C.strong, fontSize = 18.sp, fontWeight = FontWeight.Bold)
            Text(sub, color = C.muted, fontSize = 14.5.sp)
            Text(badge, color = if (primary) C.good else C.muted, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold,
                modifier = Modifier.clip(RoundedCornerShape(50)).background(if (primary) Color(0xFF1E2B22) else C.line).padding(horizontal = 10.dp, vertical = 3.dp))
        }
    }
}

/** The switch at the top: this phone's photos, or the PC's library. */
@Composable
fun TopSwitch(view: String, onView: (String) -> Unit, onSettings: () -> Unit) {
    Row(Modifier.fillMaxWidth().background(C.bar).padding(start = 10.dp, end = 2.dp, top = 6.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Row(Modifier.weight(1f).clip(RoundedCornerShape(12.dp)).background(C.field).border(1.dp, C.line, RoundedCornerShape(12.dp)).padding(3.dp)) {
            for ((id, labels, icon) in listOf(Triple("phone", R.string.this_phone to R.string.phone_short, R.drawable.ic_phone),
                    Triple("pc", R.string.pc_short to R.string.pc_name, R.drawable.ic_pc))) {
                val on = view == id
                Row(Modifier.weight(1f).heightIn(min = 40.dp).clip(RoundedCornerShape(9.dp)).background(if (on) C.accentBg else Color.Transparent)
                    .clickable { onView(id) }.padding(horizontal = 6.dp), horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically) {
                    Ico(icon, if (on) Color(0xFFF7E2BB) else C.muted, 17)
                    Spacer(Modifier.width(6.dp))
                    // "Dieses Handy" / "Am PC" when they fit on one line; with large system text or on narrow phones "Handy" / "PC".
                    FullOrShort(stringResource(labels.first), stringResource(labels.second), if (on) Color(0xFFF7E2BB) else C.muted, 14.sp, FontWeight.SemiBold)
                }
            }
        }
        IconButton(onClick = onSettings) { Ico(R.drawable.ic_settings, C.muted, label = stringResource(R.string.settings)) }
    }
}

// ---------------------------------------------------------------- the phone-only app

private sealed interface Route
private data class GridRoute(val title: String, val keys: List<String>, val albumId: Long? = null) : Route
private data class ViewerRoute(val keys: List<String>, val index: Int) : Route
private class ReviewRoute(val title: String, val keys: List<String>, val freeUp: Boolean) : Route {
    /** The chosen photos, kept here while one of them is looked at. Everything for "free up space" (it is all on the PC). */
    val picked = mutableStateMapOf<String, Unit>().apply { if (freeUp) keys.forEach { put(it, Unit) } }
}

@Composable
fun PhoneApp(paired: Boolean, active: Boolean, onImmersive: (Boolean) -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val snap by Library.snapshot.collectAsState()
    LifecycleResumeEffect(Unit) {
        scope.launch { Library.refresh(ctx) }
        onPauseOrDispose { }
    }
    var tab by rememberSaveable { mutableIntStateOf(0) }
    val stack = remember { mutableStateListOf<Route>() }
    val top = stack.lastOrNull()
    LaunchedEffect(top) { onImmersive(top is ViewerRoute) }
    val pop: () -> Unit = { if (stack.isNotEmpty()) stack.removeAt(stack.lastIndex) }
    BackHandler(enabled = active && (stack.isNotEmpty() || tab != 0)) { if (stack.isNotEmpty()) pop() else tab = 0 }
    val open: (List<String>, Int) -> Unit = { keys, i -> stack.add(ViewerRoute(keys, i)) }

    // Each screen keeps its place in the list, filters and search while another one is on top of it.
    val places = rememberSaveableStateHolder()
    LaunchedEffect(stack.size) { for (depth in stack.size + 1..4) places.removeState("screen $depth") }
    places.SaveableStateProvider(if (stack.isEmpty()) "tab $tab" else "screen ${stack.size}") { when (top) {
        is ViewerRoute -> PhotoScreen(snap, top.keys, top.index, paired, onBack = pop)
        is GridRoute -> GridScreen(snap, top.title, top.keys, top.albumId, onBack = pop, open = open)
        is ReviewRoute -> ReviewScreen(snap, top, onBack = pop, open = open)
        null -> Column(Modifier.fillMaxSize()) {
            Box(Modifier.weight(1f)) {
                when (tab) {
                    0 -> LibraryScreen(snap, open)
                    1 -> PlacesScreen(snap) { name, keys -> stack.add(GridRoute(name, keys)) }
                    2 -> AlbumsScreen(snap) { a -> stack.add(GridRoute(a.name, a.keys, a.id)) }
                    else -> CleanUpScreen(snap, paired) { title, keys, freeUp -> stack.add(ReviewRoute(title, keys, freeUp)) }
                }
            }
            BottomNav(tab) { tab = it }
        }
    } }
}

@Composable
private fun BottomNav(tab: Int, onTab: (Int) -> Unit) {
    Row(Modifier.fillMaxWidth().background(C.bar).padding(horizontal = 4.dp, vertical = 2.dp)) {
        val fit = rememberFitGroup()   // the four labels shrink together with large system text, never split mid-word
        val items = listOf(R.string.nav_library to R.drawable.ic_grid, R.string.nav_places to R.drawable.ic_pin,
            R.string.nav_albums to R.drawable.ic_album, R.string.nav_cleanup to R.drawable.ic_broom)
        items.forEachIndexed { i, (label, icon) ->
            val c = if (i == tab) C.accent else C.faint
            Column(Modifier.weight(1f).heightIn(min = 56.dp).clickable { onTab(i) }.padding(horizontal = 2.dp), horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center) {
                Ico(icon, c)
                FitText(stringResource(label), c, 12.sp, group = fit)
            }
        }
    }
}

@Composable
private fun AccessCard() {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val ask = rememberPhotoAccess { scope.launch { Library.refresh(ctx) } }
    Column(Modifier.fillMaxWidth().padding(16.dp).clip(RoundedCornerShape(16.dp)).background(C.card).border(1.dp, C.line, RoundedCornerShape(16.dp))
        .padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(stringResource(R.string.lib_access), color = C.strong, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
        Text(stringResource(R.string.lib_access_sub), color = C.muted)
        Button(onClick = { ask() }, colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.onAccent)) {
            Text(stringResource(R.string.allow))
        }
    }
}

private sealed interface Cell
private data class Head(val title: String, val count: Int) : Cell
private data class Pic(val p: Photo, val index: Int) : Cell

/** Day headers for the last 30 days, month headers before that. */
private fun cells(ctx: Context, photos: List<Photo>): List<Cell> {
    val out = ArrayList<Cell>(photos.size + 64)
    val recent = LocalDate.now().minusDays(30)
    var group = ""
    var head: Int = -1
    photos.forEachIndexed { i, p ->
        val d = dayOf(p.taken)
        val g = if (d.isAfter(recent)) "d$d" else "m${d.year}-${d.monthValue}"
        if (g != group) {
            group = g
            val title = if (g.startsWith("d")) dayLabel(ctx, p.taken) else d.format(monthYear).replaceFirstChar { it.titlecase(Locale.getDefault()) }
            out += Head(title, 0); head = out.lastIndex
        }
        out += Pic(p, i)
        out[head] = (out[head] as Head).let { it.copy(count = it.count + 1) }
    }
    return out
}

/** Search text for each photo: name, folder, place, date, kind. Kept, so coming back to a search finds the same list at once. */
private object SearchWords {
    private var photos: List<Photo>? = null
    private var places: Map<String, String>? = null
    private var words: Map<String, String>? = null

    @Synchronized fun of(snap: Snapshot): Map<String, String>? = words.takeIf { photos === snap.photos && places === snap.places }

    fun make(ctx: Context, snap: Snapshot): Map<String, String> {
        val full = fullDate
        val month = monthYear          // the month as the headers write it
        val made = snap.photos.associate { p ->
            val d = dayOf(p.taken)
            p.key to listOf(p.name, p.bucket, snap.places[p.key] ?: "", d.format(full), d.format(month), d.toString(), kindLabel(ctx, p.kind))
                .joinToString(" ").lowercase()
        }
        synchronized(this) { photos = snap.photos; places = snap.places; words = made }
        return made
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun LibraryScreen(snap: Snapshot, open: (List<String>, Int) -> Unit) {
    val ctx = LocalContext.current
    var query by rememberSaveable { mutableStateOf("") }
    var type by rememberSaveable { mutableIntStateOf(0) }
    var kind by rememberSaveable { mutableStateOf<Kind?>(null) }
    // Search text for each photo: name, folder, place, date.
    val words by produceState(SearchWords.of(snap), snap.photos, snap.places, query.isNotBlank()) {
        if (query.isNotBlank() && value == null) value = withContext(Dispatchers.Default) { SearchWords.make(ctx, snap) }
    }
    val shown = remember(snap, type, kind, query, words) {
        val q = Search.terms(query)
        snap.photos.filter { p ->
            (type == 0 || (type == 1 && !p.video) || (type == 2 && p.video) || (type == 3 && p.key in snap.stars)) &&
                (kind == null || p.kind == kind) &&
                (q.isEmpty() || words?.get(p.key)?.let { Search.matches(it, q) } ?: true)
        }
    }
    val grid = remember(shown) { cells(ctx, shown) }
    val keys = remember(shown) { shown.map { it.key } }
    val kinds = remember(snap.photos) { snap.photos.groupingBy { it.kind }.eachCount() }

    Column(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxWidth().background(C.bar).padding(start = 14.dp, end = 14.dp, top = 10.dp, bottom = 12.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(stringResource(R.string.nav_library), color = C.strong, fontSize = 21.sp, fontWeight = FontWeight.Bold)
            Row(Modifier.fillMaxWidth().heightIn(min = 44.dp).clip(RoundedCornerShape(12.dp)).background(C.raised)
                .border(1.dp, Color(0xFF2A2F38), RoundedCornerShape(12.dp)).padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                Ico(R.drawable.ic_search, C.faint, 19)
                Spacer(Modifier.width(8.dp))
                Box(Modifier.weight(1f)) {
                    if (query.isEmpty()) Text(stringResource(R.string.lib_search), color = C.faint, fontSize = 15.sp, modifier = Modifier.clearAndSetSemantics { })
                    val spoken = stringResource(R.string.lib_search)
                    BasicTextField(query, { query = it }, singleLine = true, textStyle = TextStyle(color = C.text, fontSize = 15.sp),
                        cursorBrush = SolidColor(C.accent), modifier = Modifier.fillMaxWidth().semantics { contentDescription = spoken })
                }
                if (query.isNotEmpty()) stringResource(R.string.lib_search_clear).let { l ->
                    TextButton(onClick = { query = "" }, modifier = Modifier.semantics { contentDescription = l }) { Text("✕", color = C.muted) }
                }
            }
        }
        if (snap.loaded && !Media.canRead(ctx) && !Media.onlySome(ctx)) { AccessCard(); return@Column }
        LazyVerticalGrid(GridCells.Fixed(4), Modifier.fillMaxSize(), contentPadding = PaddingValues(10.dp),
            horizontalArrangement = Arrangement.spacedBy(3.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            item(span = { GridItemSpan(maxLineSpan) }, key = "chips") {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(bottom = 6.dp)) {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        listOf(R.string.f_all, R.string.f_photos, R.string.f_videos, R.string.f_starred).forEachIndexed { i, l ->
                            Chip((if (i == 3) "★ " else "") + stringResource(l), type == i) { type = i }
                        }
                    }
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        for (k in Kind.values()) {
                            val n = kinds[k] ?: continue
                            Chip(kindLabel(ctx, k), kind == k, "%,d".format(n)) { kind = if (kind == k) null else k }
                        }
                    }
                    if (Media.onlySome(ctx)) Text(stringResource(R.string.lib_only_some), color = C.warn, fontSize = 13.sp)
                }
            }
            if (!snap.loaded) item(span = { GridItemSpan(maxLineSpan) }, key = "wait") {
                Box(Modifier.fillMaxWidth().padding(40.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = C.accent) }
            } else if (shown.isEmpty()) item(span = { GridItemSpan(maxLineSpan) }, key = "none") {
                Text(stringResource(R.string.lib_empty), color = C.muted, modifier = Modifier.padding(vertical = 30.dp), textAlign = TextAlign.Center)
            }
            items(grid, key = { c -> if (c is Pic) c.p.key else "h" + (c as Head).title },
                span = { c -> GridItemSpan(if (c is Head) maxLineSpan else 1) }) { c ->
                when (c) {
                    is Head -> Row(Modifier.padding(top = 14.dp, bottom = 6.dp, start = 2.dp), verticalAlignment = Alignment.Bottom) {
                        Text(c.title, color = C.strong, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                        Spacer(Modifier.width(8.dp))
                        Text("%,d".format(c.count), color = C.faint, fontSize = 13.sp)
                    }
                    is Pic -> Tile(c.p, c.p.key in snap.stars, c.p.key in snap.onPc) { open(keys, c.index) }
                }
            }
            if (snap.onPc.isNotEmpty()) item(span = { GridItemSpan(maxLineSpan) }, key = "legend") {
                Row(Modifier.padding(top = 14.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(18.dp).clip(CircleShape).background(C.raised), contentAlignment = Alignment.Center) { Ico(R.drawable.ic_check, C.good, 12) }
                    Spacer(Modifier.width(6.dp))
                    Text(stringResource(R.string.lib_on_pc_legend), color = C.faint, fontSize = 13.sp)
                }
            }
        }
    }
}

@Composable
private fun PicGrid(snap: Snapshot, photos: List<Photo>, open: (List<String>, Int) -> Unit, header: (@Composable () -> Unit)? = null) {
    val keys = remember(photos) { photos.map { it.key } }
    LazyVerticalGrid(GridCells.Fixed(4), Modifier.fillMaxSize(), contentPadding = PaddingValues(10.dp),
        horizontalArrangement = Arrangement.spacedBy(3.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
        if (header != null) item(span = { GridItemSpan(maxLineSpan) }) { header() }
        items(photos.size, key = { photos[it].key }) { i ->
            val p = photos[i]
            Tile(p, p.key in snap.stars, p.key in snap.onPc) { open(keys, i) }
        }
    }
}

@Composable
private fun GridScreen(snap: Snapshot, title: String, keys: List<String>, albumId: Long?, onBack: () -> Unit, open: (List<String>, Int) -> Unit) {
    val ctx = LocalContext.current
    val album = albumId?.let { id -> snap.albums.firstOrNull { it.id == id } }
    val photos = remember(snap, keys, album) {
        (album?.keys ?: keys).mapNotNull { snap.byKey[it] }.sortedByDescending { it.taken }
    }
    var menu by remember { mutableStateOf(false) }
    var rename by remember { mutableStateOf(false) }
    var ask by remember { mutableStateOf(false) }
    BackHandler(onBack = onBack)
    Column(Modifier.fillMaxSize().background(C.bg)) {
        ScreenHeader(album?.name ?: title, onBack, stringResource(R.string.count_items, photos.size)) {
            if (album != null) Box {
                IconButton(onClick = { menu = true }) { Ico(R.drawable.ic_more, C.muted, label = stringResource(R.string.album_menu)) }
                DropdownMenu(menu, { menu = false }) {
                    DropdownMenuItem(text = { Text(stringResource(R.string.album_rename)) }, onClick = { menu = false; rename = true })
                    DropdownMenuItem(text = { Text(stringResource(R.string.album_delete)) }, onClick = { menu = false; ask = true })
                }
            }
        }
        if (photos.isEmpty()) Text(stringResource(if (album != null) R.string.album_empty else R.string.lib_empty), color = C.muted,
            modifier = Modifier.padding(24.dp))
        else PicGrid(snap, photos, open)
    }
    if (rename && album != null) NameDialog(stringResource(R.string.album_rename), album.name, onDone = { n ->
        rename = false; if (n.isNotBlank()) Library.renameAlbum(ctx, album.id, n)
    }, onCancel = { rename = false })
    if (ask && album != null) AlertDialog(onDismissRequest = { ask = false },
        title = { Text(stringResource(R.string.album_delete)) }, text = { Text(stringResource(R.string.album_delete_sub)) },
        confirmButton = { TextButton(onClick = { ask = false; Library.deleteAlbum(ctx, album.id); onBack() }) { Text(stringResource(R.string.album_delete), color = C.bad) } },
        dismissButton = { TextButton(onClick = { ask = false }) { Text(stringResource(R.string.cancel)) } })
}

@Composable
fun NameDialog(title: String, start: String, onDone: (String) -> Unit, onCancel: () -> Unit) {
    var name by remember { mutableStateOf(start) }
    AlertDialog(onDismissRequest = onCancel, title = { Text(title) },
        text = { OutlinedTextField(name, { name = it }, singleLine = true, label = { Text(stringResource(R.string.album_name)) }) },
        confirmButton = { TextButton(onClick = { onDone(name) }, enabled = name.isNotBlank()) { Text(stringResource(R.string.ok)) } },
        dismissButton = { TextButton(onClick = onCancel) { Text(stringResource(R.string.cancel)) } })
}

// ---------------------------------------------------------------- one photo

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PhotoScreen(snap: Snapshot, keys: List<String>, index: Int, paired: Boolean, onBack: () -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val photos = remember(snap.byKey, keys) { keys.mapNotNull { snap.byKey[it] } }
    BackHandler(onBack = onBack)
    if (photos.isEmpty()) { LaunchedEffect(Unit) { onBack() }; return }
    val pager = rememberPagerState(initialPage = index.coerceIn(0, photos.lastIndex)) { photos.size }
    val p = photos[pager.currentPage.coerceIn(0, photos.lastIndex)]
    val starred = p.key in snap.stars
    var albums by remember { mutableStateOf(false) }
    val delete = rememberDeleter { }

    Column(Modifier.fillMaxSize().background(Color.Black)) {
        Box(Modifier.weight(1f).fillMaxWidth()) {
            HorizontalPager(pager, Modifier.fillMaxSize(), key = { photos[it].key }) { i -> FullImage(photos[i]) }
            Row(Modifier.fillMaxWidth().background(Color(0x66000000)).padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = onBack) { Ico(R.drawable.ic_back, Color.White, 24, stringResource(R.string.back)) }
                Spacer(Modifier.weight(1f))
                IconButton(onClick = { Library.setStar(ctx, p.key, !starred) }) {
                    Ico(if (starred) R.drawable.ic_star else R.drawable.ic_star_line, if (starred) C.accent else Color.White, 24, stringResource(R.string.star))
                }
            }
            if (p.video) Box(Modifier.align(Alignment.Center).size(72.dp).clip(CircleShape).background(Color(0x990E1013))
                .clickable { play(ctx, p) }, contentAlignment = Alignment.Center) { Ico(R.drawable.ic_play, Color.White, 36, stringResource(R.string.play)) }
        }
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(topStart = 18.dp, topEnd = 18.dp)).background(C.bg)
            .padding(start = 14.dp, end = 14.dp, top = 14.dp, bottom = 4.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            val time = Instant.ofEpochMilli(p.taken).atZone(ZoneId.systemDefault())
            Text(dayOf(p.taken).format(fullDate) + " · " + time.format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT)),
                color = C.strong, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
            snap.places[p.key]?.let { place ->
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.clickable { showOnMap(ctx, snap.points[p.key]) }) {
                    Ico(R.drawable.ic_pin, C.muted, 18); Spacer(Modifier.width(6.dp)); Text(place, color = C.muted, fontSize = 14.5.sp)
                }
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Chip(kindLabel(ctx, p.kind), false) { }
                for (a in snap.albumsOf(p.key)) Chip(a.name, false) { albums = true }
            }
            val tech = buildList {
                if (p.width > 0 && p.height > 0) add("${p.width} × ${p.height}")
                if (p.video && p.durationMs > 0) add(duration(p.durationMs))
                add(fmtSize(ctx, p.size))
            }.joinToString(" · ")
            Text(tech + "\n" + p.name + " · " + p.bucket, color = C.faint, fontSize = 13.sp)
            if (paired) PcRow(p, p.key in snap.onPc) {
                scope.launch {
                    try {
                        val dir = withContext(Dispatchers.IO) { ShareWorker.copy(ctx, listOf(p.uri)) }
                        ShareWorker.enqueue(ctx, dir, 0, "")
                        Toast.makeText(ctx, R.string.sending_to_pc, Toast.LENGTH_SHORT).show()
                    } catch (e: Exception) {
                        Toast.makeText(ctx, e.message ?: "?", Toast.LENGTH_LONG).show()
                    }
                }
            }
            Row(Modifier.fillMaxWidth()) {
                val fit = rememberFitGroup()
                Action(if (starred) R.drawable.ic_star else R.drawable.ic_star_line, R.string.star, fit, if (starred) C.accent else C.text) {
                    Library.setStar(ctx, p.key, !starred)
                }
                Action(R.drawable.ic_album, R.string.album, fit) { albums = true }
                Action(R.drawable.ic_share, R.string.share, fit) { share(ctx, listOf(p)) }
                Action(R.drawable.ic_trash, R.string.delete, fit) { delete(listOf(p)) }
            }
        }
    }
    if (albums) AlbumDialog(snap, listOf(p.key)) { albums = false }
}

@Composable
private fun androidx.compose.foundation.layout.RowScope.Action(icon: Int, label: Int, fit: MutableFloatState, tint: Color = C.text, onClick: () -> Unit) {
    Column(Modifier.weight(1f).heightIn(min = 60.dp).clickable(onClick = onClick).padding(horizontal = 2.dp), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center) {
        Ico(icon, tint, 24)
        FitText(stringResource(label), C.text, 12.sp, group = fit)
    }
}

@Composable
private fun PcRow(p: Photo, onPc: Boolean, send: () -> Unit) {
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(C.card).border(1.dp, C.line, RoundedCornerShape(14.dp))
        .padding(horizontal = 14.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(36.dp).clip(RoundedCornerShape(10.dp)).background(if (onPc) Color(0xFF1E2B22) else C.raised), contentAlignment = Alignment.Center) {
            Ico(if (onPc) R.drawable.ic_check else R.drawable.ic_upload, if (onPc) C.good else C.muted, 20)
        }
        Spacer(Modifier.width(12.dp))
        Text(stringResource(if (onPc) R.string.on_your_pc else R.string.not_on_pc), color = C.strong, fontWeight = FontWeight.SemiBold,
            modifier = Modifier.weight(1f))
        if (!onPc) OutlinedButton(onClick = send) { Text(stringResource(R.string.send_to_pc), color = C.text) }
    }
}

@Composable
private fun FullImage(p: Photo) {
    val ctx = LocalContext.current
    val bmp by produceState(Thumbs.cached(p.key, 256), p.key) { Thumbs.full(ctx, p, 2048)?.let { value = it } }
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        bmp?.let { Image(it.asImageBitmap(), contentDescription = p.name, modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Fit) }
    }
}

private fun play(ctx: Context, p: Photo) {
    try {
        ctx.startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(p.uri, p.mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
    } catch (e: Exception) { }
}

private fun share(ctx: Context, photos: List<Photo>) {
    val i = if (photos.size == 1) Intent(Intent.ACTION_SEND).putExtra(Intent.EXTRA_STREAM, photos[0].uri).setType(photos[0].mime)
    else Intent(Intent.ACTION_SEND_MULTIPLE).putParcelableArrayListExtra(Intent.EXTRA_STREAM, ArrayList<Uri>(photos.map { it.uri })).setType("*/*")
    try { ctx.startActivity(Intent.createChooser(i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), null)) } catch (e: Exception) { }
}

private fun showOnMap(ctx: Context, ll: Pair<Double, Double>?) {
    ll ?: return
    val q = "%.6f,%.6f".format(Locale.ROOT, ll.first, ll.second)
    try { ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("geo:$q?q=$q"))) } catch (e: Exception) { }
}

@Composable
private fun AlbumDialog(snap: Snapshot, keys: List<String>, onClose: () -> Unit) {
    val ctx = LocalContext.current
    var newName by remember { mutableStateOf("") }
    AlertDialog(onDismissRequest = onClose, title = { Text(stringResource(R.string.album_add)) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                for (a in snap.albums) {
                    val inIt = keys.all { it in a.keys }
                    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable { Library.setInAlbum(ctx, a.id, keys, !inIt) },
                        verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(inIt, { Library.setInAlbum(ctx, a.id, keys, it) },
                            colors = CheckboxDefaults.colors(checkedColor = C.accent, checkmarkColor = C.onAccent))
                        Text(a.name, color = C.text)
                    }
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(newName, { newName = it }, singleLine = true, label = { Text(stringResource(R.string.album_new)) },
                        modifier = Modifier.weight(1f))
                    IconButton(onClick = {
                        if (newName.isNotBlank()) { val id = Library.newAlbum(ctx, newName); Library.setInAlbum(ctx, id, keys, true); newName = "" }
                    }) { Ico(R.drawable.ic_plus, C.accent, label = stringResource(R.string.album_new)) }
                }
            }
        },
        confirmButton = { TextButton(onClick = onClose) { Text(stringResource(R.string.done)) } })
}

// ---------------------------------------------------------------- places and albums

@Composable
private fun PlacesScreen(snap: Snapshot, openPlace: (String, List<String>) -> Unit) {
    val places = remember(snap.places, snap.byKey) {
        snap.places.entries.groupBy({ it.value }, { it.key })
            .mapValues { (_, ks) -> ks.mapNotNull { snap.byKey[it] }.sortedByDescending { it.taken } }
            .filterValues { it.isNotEmpty() }.toList().sortedByDescending { it.second.size }
    }
    Column(Modifier.fillMaxSize()) {
        ScreenHeader(stringResource(R.string.nav_places), sub = if (snap.placesLeft > 0) stringResource(R.string.places_looking, snap.placesLeft) else null)
        if (places.isEmpty()) {
            Text(stringResource(if (snap.placesLeft > 0) R.string.places_wait else R.string.places_none), color = C.muted, modifier = Modifier.padding(20.dp))
            return@Column
        }
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            items(places, key = { it.first }) { (name, photos) ->
                Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(C.card).border(1.dp, C.line, RoundedCornerShape(14.dp))
                    .clickable { openPlace(name, photos.map { it.key }) }.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Ico(R.drawable.ic_pin, C.accent, 20); Spacer(Modifier.width(8.dp))
                        Text(name, color = C.strong, fontSize = 16.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                        Text("%,d".format(photos.size), color = C.faint)
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        for (p in photos.take(5)) Thumb(p, 256, Modifier.weight(1f).aspectRatio(1f).clip(RoundedCornerShape(6.dp)))
                        repeat(5 - minOf(5, photos.size)) { Spacer(Modifier.weight(1f)) }
                    }
                }
            }
            item { Text(stringResource(R.string.places_note), color = C.faint, fontSize = 13.sp, modifier = Modifier.padding(4.dp)) }
        }
    }
}

@Composable
private fun AlbumsScreen(snap: Snapshot, openAlbum: (Album) -> Unit) {
    val ctx = LocalContext.current
    var create by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize()) {
        ScreenHeader(stringResource(R.string.nav_albums)) {
            TextButton(onClick = { create = true }) {
                Ico(R.drawable.ic_plus, C.accent, 18); Spacer(Modifier.width(4.dp)); Text(stringResource(R.string.album_new), color = C.accent)
            }
        }
        if (snap.albums.isEmpty()) {
            Text(stringResource(R.string.albums_none), color = C.muted, modifier = Modifier.padding(20.dp))
            return@Column
        }
        LazyVerticalGrid(GridCells.Fixed(2), Modifier.fillMaxSize(), contentPadding = PaddingValues(12.dp),
            horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            items(snap.albums, key = { it.id }) { a ->
                val photos = a.keys.mapNotNull { snap.byKey[it] }
                Column(Modifier.clickable { openAlbum(a) }) {
                    Box(Modifier.fillMaxWidth().aspectRatio(1f).clip(RoundedCornerShape(12.dp)).background(C.raised), contentAlignment = Alignment.Center) {
                        photos.firstOrNull()?.let { Thumb(it, 512, Modifier.fillMaxSize()) } ?: Ico(R.drawable.ic_album, C.faint, 36)
                    }
                    Text(a.name, color = C.strong, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.padding(top = 6.dp))
                    Text("%,d".format(photos.size), color = C.faint, fontSize = 13.sp)
                }
            }
        }
    }
    if (create) NameDialog(stringResource(R.string.album_new), "", onDone = { n -> create = false; if (n.isNotBlank()) Library.newAlbum(ctx, n) },
        onCancel = { create = false })
}

// ---------------------------------------------------------------- clean up

@Composable
private fun CleanUpScreen(snap: Snapshot, paired: Boolean, review: (String, List<String>, Boolean) -> Unit) {
    val ctx = LocalContext.current
    val now = System.currentTimeMillis()
    val onPc = remember(snap) { snap.photos.filter { it.key in snap.onPc } }
    val oldShots = remember(snap) { snap.photos.filter { it.kind == Kind.SCREENSHOTS && now - it.taken > 90L * 86_400_000 } }
    val bigVideos = remember(snap) { snap.photos.filter { it.video && it.size > 500L * 1024 * 1024 }.sortedByDescending { it.size } }
    val doubles by produceState<List<Photo>?>(null, snap.photos) { value = Library.doubles(ctx, snap.photos) }
    val (used, total) = remember(snap.photos) { Library.storage(snap.photos) }

    Column(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxWidth().background(C.bar).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(stringResource(R.string.nav_cleanup), color = C.strong, fontSize = 21.sp, fontWeight = FontWeight.Bold)
            if (total > 0) {
                Text(stringResource(R.string.clean_storage, fmtSize(ctx, used), fmtSize(ctx, total)), color = C.muted, fontSize = 14.sp)
                Box(Modifier.fillMaxWidth().height(10.dp).clip(RoundedCornerShape(5.dp)).background(C.line)) {
                    Box(Modifier.fillMaxWidth((used.toFloat() / total).coerceIn(0.01f, 1f)).fillMaxHeight().background(C.accent))
                }
            }
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(12.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            var any = false
            if (onPc.isNotEmpty()) {
                any = true
                CleanCard(stringResource(R.string.clean_on_pc), stringResource(R.string.clean_count_size, onPc.size, fmtSize(ctx, onPc.sumOf { it.size })),
                    onPc, stringResource(R.string.clean_on_pc_note), stringResource(R.string.clean_free_up), true) {
                    review(ctx.getString(R.string.clean_on_pc), onPc.map { it.key }, true)
                }
            } else if (!paired) {
                Text(stringResource(R.string.clean_no_pc), color = C.muted, fontSize = 14.sp)
            }
            if (oldShots.isNotEmpty()) {
                any = true
                CleanCard(stringResource(R.string.clean_old_shots), stringResource(R.string.clean_old_shots_sub, oldShots.size, fmtSize(ctx, oldShots.sumOf { it.size })),
                    oldShots, null, stringResource(R.string.review), false) { review(ctx.getString(R.string.clean_old_shots), oldShots.map { it.key }, false) }
            }
            val d = doubles
            if (d == null) Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(Modifier.size(18.dp), color = C.accent, strokeWidth = 2.dp); Spacer(Modifier.width(10.dp))
                Text(stringResource(R.string.clean_doubles_looking), color = C.muted, fontSize = 14.sp)
            } else if (d.isNotEmpty()) {
                any = true
                CleanCard(stringResource(R.string.clean_doubles), stringResource(R.string.clean_doubles_sub, d.size, fmtSize(ctx, d.sumOf { it.size })),
                    d, null, stringResource(R.string.review), false) { review(ctx.getString(R.string.clean_doubles), d.map { it.key }, false) }
            }
            if (bigVideos.isNotEmpty()) {
                any = true
                CleanCard(stringResource(R.string.clean_big_videos), stringResource(R.string.clean_big_videos_sub, bigVideos.size, fmtSize(ctx, bigVideos.sumOf { it.size })),
                    bigVideos, null, stringResource(R.string.review), false) { review(ctx.getString(R.string.clean_big_videos), bigVideos.map { it.key }, false) }
            }
            if (!any && d != null) Text(stringResource(R.string.clean_nothing), color = C.muted)
            Text(stringResource(if (Trash.toTrash) R.string.clean_note_trash else R.string.clean_note_delete), color = C.muted, fontSize = 13.5.sp)
        }
    }
}

@Composable
private fun CleanCard(title: String, sub: String, photos: List<Photo>, note: String?, button: String, primary: Boolean, onClick: () -> Unit) {
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(C.card)
        .border(1.dp, if (primary) Color(0xFF4A3A1A) else C.line, RoundedCornerShape(16.dp)).padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Column {
            Text(title, color = C.strong, fontSize = 16.5.sp, fontWeight = FontWeight.SemiBold)
            Text(sub, color = C.muted, fontSize = 14.sp)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
            for (p in photos.take(5)) Thumb(p, 256, Modifier.weight(1f).aspectRatio(1f).clip(RoundedCornerShape(6.dp)))
            repeat(5 - minOf(5, photos.size)) { Spacer(Modifier.weight(1f)) }
        }
        if (note != null) Text(note, color = C.good, fontSize = 13.5.sp)
        if (primary) Button(onClick = onClick, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp), shape = RoundedCornerShape(12.dp),
            colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.onAccent)) { Text(button, fontWeight = FontWeight.Bold) }
        else OutlinedButton(onClick = onClick, modifier = Modifier.fillMaxWidth().heightIn(min = 44.dp), shape = RoundedCornerShape(10.dp)) {
            Text(button, color = C.text, fontWeight = FontWeight.SemiBold)
        }
    }
}

@Composable
private fun ReviewScreen(snap: Snapshot, route: ReviewRoute, onBack: () -> Unit, open: (List<String>, Int) -> Unit) {
    val ctx = LocalContext.current
    val (title, keys, freeUp) = Triple(route.title, route.keys, route.freeUp)
    val photos = remember(snap.byKey, keys) { keys.mapNotNull { snap.byKey[it] } }
    val picked = route.picked
    val chosen = photos.filter { it.key in picked }
    val delete = rememberDeleter { onBack() }
    val scope = rememberCoroutineScope()
    var checking by remember { mutableStateOf(false) }
    BackHandler(onBack = onBack)
    Column(Modifier.fillMaxSize().background(C.bg)) {
        ScreenHeader(title, onBack, stringResource(R.string.review_picked, chosen.size, fmtSize(ctx, chosen.sumOf { it.size }))) {
            TextButton(onClick = { if (chosen.size == photos.size) picked.clear() else photos.forEach { picked[it.key] = Unit } }) {
                Text(stringResource(if (chosen.size == photos.size) R.string.pick_none else R.string.pick_all), color = C.accent)
            }
        }
        Box(Modifier.weight(1f)) {
            LazyVerticalGrid(GridCells.Fixed(3), Modifier.fillMaxSize(), contentPadding = PaddingValues(10.dp),
                horizontalArrangement = Arrangement.spacedBy(4.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                items(photos, key = { it.key }) { p ->
                    Column {
                        Tile(p, p.key in snap.stars, p.key in snap.onPc, p.key in picked) {
                            if (p.key in picked) picked.remove(p.key) else picked[p.key] = Unit
                        }
                        Text(fmtSize(ctx, p.size), color = C.faint, fontSize = 11.sp, modifier = Modifier.clickable { open(keys, photos.indexOf(p)) })
                    }
                }
            }
        }
        Column(Modifier.fillMaxWidth().background(C.bar).padding(12.dp)) {
            Button(onClick = {
                if (!freeUp) delete(chosen)
                else scope.launch {
                    // Free up space: the PC must say now that it still has each one, not only the app's own list.
                    checking = true
                    val sure = withContext(Dispatchers.IO) { confirmedOnPc(ctx, chosen) }
                    checking = false
                    if (sure == null) {
                        Toast.makeText(ctx, ctx.getString(R.string.free_up_no_pc), Toast.LENGTH_LONG).show()
                    } else {
                        val kept = chosen.size - sure.size
                        if (kept > 0) Toast.makeText(ctx, ctx.getString(R.string.free_up_kept, kept), Toast.LENGTH_LONG).show()
                        if (sure.isNotEmpty()) delete(sure)
                    }
                }
            }, enabled = chosen.isNotEmpty() && !checking, modifier = Modifier.fillMaxWidth().heightIn(min = 50.dp),
                shape = RoundedCornerShape(12.dp), colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.onAccent)) {
                Text(stringResource(if (Trash.toTrash) R.string.move_to_trash else R.string.delete_n, chosen.size), fontWeight = FontWeight.Bold)
            }
        }
    }
}
