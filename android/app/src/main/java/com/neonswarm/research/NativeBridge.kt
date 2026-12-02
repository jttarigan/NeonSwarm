package com.neonswarm.research

import android.view.Surface

/** JNI surface to the native engine (core + shared runtime + Vulkan renderer). */
object NativeBridge {
    init { System.loadLibrary("neonswarm") }

    external fun nativeInit(resultsRoot: String, deviceInfoJson: String, buildInfoJson: String,
                            jobNames: Array<String>, jobJsons: Array<String>, exitWhenDone: Boolean, npuProbe: Boolean, hudEnabled: Boolean)
    /** Per-job platform state as a JSON object (same keys as iOS): batteryState, lowPowerMode, brightness, refreshHz, thermalState. */
    external fun nativeSetRunState(json: String)
    /** Research ablation for energy attribution: 0 = full frame generation, 1 = hand-off only (NPU compute skipped). */
    external fun nativeSetFgAblation(ablation: Int)
    /** Diagnostic: timestamp each FUSION pass (scene, prep, pack, compose, present) → frameGenBackend.gpuProfileMs. */
    external fun nativeSetFgProfile(on: Boolean)
    /** `--ez vkValidation true`: Khronos validation layer (needs a -PvkValidation APK); applied when the surface binds. */
    external fun nativeSetVkValidation(on: Boolean)
    /** NNAPI execution preference for the frame generator: 0 LOW_POWER, 1 FAST_SINGLE_ANSWER, 2 SUSTAINED_SPEED; burst on/off. */
    external fun nativeSetFgPreference(preference: Int, burst: Boolean)
    /** `--es fgDevice <substring>`: pin the NNAPI frame-generation device by name (empty = default policy). */
    external fun nativeSetFgDevice(pin: String)
    /** Trained frame interpolator for frameGenModel FUSION: models/fg/fusion_core.json + .bin (+ fusion_core_source.json provenance). */
    external fun nativeSetFgModel(manifestJson: String, weights: ByteArray, sourceJson: String): Boolean
    /** FUSION verification dump (debug): `count` generated frames from simulation tick `fromTick` on → <job>/fgdump. */
    external fun nativeSetFgDump(fromTick: Int, count: Int)
    external fun nativeSetFgSweep(dir: String)
    external fun nativeSurfaceChanged(surface: Surface, width: Int, height: Int)
    external fun nativeSurfaceDestroyed()
    external fun nativeSetPaused(paused: Boolean)
    external fun nativeSetInput(x: Float, y: Float)
    external fun nativeSetPlatformState(thermalStatus: Int, batteryLevel: Float, currentMa: Float, voltageMv: Float,
                                        batteryTempC: Float, thermalHeadroom: Float)
    /** A lifecycle event that can disturb the running job → summary.json "interruptions" (same kinds as iOS). */
    external fun nativeNoteInterruption(kind: String)
    /** NNAPI devices as a JSON array [{name,type,version,featureLevel}] (enumeration only). */
    external fun nativeNnapiDevicesJson(): String
    external fun nativeCoreVersion(): String
    external fun nativeTap()
    external fun nativeToggleAutopilot()
    external fun nativeHudText(): String
    external fun nativeShouldExit(): Boolean
    external fun nativeGpuName(): String
}
