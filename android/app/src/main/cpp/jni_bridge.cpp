// jni_bridge.cpp — JNI entry points for com.neonswarm.research.NativeBridge.
#include <jni.h>
#include <android/native_window_jni.h>
#include <memory>
#include <string>
#include <vector>
#include "engine.h"
#include "npu_probe.h"

namespace {
std::unique_ptr<Engine> g_engine;
std::string jstr(JNIEnv* env, jstring s) {
    if (!s) return "";
    const char* c = env->GetStringUTFChars(s, nullptr); std::string r = c ? c : ""; env->ReleaseStringUTFChars(s, c); return r;
}
}

extern "C" {

JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeInit(JNIEnv* env, jclass, jstring resultsRoot, jstring deviceInfo, jstring buildInfo,
                                                                          jobjectArray names, jobjectArray jsons, jboolean exitWhenDone, jboolean npuProbe, jboolean hudEnabled) {
    std::vector<Engine::JobSpec> jobs;
    jsize n = names ? env->GetArrayLength(names) : 0;
    for (jsize i = 0; i < n; ++i) {
        auto name = (jstring)env->GetObjectArrayElement(names, i);
        auto json = (jstring)env->GetObjectArrayElement(jsons, i);
        jobs.push_back({jstr(env, name), jstr(env, json)});
        env->DeleteLocalRef(name); env->DeleteLocalRef(json);
    }
    g_engine = std::make_unique<Engine>(jstr(env, resultsRoot), jstr(env, deviceInfo), jstr(env, buildInfo), jobs, exitWhenDone == JNI_TRUE, hudEnabled == JNI_TRUE);
    if (npuProbe == JNI_TRUE) g_engine->startNpuProbe();
}

JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeSurfaceChanged(JNIEnv* env, jclass, jobject surface, jint, jint) {
    if (g_engine) g_engine->setWindow(ANativeWindow_fromSurface(env, surface));
}
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeSurfaceDestroyed(JNIEnv*, jclass) { if (g_engine) g_engine->setWindow(nullptr); }
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeSetPaused(JNIEnv*, jclass, jboolean p) { if (g_engine) g_engine->setPaused(p == JNI_TRUE); }
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeSetInput(JNIEnv*, jclass, jfloat x, jfloat y) { if (g_engine) g_engine->setInput(x, y); }
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeSetPlatformState(JNIEnv*, jclass, jint thermal, jfloat battery, jfloat currentMa, jfloat voltageMv, jfloat tempC, jfloat headroom) {
    if (g_engine) g_engine->setPlatformState(thermal, battery, currentMa, voltageMv, tempC, headroom);
}
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeSetFgPreference(JNIEnv*, jclass, jint p, jboolean burst) { if (g_engine) g_engine->setFgPreference(p, burst == JNI_TRUE); }
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeSetFgDevice(JNIEnv* env, jclass, jstring pin) {
    if (!g_engine) return;
    const char* s = pin ? env->GetStringUTFChars(pin, nullptr) : nullptr;
    g_engine->setFgDevice(s ? s : "");
    if (s) env->ReleaseStringUTFChars(pin, s);
}
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeSetFgAblation(JNIEnv*, jclass, jint a) { if (g_engine) g_engine->setFgAblation(a); }
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeSetFgProfile(JNIEnv*, jclass, jboolean on) { if (g_engine) g_engine->setFgProfile(on == JNI_TRUE); }
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeSetVkValidation(JNIEnv*, jclass, jboolean on) { if (g_engine) g_engine->setVkValidation(on == JNI_TRUE); }
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeSetFgSweep(JNIEnv* env, jclass, jstring dir) { if (g_engine) g_engine->setFgSweep(jstr(env, dir)); }
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeSetFgDump(JNIEnv*, jclass, jint fromTick, jint count) { if (g_engine) g_engine->setFgDump(fromTick, count); }
JNIEXPORT jboolean JNICALL Java_com_neonswarm_research_NativeBridge_nativeSetFgModel(JNIEnv* env, jclass, jstring manifest, jbyteArray weights, jstring source) {
    if (!g_engine || !weights) return JNI_FALSE;
    std::vector<uint8_t> w(size_t(env->GetArrayLength(weights)));
    env->GetByteArrayRegion(weights, 0, jsize(w.size()), reinterpret_cast<jbyte*>(w.data()));
    return g_engine->setFgModel(jstr(env, manifest), w, jstr(env, source)) ? JNI_TRUE : JNI_FALSE;
}
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeSetRunState(JNIEnv* env, jclass, jstring json) { if (g_engine) g_engine->setRunStateJson(jstr(env, json)); }
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeNoteInterruption(JNIEnv* env, jclass, jstring kind) { if (g_engine) g_engine->noteInterruption(jstr(env, kind)); }
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeTap(JNIEnv*, jclass) { if (g_engine) g_engine->tap(); }
JNIEXPORT void JNICALL Java_com_neonswarm_research_NativeBridge_nativeToggleAutopilot(JNIEnv*, jclass) { if (g_engine) g_engine->toggleAutopilot(); }
JNIEXPORT jstring JNICALL Java_com_neonswarm_research_NativeBridge_nativeHudText(JNIEnv* env, jclass) { return env->NewStringUTF(g_engine ? g_engine->hudText().c_str() : ""); }
JNIEXPORT jboolean JNICALL Java_com_neonswarm_research_NativeBridge_nativeShouldExit(JNIEnv*, jclass) { return (g_engine && g_engine->shouldExit()) ? JNI_TRUE : JNI_FALSE; }
JNIEXPORT jstring JNICALL Java_com_neonswarm_research_NativeBridge_nativeGpuName(JNIEnv* env, jclass) { return env->NewStringUTF(VkRenderer::probeGpuName().c_str()); }
JNIEXPORT jstring JNICALL Java_com_neonswarm_research_NativeBridge_nativeNnapiDevicesJson(JNIEnv* env, jclass) { return env->NewStringUTF(nnapiDevicesJson().c_str()); }
JNIEXPORT jstring JNICALL Java_com_neonswarm_research_NativeBridge_nativeCoreVersion(JNIEnv* env, jclass) { return env->NewStringUTF(neon_core_version()); }

} // extern "C"
