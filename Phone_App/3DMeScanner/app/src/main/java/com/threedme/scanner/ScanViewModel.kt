package com.threedme.scanner

import android.app.Application
import android.media.AudioManager
import android.media.ToneGenerator
import android.util.Log
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.withContext
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

enum class Phase { Idle, Countdown, Preparing, Discovery, Analyzing, Scanning, Uploading, Processing, Done, Failed, Cancelled }

data class ScanProgress(
    val phase: Phase = Phase.Idle,
    val done: Int = 0,
    val total: Int = 0,
    val message: String = "",
    val sessionId: String? = null,
    val uploadsPending: Int = 0,
)

data class UiState(
    val settings: AppSettings = AppSettings(),
    val armStatus: String = "not checked",
    val armReferenced: Boolean = false,
    val serverStatus: String = "not checked",
    val scan: ScanProgress = ScanProgress(),
    val log: List<String> = emptyList(),
)

/**
 * Runs the whole scan: the phone is the orchestrator. It asks the server where to go,
 * moves the arm there, takes the photo, and uploads it while the arm moves on.
 */
class ScanViewModel(app: Application) : AndroidViewModel(app) {
    private val prefs = Prefs(app)
    private val _ui = MutableStateFlow(UiState(settings = prefs.load()))
    val ui: StateFlow<UiState> = _ui

    private var scanJob: Job? = null
    private var arm: ArmClient? = null

    private fun log(msg: String) {
        Log.i("3DMe", msg)
        val t = SimpleDateFormat("HH:mm:ss", Locale.US).format(Date())
        _ui.update { it.copy(log = (it.log + "$t  $msg").takeLast(200)) }
    }

    private fun progress(f: (ScanProgress) -> ScanProgress) = _ui.update { it.copy(scan = f(it.scan)) }

    fun updateSettings(s: AppSettings) {
        prefs.save(s)
        if (s.armAddress != _ui.value.settings.armAddress) { arm?.close(); arm = null }
        _ui.update { it.copy(settings = s) }
    }

    private fun armClient(): ArmClient = arm ?: ArmClient.parse(_ui.value.settings.armAddress)
        .let { (h, p) -> ArmClient(h, p) }.also { arm = it }

    private fun server() = _ui.value.settings.let { ServerClient(it.serverUrl, it.apiKey) }

    // ------------------------------------------------------------------ arm controls
    fun refreshArm() = viewModelScope.launch {
        try {
            val st = armClient().status()
            val ref = st["ref"] ?: "NO"
            _ui.update {
                it.copy(armReferenced = ref != "NO",
                    armStatus = "${st["state"]} · ref $ref · az ${st["az"]} pol ${st["pol"]} · drivers ${st["tmc"]}")
            }
        } catch (e: Exception) {
            arm?.close(); arm = null
            _ui.update { it.copy(armStatus = "unreachable: ${e.message}", armReferenced = false) }
        }
    }

    fun armCommand(cmd: String) = viewModelScope.launch {
        try {
            val r = armClient().cmd(cmd)
            log("$cmd -> $r")
            if (cmd.startsWith("JOG") || cmd.startsWith("HOME") || cmd.startsWith("MOVE")) {
                runCatching { armClient().cmd("WAIT 60000", 65_000) }
            }
        } catch (e: Exception) {
            log("$cmd failed: ${e.message}")
        }
        refreshArm()
    }

    fun refreshServer() = viewModelScope.launch {
        try {
            val h = server().health()
            _ui.update {
                it.copy(serverStatus = "online v${h.optString("version")} · " +
                        if (h.optBoolean("openmvs")) "textured mesh" else "point cloud only")
            }
        } catch (e: Exception) {
            _ui.update { it.copy(serverStatus = "unreachable: ${e.message}") }
        }
    }

    // ------------------------------------------------------------------ scan
    fun startScan(camera: CameraController) {
        if (scanJob?.isActive == true) return
        scanJob = viewModelScope.launch { runScan(camera) }
    }

    /** True while a scan (including its start countdown) is in progress. */
    val scanRunning: Boolean get() = scanJob?.isActive == true

    /** The Scan screen is showing (camera bound), so a volume-key start is allowed. */
    @Volatile var scanScreenVisible = false

    fun cancelScan() {
        scanJob?.cancel()
        viewModelScope.launch { runCatching { armClient().cmd("STOP") } }
    }

    fun resetScan() = progress { ScanProgress() }

    private class Uploader(
        private val vm: ScanViewModel, private val server: ServerClient, private val sid: String,
    ) {
        data class Item(val phase: String, val index: Int, val m1: Double, val m2: Double, val jpeg: ByteArray)

        private val queue = Channel<Item>(capacity = 6)   // backpressure: at most 6 photos in RAM
        @Volatile private var failure: Exception? = null

        private val job = vm.viewModelScope.launch {
            try {
                for (item in queue) {
                    var attempt = 0
                    while (true) {
                        try {
                            server.uploadPhoto(sid, item.phase, item.index, item.m1, item.m2, item.jpeg)
                            break
                        } catch (e: CancellationException) {
                            throw e
                        } catch (e: Exception) {
                            if (++attempt >= 4) throw e
                            vm.log("upload ${item.phase} ${item.index} failed (${e.message}), retrying")
                            delay(1000L * attempt)
                        }
                    }
                    vm.progress { it.copy(uploadsPending = (it.uploadsPending - 1).coerceAtLeast(0)) }
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                val err = IllegalStateException("Photo upload failed: ${e.message}", e)
                failure = err
                queue.close(err)          // makes the next add() throw instead of hanging
            }
        }

        suspend fun add(item: Item) {
            failure?.let { throw it }
            vm.progress { it.copy(uploadsPending = it.uploadsPending + 1) }
            queue.send(item)
        }

        suspend fun finish() {
            queue.close()
            job.join()
            failure?.let { throw it }
        }

        fun cancel() = job.cancel()
    }

    private suspend fun shoot(
        arm: ArmClient, camera: CameraController, up: Uploader, phase: String, wps: List<Waypoint>, lockFocus: Boolean,
    ) {
        val settle = _ui.value.settings.settleMs.toLong()
        progress { it.copy(done = 0, total = wps.size) }
        for ((k, wp) in wps.withIndex()) {
            val (az, pol) = try {
                arm.moveAndWait(wp.command)
            } catch (e: ArmClient.ArmError) {
                // A waypoint outside the arm's soft limits is skipped, anything else stops the scan.
                if (!e.reply.contains("LIMIT")) throw e
                log("skipped ${wp.command}: ${e.reply}")
                progress { it.copy(done = k + 1) }
                continue
            }
            delay(settle)                              // let the arm stop swinging
            if (!lockFocus) camera.focusCentre()
            val jpeg = camera.takeJpeg()
            up.add(Uploader.Item(phase, wp.index, az, pol, jpeg))
            progress { it.copy(done = k + 1) }
        }
    }

    private suspend fun runScan(camera: CameraController) {
        val s = _ui.value.settings
        val server = server()
        val arm = armClient()
        try {
            // Countdown so the phone can be put in the mount screen-down after pressing Start.
            if (s.startDelayS > 0) {
                val tone = runCatching { ToneGenerator(AudioManager.STREAM_MUSIC, 80) }.getOrNull()
                try {
                    for (t in s.startDelayS downTo 1) {
                        progress { ScanProgress(phase = Phase.Countdown,
                            message = "Starting in $t s: mount the phone now (volume down cancels)") }
                        tone?.startTone(if (t <= 3) ToneGenerator.TONE_PROP_BEEP2 else ToneGenerator.TONE_PROP_BEEP, 120)
                        delay(1000)
                    }
                    tone?.startTone(ToneGenerator.TONE_PROP_ACK, 300)
                } finally { tone?.release() }
            }
            progress { ScanProgress(phase = Phase.Preparing, message = "Checking arm and server") }
            val st = arm.status()
            if (st["ref"] == "NO") throw IllegalStateException("Arm has no position reference. Jog it to the zero pose and press Set zero.")
            if (st["tmc"] != "OK") throw IllegalStateException("Arm drivers report a fault (TMC). Check power and run TMC on the arm.")
            server.health()
            val radiusM = server.config().getJSONObject("arm").getDouble("radius_mm") / 1000.0
            val zoom = camera.setUltraWide(s.ultraWide)
            log("lens: ${if (zoom < 0.99f) "ultra-wide ${"%.2f".format(zoom)}x" else "main 1x"}")
            camera.lockForScan(if (s.lockFocus) radiusM.toFloat() else null)

            val name = "Scan " + SimpleDateFormat("MMM d HH:mm", Locale.US).format(Date())
            val (sid, discovery) = server.createSession(name)
            log("session $sid")
            progress { it.copy(sessionId = sid, phase = Phase.Discovery, message = "Looking at the leg") }
            var up = Uploader(this, server, sid)
            shoot(arm, camera, up, "discovery", discovery, s.lockFocus)
            progress { it.copy(phase = Phase.Uploading, message = "Finishing uploads") }
            up.finish()

            progress { it.copy(phase = Phase.Analyzing, message = "Finding the leg, planning a safe path") }
            val leg = server.analyze(sid).getJSONObject("leg")
            log("leg model: ${leg.optString("source")} r=${leg.optDouble("radius_mm")} mm")
            val plan = server.plan(sid, s.quality)
            log("plan: ${plan.size} photos (${s.quality})")

            progress { it.copy(phase = Phase.Scanning, message = "Scanning") }
            up = Uploader(this, server, sid)
            shoot(arm, camera, up, "scan", plan, s.lockFocus)
            progress { it.copy(phase = Phase.Uploading, message = "Finishing uploads") }
            up.finish()
            runCatching { arm.cmd("HOME") }

            progress { it.copy(phase = Phase.Processing, message = "Server is building the model", done = 0, total = 100) }
            server.reconstruct(sid)
            while (true) {
                delay(2000)
                val ss = server.session(sid)
                val job = ss.optJSONObject("job")
                when (ss.optString("state")) {
                    "done" -> break
                    "failed" -> throw IllegalStateException("Reconstruction failed: ${job?.optString("error")}")
                }
                val pct = ((job?.optDouble("progress", 0.0) ?: 0.0) * 100).toInt()
                progress { it.copy(done = pct, message = "Server: ${job?.optString("stage") ?: "queued"}") }
            }
            progress { it.copy(phase = Phase.Done, done = 100, message = "Model ready") }
            log("done: $sid")
        } catch (e: CancellationException) {
            progress { it.copy(phase = Phase.Cancelled, message = "Cancelled") }
            throw e
        } catch (e: Exception) {
            log("scan failed: ${e.message}")
            runCatching { arm.cmd("STOP") }
            progress { it.copy(phase = Phase.Failed, message = e.message ?: e.toString()) }
        } finally {
            withContext(NonCancellable) { camera.unlock() }
        }
    }

    override fun onCleared() {
        arm?.close()
    }
}
