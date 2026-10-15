package com.threedme.scanner

import android.content.Context
import android.hardware.camera2.CaptureRequest
import androidx.annotation.OptIn
import androidx.camera.camera2.interop.Camera2CameraControl
import androidx.camera.camera2.interop.CaptureRequestOptions
import androidx.camera.camera2.interop.ExperimentalCamera2Interop
import androidx.camera.core.Camera
import androidx.camera.core.CameraSelector
import androidx.camera.core.FocusMeteringAction
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleOwner
import kotlinx.coroutines.guava.await
import kotlinx.coroutines.suspendCancellableCoroutine
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/**
 * Back camera with photogrammetry-friendly behaviour:
 *  - full-resolution JPEGs (EXIF kept, so the server can read the focal length)
 *  - exposure and white balance locked for the whole scan, so every photo of the
 *    foot has the same brightness and colour
 *  - focus either locked at the arm radius or re-focused at the centre per photo
 */
class CameraController(private val context: Context) {
    private var camera: Camera? = null
    private var capture: ImageCapture? = null

    suspend fun bind(owner: LifecycleOwner, previewView: PreviewView) {
        val provider = ProcessCameraProvider.getInstance(context).await()
        val preview = Preview.Builder().build().also { it.setSurfaceProvider(previewView.surfaceProvider) }
        val ic = ImageCapture.Builder()
            .setCaptureMode(ImageCapture.CAPTURE_MODE_MAXIMIZE_QUALITY)
            .setJpegQuality(95)
            .setResolutionSelector(
                ResolutionSelector.Builder()
                    .setResolutionStrategy(ResolutionStrategy.HIGHEST_AVAILABLE_STRATEGY)
                    .build()
            )
            .build()
        provider.unbindAll()
        camera = provider.bindToLifecycle(owner, CameraSelector.DEFAULT_BACK_CAMERA, preview, ic)
        capture = ic
    }

    /**
     * 0.5x = the ultra-wide lens (the lowest zoom ratio the logical back camera offers),
     * 1.0x = the main lens. Returns the zoom ratio actually applied.
     */
    suspend fun setUltraWide(ultra: Boolean): Float {
        val cam = camera ?: return 1f
        val min = cam.cameraInfo.zoomState.value?.minZoomRatio ?: 1f
        val ratio = if (ultra) min else 1f
        runCatching { cam.cameraControl.setZoomRatio(ratio).await() }
        return ratio
    }

    /** Meter once on the centre of the frame, then lock exposure + white balance. */
    @OptIn(ExperimentalCamera2Interop::class)
    suspend fun lockForScan(focusDistanceM: Float?) {
        val cam = camera ?: error("camera not bound")
        val point = androidx.camera.core.SurfaceOrientedMeteringPointFactory(1f, 1f).createPoint(0.5f, 0.5f)
        runCatching {
            cam.cameraControl.startFocusAndMetering(
                FocusMeteringAction.Builder(point).setAutoCancelDuration(5, TimeUnit.SECONDS).build()
            ).await()
        }
        val opts = CaptureRequestOptions.Builder()
            .setCaptureRequestOption(CaptureRequest.CONTROL_AE_LOCK, true)
            .setCaptureRequestOption(CaptureRequest.CONTROL_AWB_LOCK, true)
        if (focusDistanceM != null && focusDistanceM > 0f) {
            opts.setCaptureRequestOption(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_OFF)
            opts.setCaptureRequestOption(CaptureRequest.LENS_FOCUS_DISTANCE, 1f / focusDistanceM) // diopters
        }
        Camera2CameraControl.from(cam.cameraControl).setCaptureRequestOptions(opts.build()).await()
    }

    @OptIn(ExperimentalCamera2Interop::class)
    suspend fun unlock() {
        val cam = camera ?: return
        runCatching { Camera2CameraControl.from(cam.cameraControl).clearCaptureRequestOptions().await() }
    }

    /** Autofocus on the centre (used when focus is not locked). */
    suspend fun focusCentre() {
        val cam = camera ?: return
        val point = androidx.camera.core.SurfaceOrientedMeteringPointFactory(1f, 1f).createPoint(0.5f, 0.5f)
        runCatching {
            cam.cameraControl.startFocusAndMetering(
                FocusMeteringAction.Builder(point, FocusMeteringAction.FLAG_AF).disableAutoCancel().build()
            ).await()
        }
    }

    /** Take one photo and return the JPEG bytes (with EXIF). */
    suspend fun takeJpeg(): ByteArray = suspendCancellableCoroutine { cont ->
        val ic = capture ?: run { cont.resumeWithException(IllegalStateException("camera not bound")); return@suspendCancellableCoroutine }
        ic.takePicture(ContextCompat.getMainExecutor(context), object : ImageCapture.OnImageCapturedCallback() {
            override fun onCaptureSuccess(image: ImageProxy) {
                try {
                    val buf = image.planes[0].buffer
                    val bytes = ByteArray(buf.remaining())
                    buf.get(bytes)
                    cont.resume(bytes)
                } catch (e: Exception) {
                    cont.resumeWithException(e)
                } finally {
                    image.close()
                }
            }

            override fun onError(exception: ImageCaptureException) {
                cont.resumeWithException(exception)
            }
        })
    }
}
