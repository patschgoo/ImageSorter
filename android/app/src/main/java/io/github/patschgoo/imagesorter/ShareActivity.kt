package io.github.patschgoo.imagesorter

import androidx.compose.foundation.layout.PaddingValues
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.ParcelFileDescriptor
import android.provider.OpenableColumns
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException
import java.util.UUID

/** "Share → ImageSorter" from any app: the photos and videos go to the PC, into an album if one is picked. */
class ShareActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val uris = sharedUris(intent)
        val store = Store(this)
        if (!store.paired) {
            Toast.makeText(this, R.string.share_not_paired, Toast.LENGTH_LONG).show()
            startActivity(Intent(this, MainActivity::class.java))
            finish(); return
        }
        if (uris.isEmpty()) { finish(); return }
        setContent { IsTheme { ShareSheet(uris, onDone = { finish() }) } }
    }

    @Suppress("DEPRECATION")
    private fun sharedUris(i: Intent): List<Uri> = when (i.action) {
        Intent.ACTION_SEND -> listOfNotNull(
            if (Build.VERSION.SDK_INT >= 33) i.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java) else i.getParcelableExtra(Intent.EXTRA_STREAM))
        Intent.ACTION_SEND_MULTIPLE ->
            (if (Build.VERSION.SDK_INT >= 33) i.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
            else i.getParcelableArrayListExtra(Intent.EXTRA_STREAM)) ?: emptyList()
        else -> emptyList()
    }
}

private const val NEW_ALBUM = -1
private const val NO_ALBUM = 0

@Composable
fun ShareSheet(uris: List<Uri>, onDone: () -> Unit) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val store = remember { Store(ctx) }
    val scope = rememberCoroutineScope()
    var albums by remember { mutableStateOf<List<Api.Album>>(emptyList()) }
    var canAlbum by remember { mutableStateOf(false) }
    var album by remember { mutableStateOf(NO_ALBUM) }
    var newName by remember { mutableStateOf("") }
    var menu by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) {
        try {
            withContext(Dispatchers.IO) {
                val api = store.api()!!
                val me = api.me()
                canAlbum = me.optBoolean("edit")
                if (!me.optBoolean("upload")) error = ctx.getString(R.string.err_upload_off)
                if (canAlbum) albums = api.albums()
            }
        } catch (e: Exception) {
            error = ctx.getString(if (Net.vpnOn(ctx)) R.string.unreachable_pc else R.string.unreachable_tailscale)
        }
    }

    Box(Modifier.fillMaxSize().clickable(enabled = !busy) { onDone() }, contentAlignment = Alignment.BottomCenter) {
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(topStart = 22.dp, topEnd = 22.dp)).background(C.card)
            .clickable(interactionSource = remember { MutableInteractionSource() }, indication = null) {}.navigationBarsPadding().padding(18.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                AppIcon(36)
                Column {
                    Text(stringResource(R.string.share_title, uris.size), color = C.strong, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                    Text(stringResource(R.string.share_where, store.name), color = C.muted, fontSize = 13.sp)
                }
            }
            if (canAlbum) {
                Box {
                    OutlinedButton(onClick = { menu = true }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                        Text(stringResource(R.string.share_album) + ": " + when (album) {
                            NO_ALBUM -> stringResource(R.string.share_no_album)
                            NEW_ALBUM -> stringResource(R.string.share_new_album)
                            else -> albums.firstOrNull { it.id == album }?.name ?: ""
                        }, color = C.text)
                    }
                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                        DropdownMenuItem(text = { Text(stringResource(R.string.share_no_album)) }, onClick = { album = NO_ALBUM; menu = false })
                        albums.forEach { a -> DropdownMenuItem(text = { Text(a.name) }, onClick = { album = a.id; menu = false }) }
                        DropdownMenuItem(text = { Text(stringResource(R.string.share_new_album)) }, onClick = { album = NEW_ALBUM; menu = false })
                    }
                }
                if (album == NEW_ALBUM) OutlinedTextField(newName, { newName = it }, singleLine = true,
                    label = { Text(stringResource(R.string.share_album_name)) }, modifier = Modifier.fillMaxWidth())
            }
            error?.let { Text(it, color = C.warn, fontSize = 13.sp) }
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                // Equal widths, so "Abbrechen" fits with large system text; labels shrink together, never split mid-word.
                val fit = rememberFitGroup()
                OutlinedButton(onClick = onDone, enabled = !busy, modifier = Modifier.weight(1f).heightIn(min = 48.dp),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 8.dp)) {
                    FitText(stringResource(R.string.cancel), C.text, 14.sp, maxLines = 2, group = fit)
                }
                Button(onClick = {
                    busy = true
                    scope.launch {
                        try {
                            val dir = withContext(Dispatchers.IO) { ShareWorker.copy(ctx, uris) }
                            ShareWorker.enqueue(ctx, dir, album, if (album == NEW_ALBUM) newName.trim() else "")
                            Toast.makeText(ctx, ctx.getString(R.string.share_sending, uris.size), Toast.LENGTH_SHORT).show()
                            onDone()
                        } catch (e: Exception) {      // IOException, or SecurityException without access to a file
                            error = e.message ?: e.javaClass.simpleName; busy = false
                        }
                    }
                }, enabled = !busy && !(album == NEW_ALBUM && newName.isBlank()), modifier = Modifier.weight(1f).heightIn(min = 48.dp),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 8.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.onAccent)) {
                    FitText(stringResource(if (busy) R.string.share_preparing else R.string.send), C.onAccent, 14.sp,
                        fontWeight = FontWeight.SemiBold, maxLines = 2, group = fit)
                }
            }
            Text(stringResource(R.string.share_note), color = C.faint, fontSize = 13.sp)
        }
    }
}

/** Sends shared files from the app's own copy (the sharing app's permission ends when the sheet closes). */
class ShareWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    companion object {
        /** Copies the shared files into the app's cache, each in a folder of its own, keeping its name and date. */
        fun copy(context: Context, uris: List<Uri>): File {
            val dir = File(context.cacheDir, "share/" + UUID.randomUUID())
            uris.forEachIndexed { i, uri ->
                var name = "shared-$i.jpg"
                var mtime = 0L
                context.contentResolver.query(uri, null, null, null, null)?.use { c ->
                    if (c.moveToFirst()) {
                        c.getColumnIndex(OpenableColumns.DISPLAY_NAME).takeIf { it >= 0 }?.let { c.getString(it) }?.let { name = it }
                        c.getColumnIndex("date_modified").takeIf { it >= 0 }?.let { mtime = c.getLong(it) * 1000 }
                    }
                }
                val target = File(dir, "$i/" + name.replace('/', '_'))
                target.parentFile!!.mkdirs()
                (try { Media.openOriginal(context, uri) } catch (e: Exception) { null }
                    ?: context.contentResolver.openFileDescriptor(uri, "r")
                    ?: throw IOException("Cannot read $uri")).use { pfd ->
                    ParcelFileDescriptor.AutoCloseInputStream(pfd).use { input -> target.outputStream().use { input.copyTo(it) } }
                }
                if (mtime > 0) target.setLastModified(mtime)
            }
            return dir
        }

        fun enqueue(context: Context, dir: File, album: Int, newAlbum: String) {
            WorkManager.getInstance(context).enqueue(OneTimeWorkRequestBuilder<ShareWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setInputData(workDataOf("dir" to dir.path, "album" to album, "new_album" to newAlbum))
                .build())
        }
    }

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val ctx = applicationContext
        val dir = File(inputData.getString("dir") ?: return@withContext Result.failure())
        val api = Store(ctx).api() ?: return@withContext Result.failure()
        val files = dir.listFiles()?.sortedBy { it.name.toIntOrNull() ?: 0 }?.mapNotNull { it.listFiles()?.firstOrNull() } ?: emptyList()
        val ids = mutableListOf<String>()
        try {
            val uploader = Uploader(api)
            files.forEachIndexed { i, f ->
                try { setForeground(Backup.foregroundInfo(ctx, ctx.getString(R.string.note_sending, i + 1, files.size), i + 1, files.size)) } catch (e: Exception) { }
                OpenFile(ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY)).use { of ->
                    val cid = ContentId.of(of)
                    uploader.send(of, cid, f.name, f.lastModified(), { isStopped })
                    ids += cid
                }
            }
            var album = inputData.getInt("album", NO_ALBUM)
            val newAlbum = inputData.getString("new_album") ?: ""
            if (album == NEW_ALBUM && newAlbum.isNotEmpty()) album = api.albumNew(newAlbum)
            if (album > 0 && ids.isNotEmpty()) api.albumAdd(album, ids)
            dir.deleteRecursively()
            Result.success()
        } catch (e: InterruptedException) {
            Result.retry()
        } catch (e: Api.HttpError) {
            if (e.status >= 500 && e.status != 507) Result.retry() else { dir.deleteRecursively(); Result.failure() }
        } catch (e: IOException) {
            if (runAttemptCount < 5) Result.retry() else { dir.deleteRecursively(); Result.failure() }
        }
    }
}
