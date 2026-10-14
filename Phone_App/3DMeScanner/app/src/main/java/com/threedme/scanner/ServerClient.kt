package com.threedme.scanner

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

/** One arm position the server wants a photo from. */
data class Waypoint(
    val index: Int,
    val azimuthDeg: Double,
    val polarDeg: Double,
    val command: String,
) {
    companion object {
        fun list(arr: JSONArray) = (0 until arr.length()).map {
            val o = arr.getJSONObject(it)
            Waypoint(o.getInt("index"), o.getDouble("azimuth_deg"), o.getDouble("polar_deg"), o.getString("command"))
        }
    }
}

/** HTTP client for the PC processing server (threedme.server). */
class ServerClient(baseUrl: String, private val apiKey: String = "") {
    private val base = baseUrl.trim().trimEnd('/').let { if (it.startsWith("http")) it else "http://$it" }
    private val http = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(120, TimeUnit.SECONDS)
        .writeTimeout(120, TimeUnit.SECONDS)
        .build()
    private val json = "application/json".toMediaType()

    val dashboardUrl: String get() = if (apiKey.isBlank()) "$base/" else "$base/?key=$apiKey"

    private fun req(path: String) = Request.Builder().url(base + path).apply {
        if (apiKey.isNotBlank()) header("x-api-key", apiKey)
    }

    private suspend fun call(r: Request): JSONObject = withContext(Dispatchers.IO) {
        http.newCall(r).execute().use { resp ->
            val body = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) {
                val detail = runCatching { JSONObject(body).optString("detail") }.getOrNull()
                throw IOException("server ${resp.code}: ${detail ?: body.take(200)}")
            }
            if (body.trimStart().startsWith("[")) JSONObject().put("items", JSONArray(body)) else JSONObject(body)
        }
    }

    private suspend fun post(path: String, body: JSONObject = JSONObject()) =
        call(req(path).post(body.toString().toRequestBody(json)).build())

    private suspend fun get(path: String) = call(req(path).get().build())

    suspend fun health() = get("/health")

    suspend fun config() = get("/config")

    /** Returns (session id, discovery waypoints). */
    suspend fun createSession(name: String): Pair<String, List<Waypoint>> {
        val r = post("/sessions", JSONObject().put("name", name))
        return r.getString("session_id") to Waypoint.list(r.getJSONArray("discovery"))
    }

    suspend fun uploadPhoto(sid: String, phase: String, index: Int, motor1: Double, motor2: Double, jpeg: ByteArray) {
        val body = MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("phase", phase)
            .addFormDataPart("index", index.toString())
            .addFormDataPart("motor_1_deg", motor1.toString())
            .addFormDataPart("motor_2_deg", motor2.toString())
            .addFormDataPart("file", "%s_%03d.jpg".format(phase, index), jpeg.toRequestBody("image/jpeg".toMediaType()))
            .build()
        call(req("/sessions/$sid/photos").post(body).build())
    }

    suspend fun analyze(sid: String) = post("/sessions/$sid/analyze")

    suspend fun plan(sid: String, quality: String): List<Waypoint> =
        Waypoint.list(post("/sessions/$sid/plan", JSONObject().put("quality", quality)).getJSONArray("waypoints"))

    suspend fun reconstruct(sid: String) = post("/sessions/$sid/reconstruct", JSONObject().put("dense", true))

    suspend fun session(sid: String) = get("/sessions/$sid")
}
