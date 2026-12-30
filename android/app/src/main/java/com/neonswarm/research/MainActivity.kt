package com.neonswarm.research

import android.app.ActivityManager
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Color
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.view.MotionEvent
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import kotlin.system.exitProcess

/**
 * Hosts the Vulkan surface and forwards input/lifecycle to the native engine.
 * Research Mode: `adb shell am start -n com.neonswarm.research/.MainActivity
 *   --es benchmark S2P2,S0P0 --ez exitWhenDone true`
 * Results land in /sdcard/Android/data/com.neonswarm.research/files/NeonSwarmResults/.
 */
class MainActivity : AppCompatActivity(), SurfaceHolder.Callback {
    private lateinit var surfaceView: SurfaceView
    private lateinit var hud: TextView
    private val handler = Handler(Looper.getMainLooper())
    private val joystick = TouchJoystick()
    private var lastBatteryState: String? = null
    private var lastPowerSave: Boolean? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        WindowCompat.setDecorFitsSystemWindows(window, false)

        val root = FrameLayout(this)
        surfaceView = SurfaceView(this).also { it.holder.addCallback(this); root.addView(it) }
        hud = TextView(this).apply {
            setTextColor(Color.argb(217, 255, 255, 255)); textSize = 11f
            typeface = android.graphics.Typeface.MONOSPACE
            setPadding(24, 16, 0, 0)
        }
        root.addView(hud)
        setContentView(root)

        val names = intent.getStringExtra("benchmark")?.split(",")?.map { it.trim() }?.filter { it.isNotEmpty() } ?: emptyList()
        val jsons = names.map { name ->
            val stem = if (name.startsWith("bench-")) name else "bench-$name"
            runCatching { assets.open("$stem.json").bufferedReader().readText() }.getOrElse { "{\"__missing__\":\"$stem\"}" }
        }
        val resultsRoot = File(getExternalFilesDir(null) ?: filesDir, "NeonSwarmResults").apply { mkdirs() }
        // Pin the display refresh rate to the suite's presentRateHz: 120 Hz panels
        // otherwise keep running at 120 regardless of ANativeWindow_setFrameRate.
        // All jobs of one suite must share presentRateHz (documented in configs/README.md).
        jsons.firstOrNull()?.let { pinRefreshRate(runCatching { JSONObject(it).optInt("presentRateHz", 60) }.getOrDefault(60)) }
        // The HUD is UI work inside the measured frame loop: off by default in Research Mode (--ez hud true to keep it).
        val hudEnabled = intent.getBooleanExtra("hud", names.isEmpty())
        if (!hudEnabled) hud.visibility = View.GONE
        NativeBridge.nativeInit(resultsRoot.absolutePath, deviceInfoJson(), buildInfoJson(), names.toTypedArray(), jsons.toTypedArray(),
            intent.getBooleanExtra("exitWhenDone", false), intent.getBooleanExtra("npuProbe", false), hudEnabled)
        // `--es fgAblation copies`: run the NNAPI hand-off without the NPU compute (energy attribution).
        NativeBridge.nativeSetFgAblation(if (intent.getStringExtra("fgAblation") == "copies") 1 else 0)
        // `--es fgPreference lowpower|fast|sustained --ez fgBurst false`: NNAPI execution preference ablation (energy).
        NativeBridge.nativeSetFgPreference(when (intent.getStringExtra("fgPreference")) { "lowpower" -> 0; "fast" -> 1; else -> 2 },
            intent.getBooleanExtra("fgBurst", true))
        // `--es fgDevice <substring>`: pin the NNAPI device by name (e.g. qti-default, qti-gpu) — explicit comparisons only;
        // by default only non-router accelerators are used (frame_interpolator.h).
        NativeBridge.nativeSetFgDevice(intent.getStringExtra("fgDevice") ?: "")
        // `--ez fgProfile true` (diagnostic): per-pass GPU spans of FUSION frames → frameGenBackend.gpuProfileMs (iOS -fgProfile 1).
        NativeBridge.nativeSetFgProfile(intent.getBooleanExtra("fgProfile", false))
        // `--ez vkValidation true` (correctness only, never for timing/energy): VK_LAYER_KHRONOS_validation → logcat "VVL".
        NativeBridge.nativeSetVkValidation(intent.getBooleanExtra("vkValidation", false))
        // frameGenModel FUSION: the trained interpolator deployed to models/fg (tools/deploy_fg_model.sh), shipped as assets fg/.
        runCatching {
            val manifest = assets.open("fg/fusion_core.json").bufferedReader().readText()
            val weights = assets.open("fg/fusion_core.bin").use { it.readBytes() }
            val source = runCatching { JSONObject(assets.open("fg/fusion_core_source.json").bufferedReader().readText()).toString() }.getOrDefault("")
            NativeBridge.nativeSetFgModel(manifest, weights, source)
        }.onFailure { android.util.Log.i("NeonSwarm", "no frame-generation model in assets fg/: $it") }
        // `--ei fgDumpFrom <tick> --ei fgDumpCount <n>`: FUSION verification dump (training/nsfg/verify_runtime.py).
        NativeBridge.nativeSetFgDump(intent.getIntExtra("fgDumpFrom", 0), intent.getIntExtra("fgDumpCount", 0))
        // `--ez fgLatencySweep true`: time the candidate fusion cores pushed to <external files>/fg_sweep before the suite
        // (tools/android_fg_sweep.sh; training/nsfg/cost_sweep.py writes them).
        if (intent.getBooleanExtra("fgLatencySweep", false))
            NativeBridge.nativeSetFgSweep(File(getExternalFilesDir(null) ?: filesDir, "fg_sweep").absolutePath)

        handler.post(object : Runnable {
            override fun run() {
                if (hudEnabled) hud.text = NativeBridge.nativeHudText()
                if (NativeBridge.nativeShouldExit()) { finishAndRemoveTask(); exitProcess(0) }
                handler.postDelayed(this, 100)
            }
        })
        handler.post(object : Runnable {
            override fun run() { pushPlatformState(); handler.postDelayed(this, 250) }
        })
    }

    private fun pinRefreshRate(hz: Int) {
        val display = if (Build.VERSION.SDK_INT >= 30) display else @Suppress("DEPRECATION") windowManager.defaultDisplay
        val mode = display?.supportedModes?.filter { kotlin.math.abs(it.refreshRate - hz) < 0.5f }
            ?.minByOrNull { kotlin.math.abs(it.physicalWidth - (display.mode?.physicalWidth ?: 0)) }
        val lp = window.attributes
        if (mode != null) lp.preferredDisplayModeId = mode.modeId else lp.preferredRefreshRate = hz.toFloat()
        window.attributes = lp
        android.util.Log.i("NeonSwarm", "refresh rate request ${hz}Hz → mode ${mode?.modeId ?: "none"} (${mode?.refreshRate ?: 0f})")
    }

    /** Whole-device power telemetry from public APIs: instantaneous battery current
     *  (BatteryManager, µA; sign convention is OEM-specific), voltage and battery
     *  temperature (sticky ACTION_BATTERY_CHANGED), and PowerManager thermal headroom. */
    private fun pushPlatformState() {
        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        val bm = getSystemService(Context.BATTERY_SERVICE) as BatteryManager
        val level = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
        val currentUa = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW)
        val currentMa = if (currentUa == Int.MIN_VALUE) -1f else currentUa / 1000f
        val sticky = registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val voltageMv = sticky?.getIntExtra(BatteryManager.EXTRA_VOLTAGE, -1)?.toFloat() ?: -1f
        val tempC = sticky?.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, -10000)?.let { if (it == -10000) -1000f else it / 10f } ?: -1000f
        val headroom = runCatching { pm.getThermalHeadroom(0) }.getOrDefault(Float.NaN).let { if (it.isNaN()) -1f else it }
        NativeBridge.nativeSetPlatformState(pm.currentThermalStatus, if (level in 0..100) level / 100f else -1f,
            currentMa, voltageMv, tempC, headroom)
        NativeBridge.nativeSetRunState(runStateJson(pm, sticky))
        // A charger or battery-saver change mid-job shifts power and clocks: flag it (summary.json "interruptions").
        val bs = batteryState(sticky); val ps = pm.isPowerSaveMode
        if (lastBatteryState != null && lastBatteryState != bs) NativeBridge.nativeNoteInterruption("batteryStateChanged")
        if (lastPowerSave != null && lastPowerSave != ps) NativeBridge.nativeNoteInterruption("lowPowerModeChanged")
        lastBatteryState = bs; lastPowerSave = ps
    }

    private fun batteryState(sticky: Intent?): String {
        val plugged = sticky?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0
        val status = sticky?.getIntExtra(BatteryManager.EXTRA_STATUS, BatteryManager.BATTERY_STATUS_UNKNOWN) ?: BatteryManager.BATTERY_STATUS_UNKNOWN
        return when {
            status == BatteryManager.BATTERY_STATUS_FULL -> "full"
            plugged != 0 || status == BatteryManager.BATTERY_STATUS_CHARGING -> "charging"
            status == BatteryManager.BATTERY_STATUS_UNKNOWN -> "unknown"
            else -> "unplugged"
        }
    }

    /** Per-job platform state (same keys as iOS): sampled by the runtime at job start and end. */
    private fun runStateJson(pm: PowerManager, sticky: Intent?): String {
        val batteryState = batteryState(sticky)
        val display = if (Build.VERSION.SDK_INT >= 30) display else @Suppress("DEPRECATION") windowManager.defaultDisplay
        val brightnessRaw = runCatching { android.provider.Settings.System.getInt(contentResolver, android.provider.Settings.System.SCREEN_BRIGHTNESS) }.getOrDefault(-1)
        val brightnessAuto = runCatching { android.provider.Settings.System.getInt(contentResolver, android.provider.Settings.System.SCREEN_BRIGHTNESS_MODE) }.getOrDefault(-1)
        val o = JSONObject()
        o.put("batteryState", batteryState)
        o.put("lowPowerMode", pm.isPowerSaveMode)
        o.put("brightness", if (brightnessRaw >= 0) (brightnessRaw / 255f).coerceAtMost(1f) else JSONObject.NULL)   // Settings.System.SCREEN_BRIGHTNESS / 255
        o.put("brightnessAuto", if (brightnessAuto >= 0) brightnessAuto == 1 else JSONObject.NULL)
        o.put("refreshHz", display?.mode?.refreshRate?.let { Math.round(it) } ?: JSONObject.NULL)   // the active display mode, not the launch value
        o.put("thermalState", pm.currentThermalStatus)
        return o.toString()
    }

    /** Build provenance for summary.json "build" (the native side appends the core library's compile facts). */
    private fun buildInfoJson(): String = JSONObject().apply {
        put("gitSha", BuildConfig.GIT_SHA); put("gitBranch", BuildConfig.GIT_BRANCH); put("gitDirty", BuildConfig.GIT_DIRTY)
        put("buildTimeUtc", BuildConfig.BUILD_TIME_UTC); put("buildType", if (BuildConfig.DEBUG) "debug" else "release")
        put("ndkVersion", BuildConfig.NDK_VERSION); put("cppFlags", BuildConfig.CPP_FLAGS)
        put("vkValidationBundled", BuildConfig.VK_VALIDATION_BUNDLED)   // -PvkValidation APK: correctness runs only
        put("compileSdk", Build.VERSION.SDK_INT.let { 35 }); put("targetSdk", applicationInfo.targetSdkVersion)
    }.toString()

    private fun deviceInfoJson(): String {
        val am = getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        val mem = ActivityManager.MemoryInfo().also { am.getMemoryInfo(it) }
        val display = if (Build.VERSION.SDK_INT >= 30) display else @Suppress("DEPRECATION") windowManager.defaultDisplay
        val o = JSONObject()
        o.put("modelIdentifier", "${Build.MANUFACTURER} ${Build.MODEL}")
        o.put("device", Build.DEVICE); o.put("hardware", Build.HARDWARE)
        o.put("socModel", if (Build.VERSION.SDK_INT >= 31) Build.SOC_MODEL else JSONObject.NULL)
        o.put("socManufacturer", if (Build.VERSION.SDK_INT >= 31) Build.SOC_MANUFACTURER else JSONObject.NULL)
        o.put("isSimulator", Build.FINGERPRINT.contains("generic") || Build.MODEL.contains("Emulator"))
        o.put("systemName", "Android"); o.put("systemVersion", "${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})")
        o.put("osBuild", Build.DISPLAY); o.put("osFingerprint", Build.FINGERPRINT); o.put("osIncremental", Build.VERSION.INCREMENTAL)
        o.put("securityPatch", Build.VERSION.SECURITY_PATCH)
        o.put("metalDevice", JSONObject.NULL); o.put("vulkanDevice", NativeBridge.nativeGpuName())
        o.put("maxRefreshHz", display?.refreshRate?.toInt() ?: 0)
        o.put("supportedRefreshHz", display?.supportedModes?.map { it.refreshRate.toInt() }?.distinct()?.sorted() ?: emptyList<Int>())
        o.put("processorCount", Runtime.getRuntime().availableProcessors())
        o.put("physicalMemoryMB", (mem.totalMem / 1_048_576L).toInt())
        o.put("appVersion", BuildConfig.VERSION_NAME); o.put("appBuild", BuildConfig.VERSION_CODE.toString())
        o.put("buildConfiguration", if (BuildConfig.DEBUG) "Debug" else "Release")
        o.put("coreVersion", NativeBridge.nativeCoreVersion())
        val dm = resources.displayMetrics
        o.put("screenScale", dm.density.toDouble())                      // px per dp, the analogue of UIScreen.scale
        o.put("screenPointsWidth", (dm.widthPixels / dm.density).toDouble()); o.put("screenPointsHeight", (dm.heightPixels / dm.density).toDouble())
        // NNAPI facts = the analogue of iOS's neuralEngine*: what the phone exposes, not what a job used (that is frameGenBackend).
        val nnapi = runCatching { JSONArray(NativeBridge.nativeNnapiDevicesJson()) }.getOrDefault(JSONArray())
        o.put("nnapiDevices", nnapi)
        o.put("nnapiAcceleratorAvailable", (0 until nnapi.length()).any { nnapi.getJSONObject(it).optString("type") == "ACCELERATOR" })
        // Apple-only capability keys, written as null so every platform's device block has the same key set.
        for (k in listOf("metalGpuFamily", "supportsFamilyApple7", "metalfxSpatialScaling", "metalfxTemporalScaling",
                         "metalfxFrameInterpolation", "neuralEngineAvailable", "neuralEngineCores",
                         "neuralEngineCoresSpec")) o.put(k, JSONObject.NULL)
        return o.toString()
    }

    // MARK: Surface

    override fun surfaceCreated(holder: SurfaceHolder) {}
    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {
        NativeBridge.nativeNoteInterruption("surfaceBound")   // ignored before the first job starts; a rebind mid-job is an interruption
        NativeBridge.nativeSurfaceChanged(holder.surface, width, height)
    }
    override fun surfaceDestroyed(holder: SurfaceHolder) { NativeBridge.nativeNoteInterruption("surfaceLost"); NativeBridge.nativeSurfaceDestroyed() }

    override fun onResume() {
        super.onResume()
        WindowInsetsControllerCompat(window, window.decorView).apply {
            hide(WindowInsetsCompat.Type.systemBars())
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
        NativeBridge.nativeNoteInterruption("active")
        NativeBridge.nativeSetPaused(false)
    }
    override fun onPause() { NativeBridge.nativeNoteInterruption("inactive"); NativeBridge.nativeSetPaused(true); super.onPause() }
    override fun onStop() { NativeBridge.nativeNoteInterruption("background"); super.onStop() }
    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        // RUNNING_LOW and worse while we are in the foreground = the closest analogue of iOS's memory warning.
        @Suppress("DEPRECATION")
        if (level in TRIM_MEMORY_RUNNING_LOW..TRIM_MEMORY_RUNNING_CRITICAL) NativeBridge.nativeNoteInterruption("memoryWarning")
    }

    // MARK: Touch → floating joystick (same behaviour as the iOS InputController)

    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN, MotionEvent.ACTION_POINTER_DOWN -> {
                if (event.pointerCount >= 3) { NativeBridge.nativeToggleAutopilot(); return true }
                if (event.actionMasked == MotionEvent.ACTION_DOWN) { NativeBridge.nativeTap(); joystick.begin(event.getPointerId(0), event.x, event.y) }
            }
            MotionEvent.ACTION_MOVE -> joystick.move(event)
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> joystick.end()
            MotionEvent.ACTION_POINTER_UP -> if (event.getPointerId(event.actionIndex) == joystick.pointerId) joystick.end()
        }
        NativeBridge.nativeSetInput(joystick.x, joystick.y)
        return true
    }
}

class TouchJoystick(private val radiusPx: Float = 180f, private val deadZone: Float = 0.08f) {
    var pointerId = -1; private set
    private var ax = 0f; private var ay = 0f
    var x = 0f; private set
    var y = 0f; private set

    fun begin(id: Int, px: Float, py: Float) { pointerId = id; ax = px; ay = py; x = 0f; y = 0f }
    fun move(e: MotionEvent) {
        val i = e.findPointerIndex(pointerId); if (i < 0) return
        var dx = (e.getX(i) - ax) / radiusPx; var dy = -(e.getY(i) - ay) / radiusPx   // screen y down → world y up
        val len = kotlin.math.hypot(dx, dy)
        if (len > 1f) { dx /= len; dy /= len }
        if (len < deadZone) { dx = 0f; dy = 0f }
        x = dx; y = dy
    }
    fun end() { pointerId = -1; x = 0f; y = 0f }
}
