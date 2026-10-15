package com.threedme.scanner

import android.content.Context

/** Settings the user types once (stored on the phone). */
data class AppSettings(
    val serverUrl: String = "http://192.168.1.10:8000",
    val apiKey: String = "",
    val armAddress: String = "footscanner.local:23",
    val quality: String = "standard",
    val settleMs: Int = 400,
    val lockFocus: Boolean = false,
    val startDelayS: Int = 15,   // countdown after Start, to mount the phone screen-down
    val ultraWide: Boolean = true, // 0.5x ultra-wide lens (sees more of the foot up close)
)

class Prefs(context: Context) {
    private val sp = context.getSharedPreferences("3dme", Context.MODE_PRIVATE)

    fun load() = AppSettings(
        serverUrl = sp.getString("server", null) ?: AppSettings().serverUrl,
        apiKey = sp.getString("key", "") ?: "",
        armAddress = sp.getString("arm", null) ?: AppSettings().armAddress,
        quality = sp.getString("quality", null) ?: AppSettings().quality,
        settleMs = sp.getInt("settle", AppSettings().settleMs),
        lockFocus = sp.getBoolean("lockFocus", false),
        startDelayS = sp.getInt("startDelay", AppSettings().startDelayS),
        ultraWide = sp.getBoolean("ultraWide", AppSettings().ultraWide),
    )

    fun save(s: AppSettings) = sp.edit()
        .putString("server", s.serverUrl).putString("key", s.apiKey).putString("arm", s.armAddress)
        .putString("quality", s.quality).putInt("settle", s.settleMs).putBoolean("lockFocus", s.lockFocus)
        .putInt("startDelay", s.startDelayS)
        .putBoolean("ultraWide", s.ultraWide)
        .apply()
}
