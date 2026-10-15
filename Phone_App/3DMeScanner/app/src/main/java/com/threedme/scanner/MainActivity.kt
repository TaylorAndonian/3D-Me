package com.threedme.scanner

import android.Manifest
import android.annotation.SuppressLint
import android.content.pm.PackageManager
import android.os.Bundle
import android.view.KeyEvent
import android.view.WindowManager
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.camera.view.PreviewView
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle

class MainActivity : ComponentActivity() {
    private val vm: ScanViewModel by viewModels()
    private lateinit var camera: CameraController

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        camera = CameraController(this)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)   // scans take minutes
        setContent {
            val dark = isSystemInDarkTheme()
            MaterialTheme(colorScheme = if (dark) darkColorScheme(primary = Color(0xFF3CC4AD))
                                        else lightColorScheme(primary = Color(0xFF0B6E5F))) {
                Surface(Modifier.fillMaxSize()) { App(vm, camera) }
            }
        }
    }

    // The screen faces the mount during a scan, so the volume keys (or a Bluetooth selfie
    // remote, which sends volume-up) control it: up = start, down = stop.
    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean {
        if (event.repeatCount == 0) when (keyCode) {
            KeyEvent.KEYCODE_VOLUME_UP -> {
                if (vm.scanScreenVisible && !vm.scanRunning && vm.ui.value.armReferenced) { vm.startScan(camera); return true }
            }
            KeyEvent.KEYCODE_VOLUME_DOWN -> {
                if (vm.scanRunning) { vm.cancelScan(); return true }
            }
        }
        return super.onKeyDown(keyCode, event)
    }
}

private enum class Tab(val label: String) { Setup("Setup"), Scan("Scan"), Results("Results") }

@Composable
private fun App(vm: ScanViewModel, camera: CameraController) {
    var tab by rememberSaveable { mutableStateOf(Tab.Setup) }
    val ui by vm.ui.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.refreshServer(); vm.refreshArm() }
    Scaffold(
        bottomBar = {
            NavigationBar {
                Tab.entries.forEach { t ->
                    NavigationBarItem(
                        selected = tab == t, onClick = { tab = t }, label = { Text(t.label) },
                        icon = {
                            Icon(when (t) { Tab.Setup -> Icons.Filled.Settings; Tab.Scan -> Icons.Filled.PlayArrow; Tab.Results -> Icons.Filled.Check }, null)
                        })
                }
            }
        }
    ) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (tab) {
                Tab.Setup -> SetupScreen(ui, vm)
                Tab.Scan -> ScanScreen(ui, vm, camera) { tab = Tab.Results }
                Tab.Results -> ResultsScreen(ui)
            }
        }
    }
}

// ---------------------------------------------------------------------------- setup
@Composable
private fun SetupScreen(ui: UiState, vm: ScanViewModel) {
    val s = ui.settings
    var confirmZero by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("3D-Me Scanner v0.3 (ultra-wide option)", style = MaterialTheme.typography.headlineSmall)

        Card { Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Processing server (PC)", style = MaterialTheme.typography.titleSmall)
            OutlinedTextField(s.serverUrl, { vm.updateSettings(s.copy(serverUrl = it)) },
                label = { Text("Server URL") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
            OutlinedTextField(s.apiKey, { vm.updateSettings(s.copy(apiKey = it)) },
                label = { Text("API key (optional)") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                visualTransformation = PasswordVisualTransformation())
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedButton(onClick = { vm.refreshServer() }) { Text("Test") }
                Spacer(Modifier.width(10.dp))
                Text(ui.serverStatus, style = MaterialTheme.typography.bodySmall)
            }
        } }

        Card { Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Arm", style = MaterialTheme.typography.titleSmall)
            OutlinedTextField(s.armAddress, { vm.updateSettings(s.copy(armAddress = it)) },
                label = { Text("Arm address (host:port)") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedButton(onClick = { vm.refreshArm() }) { Text("Check") }
                Spacer(Modifier.width(10.dp))
                Text(ui.armStatus, style = MaterialTheme.typography.bodySmall)
            }
            Text("No endstops: jog the arm to its zero pose, then press Set zero.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            JogRow("Azimuth", "AZ", vm)
            JogRow("Polar", "POL", vm)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { confirmZero = true }) { Text("Set zero") }
                OutlinedButton(onClick = { vm.armCommand("HOME") }) { Text("Go to zero") }
                OutlinedButton(onClick = { vm.armCommand("RELEASE") }) { Text("Release") }
            }
        } }

        Card { Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Scan", style = MaterialTheme.typography.titleSmall)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("quick", "standard", "fine").forEach { q ->
                    FilterChip(selected = s.quality == q, onClick = { vm.updateSettings(s.copy(quality = q)) },
                        label = { Text(q) })
                }
            }
            OutlinedTextField(s.settleMs.toString(), { v -> v.toIntOrNull()?.let { vm.updateSettings(s.copy(settleMs = it.coerceIn(0, 5000))) } },
                label = { Text("Settle time after each move (ms)") }, singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), modifier = Modifier.fillMaxWidth())
            OutlinedTextField(s.startDelayS.toString(), { v -> v.toIntOrNull()?.let { vm.updateSettings(s.copy(startDelayS = it.coerceIn(0, 120))) } },
                label = { Text("Countdown before the scan starts (s)") }, singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), modifier = Modifier.fillMaxWidth())
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(checked = s.ultraWide, onCheckedChange = { vm.updateSettings(s.copy(ultraWide = it)) })
                Spacer(Modifier.width(10.dp))
                Text(if (s.ultraWide) "Ultra-wide lens (0.5x)" else "Main lens (1x)", style = MaterialTheme.typography.bodyMedium)
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(checked = s.lockFocus, onCheckedChange = { vm.updateSettings(s.copy(lockFocus = it)) })
                Spacer(Modifier.width(10.dp))
                Text(if (s.lockFocus) "Focus locked at arm radius" else "Autofocus before every photo",
                    style = MaterialTheme.typography.bodyMedium)
            }
        } }

        LogCard(ui.log)
    }
    if (confirmZero) {
        AlertDialog(onDismissRequest = { confirmZero = false },
            title = { Text("Set zero here?") },
            text = { Text("Only do this when the arm is exactly at its zero pose. All scan positions are measured from it.") },
            confirmButton = { TextButton(onClick = { confirmZero = false; vm.armCommand("ZERO") }) { Text("Set zero") } },
            dismissButton = { TextButton(onClick = { confirmZero = false }) { Text("Cancel") } })
    }
}

@Composable
private fun JogRow(label: String, axis: String, vm: ScanViewModel) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        Text(label, Modifier.width(64.dp), style = MaterialTheme.typography.bodyMedium)
        listOf(-10, -1, 1, 10).forEach { d ->
            OutlinedButton(onClick = { vm.armCommand("JOG $axis $d") }, contentPadding = PaddingValues(horizontal = 10.dp)) {
                Text(if (d > 0) "+$d" else "$d")
            }
        }
    }
}

@Composable
private fun LogCard(log: List<String>) {
    if (log.isEmpty()) return
    Card { Column(Modifier.padding(12.dp)) {
        Text("Log", style = MaterialTheme.typography.titleSmall)
        log.takeLast(12).forEach { Text(it, fontFamily = FontFamily.Monospace, fontSize = 11.sp) }
    } }
}

// ---------------------------------------------------------------------------- scan
@Composable
private fun ScanScreen(ui: UiState, vm: ScanViewModel, camera: CameraController, onDone: () -> Unit) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    var granted by remember {
        mutableStateOf(ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
    }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted = it }
    LaunchedEffect(Unit) { if (!granted) launcher.launch(Manifest.permission.CAMERA) }
    if (!granted) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Button(onClick = { launcher.launch(Manifest.permission.CAMERA) }) { Text("Allow camera") }
        }
        return
    }
    val previewView = remember { PreviewView(context).apply { scaleType = PreviewView.ScaleType.FIT_CENTER } }
    LaunchedEffect(previewView) { runCatching { camera.bind(owner, previewView) } }
    LaunchedEffect(ui.settings.ultraWide) { kotlinx.coroutines.delay(500); camera.setUltraWide(ui.settings.ultraWide) }
    val p = ui.scan
    DisposableEffect(Unit) { vm.scanScreenVisible = true; onDispose { vm.scanScreenVisible = false } }
    val running = p.phase in setOf(Phase.Countdown, Phase.Preparing, Phase.Discovery, Phase.Analyzing, Phase.Scanning, Phase.Uploading, Phase.Processing)

    Column(Modifier.fillMaxSize()) {
        AndroidView({ previewView }, Modifier.fillMaxWidth().weight(1f).background(Color.Black))
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(p.phase.name, style = MaterialTheme.typography.titleMedium)
            if (p.total > 0) {
                LinearProgressIndicator(progress = { p.done.toFloat() / p.total }, modifier = Modifier.fillMaxWidth())
            }
            val counts = if (p.total > 0 && p.phase != Phase.Processing) "  ${p.done}/${p.total}" else ""
            val pending = if (p.uploadsPending > 0) "  ·  ${p.uploadsPending} uploading" else ""
            Text(p.message + counts + pending, style = MaterialTheme.typography.bodyMedium,
                color = if (p.phase == Phase.Failed) MaterialTheme.colorScheme.error else Color.Unspecified)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (running) {
                    Button(onClick = { vm.cancelScan() }, colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)) { Text("Stop") }
                } else {
                    Button(onClick = { vm.startScan(camera) }, enabled = ui.armReferenced) { Text("Start scan") }
                    if (p.phase == Phase.Done) OutlinedButton(onClick = onDone) { Text("View model") }
                }
            }
            if (!ui.armReferenced && !running) {
                Text("Arm not ready: ${ui.armStatus}. Use Setup to set zero.", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error)
            }
            Text("Press Start (or volume up) and mount the phone during the countdown. Volume down stops the scan.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text("Keep the patient still. The arm stays clear of the leg automatically.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

// ---------------------------------------------------------------------------- results
@SuppressLint("SetJavaScriptEnabled")
@Composable
private fun ResultsScreen(ui: UiState) {
    val url = ServerClient(ui.settings.serverUrl, ui.settings.apiKey).dashboardUrl
    AndroidView(factory = { ctx ->
        WebView(ctx).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            webViewClient = WebViewClient()
            loadUrl(url)
        }
    }, update = { if (it.url != url) it.loadUrl(url) }, modifier = Modifier.fillMaxSize())
}
