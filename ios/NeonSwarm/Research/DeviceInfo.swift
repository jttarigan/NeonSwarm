// DeviceInfo.swift — build/device metadata recorded with every run so results
// stay attributable (research-integrity requirement).
// Also records the queried frame-generation-related capabilities: highest Apple GPU family,
// MetalFX upscalers + frame interpolation (iOS 26 API), Neural Engine presence/cores (Core ML's count + the spec sheet's).
// Capability fields are nil → JSON null when the query itself is impossible on this platform. The device
// block has the same key set on iOS and Android: Android-only keys are written here as null.
import UIKit
import Metal
import CoreML
#if canImport(MetalFX)   // not in the iOS Simulator SDK
import MetalFX
#endif

struct DeviceInfo: Encodable {
    let modelIdentifier: String       // e.g. "iPhone13,2" (iPhone 12); simulator reports the simulated model
    let isSimulator: Bool
    let systemName: String
    let systemVersion: String
    let osBuild: String               // kern.osversion, e.g. "23G83"
    let metalDevice: String
    let metalGpuFamily: Int           // highest supported MTLGPUFamily.appleN; 0 if none
    let supportsFamilyApple7: Bool    // A14-class or newer (kept for existing result readers)
    let metalfxSpatialScaling: Bool?    // MTLFX*Descriptor.supportsDevice; nil where MetalFX cannot be queried (simulator)
    let metalfxTemporalScaling: Bool?
    let metalfxFrameInterpolation: Bool? // iOS 26 API; nil on older systems / simulator (not queried, not "unsupported")
    let neuralEngineAvailable: Bool
    let neuralEngineCores: Int        // Core ML's totalCoreCount; 0 when there is no Neural Engine (simulator)
    let neuralEngineCoresSpec: Int?   // Apple's spec-sheet count by model identifier; nil when not listed / simulator
    let screenScale: Double
    let screenPointsWidth: Double
    let screenPointsHeight: Double
    let maxRefreshHz: Int
    let processorCount: Int
    let physicalMemoryMB: Int
    let appVersion: String
    let appBuild: String
    let buildConfiguration: String
    let coreVersion: String

    /// Keys only Android can fill (tools read one schema; Android writes the Apple-only keys as null in turn).
    private static let androidOnlyKeys = ["device", "hardware", "socModel", "socManufacturer", "osFingerprint", "osIncremental",
                                          "securityPatch", "vulkanDevice", "supportedRefreshHz", "nnapiDevices", "nnapiAcceleratorAvailable"]
    private struct Key: CodingKey {
        let stringValue: String; var intValue: Int? { nil }
        init(_ s: String) { stringValue = s }
        init?(stringValue: String) { self.stringValue = stringValue }
        init?(intValue: Int) { nil }
    }
    func encode(to encoder: Encoder) throws {   // hand-written: nil capabilities and Android-only keys must appear as null
        var c = encoder.container(keyedBy: Key.self)
        try c.encode(modelIdentifier, forKey: Key("modelIdentifier")); try c.encode(isSimulator, forKey: Key("isSimulator"))
        try c.encode(systemName, forKey: Key("systemName")); try c.encode(systemVersion, forKey: Key("systemVersion"))
        try c.encode(osBuild, forKey: Key("osBuild")); try c.encode(metalDevice, forKey: Key("metalDevice"))
        try c.encode(metalGpuFamily, forKey: Key("metalGpuFamily")); try c.encode(supportsFamilyApple7, forKey: Key("supportsFamilyApple7"))
        try c.encode(metalfxSpatialScaling, forKey: Key("metalfxSpatialScaling")); try c.encode(metalfxTemporalScaling, forKey: Key("metalfxTemporalScaling"))
        try c.encode(metalfxFrameInterpolation, forKey: Key("metalfxFrameInterpolation"))
        try c.encode(neuralEngineAvailable, forKey: Key("neuralEngineAvailable")); try c.encode(neuralEngineCores, forKey: Key("neuralEngineCores"))
        try c.encode(neuralEngineCoresSpec, forKey: Key("neuralEngineCoresSpec"))
        try c.encode(screenScale, forKey: Key("screenScale")); try c.encode(screenPointsWidth, forKey: Key("screenPointsWidth"))
        try c.encode(screenPointsHeight, forKey: Key("screenPointsHeight")); try c.encode(maxRefreshHz, forKey: Key("maxRefreshHz"))
        try c.encode(processorCount, forKey: Key("processorCount")); try c.encode(physicalMemoryMB, forKey: Key("physicalMemoryMB"))
        try c.encode(appVersion, forKey: Key("appVersion")); try c.encode(appBuild, forKey: Key("appBuild"))
        try c.encode(buildConfiguration, forKey: Key("buildConfiguration")); try c.encode(coreVersion, forKey: Key("coreVersion"))
        for k in Self.androidOnlyKeys { try c.encodeNil(forKey: Key(k)) }
    }

    static func current(metal: MTLDevice) -> DeviceInfo {
        var sys = utsname(); uname(&sys)
        let machine = withUnsafePointer(to: &sys.machine) { $0.withMemoryRebound(to: CChar.self, capacity: 256) { String(cString: $0) } }
        let simModel = ProcessInfo.processInfo.environment["SIMULATOR_MODEL_IDENTIFIER"]
        let screen = UIScreen.main
        let bundle = Bundle.main
        #if DEBUG
        let buildConfig = "Debug"
        #else
        let buildConfig = "Release"
        #endif
        let fx = metalfxSupport(metal)
        var neuralEngine: MLNeuralEngineComputeDevice?
        for case .neuralEngine(let ne) in MLComputeDevice.allComputeDevices { neuralEngine = ne; break }
        return DeviceInfo(
            modelIdentifier: simModel ?? machine,
            isSimulator: simModel != nil,
            systemName: UIDevice.current.systemName,
            systemVersion: UIDevice.current.systemVersion,
            osBuild: sysctlString("kern.osversion"),
            metalDevice: metal.name,
            metalGpuFamily: highestAppleGpuFamily(metal),
            supportsFamilyApple7: metal.supportsFamily(.apple7),
            metalfxSpatialScaling: fx.spatial,
            metalfxTemporalScaling: fx.temporal,
            metalfxFrameInterpolation: fx.frameInterpolation,
            neuralEngineAvailable: neuralEngine != nil,
            neuralEngineCores: neuralEngine?.totalCoreCount ?? 0,
            neuralEngineCoresSpec: simModel != nil ? nil : specNeuralEngineCores[machine],
            screenScale: Double(screen.scale),
            screenPointsWidth: Double(screen.bounds.width),
            screenPointsHeight: Double(screen.bounds.height),
            maxRefreshHz: screen.maximumFramesPerSecond,
            processorCount: ProcessInfo.processInfo.processorCount,
            physicalMemoryMB: Int(ProcessInfo.processInfo.physicalMemory / 1_048_576),
            appVersion: bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?",
            appBuild: bundle.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?",
            buildConfiguration: buildConfig,
            coreVersion: CoreWorld.coreVersion)
    }

    /// Core ML's totalCoreCount is not the spec-sheet number: it reads 2 on the A19 Pro (iPhone18,2, 16 cores per
    /// Apple) and 16 on the A14. So the raw value is kept and the spec count recorded beside it, for the lineup's models.
    private static let specNeuralEngineCores: [String: Int] = [
        "iPhone13,2": 16,                                            // iPhone 12, A14
        "iPhone18,2": 16,                                            // iPhone 17 Pro Max, A19 Pro
        "iPad8,1": 8, "iPad8,2": 8, "iPad8,3": 8, "iPad8,4": 8,      // iPad Pro 11" 1st gen, A12X
        "iPad8,5": 8, "iPad8,6": 8, "iPad8,7": 8, "iPad8,8": 8,      // iPad Pro 12.9" 3rd gen, A12X
        "iPad14,1": 16, "iPad14,2": 16,                              // iPad mini 6, A15
    ]

    private static func sysctlString(_ name: String) -> String {
        var size = 0
        guard sysctlbyname(name, nil, &size, nil, 0) == 0, size > 0 else { return "" }
        var buf = [CChar](repeating: 0, count: size)
        guard sysctlbyname(name, &buf, &size, nil, 0) == 0 else { return "" }
        return String(cString: buf)
    }

    /// Highest MTLGPUFamily.appleN the device reports, checked from newest (apple10, iOS 26 SDK) to oldest.
    private static func highestAppleGpuFamily(_ device: MTLDevice) -> Int {
        let families: [(Int, MTLGPUFamily)] = [(10, .apple10), (9, .apple9), (8, .apple8), (7, .apple7), (6, .apple6),
                                                (5, .apple5), (4, .apple4), (3, .apple3), (2, .apple2), (1, .apple1)]
        return families.first { device.supportsFamily($0.1) }?.0 ?? 0
    }

    /// MetalFX support as reported by the descriptors' supportsDevice(_:). nil where the query is
    /// impossible: the module is absent from the simulator SDK, and frame interpolation is an iOS 26 API.
    private static func metalfxSupport(_ device: MTLDevice) -> (spatial: Bool?, temporal: Bool?, frameInterpolation: Bool?) {
        #if canImport(MetalFX)
        var frameInterpolation: Bool? = nil
        if #available(iOS 26.0, *) { frameInterpolation = MTLFXFrameInterpolatorDescriptor.supportsDevice(device) }
        return (MTLFXSpatialScalerDescriptor.supportsDevice(device), MTLFXTemporalScalerDescriptor.supportsDevice(device), frameInterpolation)
        #else
        return (nil, nil, nil)
        #endif
    }
}

/// Provenance of the binary that produced a result (summary.json "build"). Git facts reach the C++
/// core as -D macros that tools/ios_device_run.sh / ios_sim_run.sh pass to xcodebuild (empty when
/// built from the Xcode GUI); toolchain keys are what Xcode writes into every Info.plist; `core` is
/// the core's own compile-time report (compiler, optimisation, fp-contract canary, git).
struct BuildInfo: Encodable {
    let gitSha: String
    let gitBranch: String
    let gitDirty: Bool?
    let buildTimeUtc: String
    let buildType: String
    let xcode: String
    let xcodeBuild: String
    let sdk: String
    let compiler: String
    let core: [String: AnyCodableValue]

    static func current(buildConfiguration: String) -> BuildInfo {
        let info = Bundle.main.infoDictionary ?? [:]
        func str(_ k: String) -> String { info[k] as? String ?? "" }
        var core: [String: AnyCodableValue] = [:]
        var coreObj: [String: Any] = [:]
        if let data = String(cString: neon_core_build_info()).data(using: .utf8),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            coreObj = obj
            for (k, v) in obj { core[k] = AnyCodableValue(v) }
        }
        return BuildInfo(gitSha: coreObj["gitSha"] as? String ?? "", gitBranch: coreObj["gitBranch"] as? String ?? "",
                         gitDirty: coreObj["gitDirty"] as? Bool,
                         buildTimeUtc: coreObj["buildTimeUtc"] as? String ?? "", buildType: buildConfiguration,
                         xcode: str("DTXcode"), xcodeBuild: str("DTXcodeBuild"), sdk: str("DTSDKName"),
                         compiler: str("DTCompiler"), core: core)
    }
}

/// Platform state sampled at job start/end (summary.json "stateStart"/"stateEnd"; same keys as Android).
struct RunState: Encodable {
    let batteryState: String          // unplugged | charging | full | unknown
    let lowPowerMode: Bool
    let brightness: Double            // UIScreen.main.brightness 0…1
    let brightnessAuto: Bool?         // not readable on iOS
    let refreshHz: Int                // UIScreen.maximumFramesPerSecond
    let thermalState: Int

    enum CodingKeys: String, CodingKey { case batteryState, lowPowerMode, brightness, brightnessAuto, refreshHz, thermalState }
    func encode(to encoder: Encoder) throws {   // brightnessAuto must be written as null (Android parity), not dropped
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(batteryState, forKey: .batteryState); try c.encode(lowPowerMode, forKey: .lowPowerMode)
        try c.encode(brightness, forKey: .brightness); try c.encode(brightnessAuto, forKey: .brightnessAuto)
        try c.encode(refreshHz, forKey: .refreshHz); try c.encode(thermalState, forKey: .thermalState)
    }

    static func current() -> RunState {
        UIDevice.current.isBatteryMonitoringEnabled = true
        let bs: String
        switch UIDevice.current.batteryState {
        case .unplugged: bs = "unplugged"
        case .charging: bs = "charging"
        case .full: bs = "full"
        default: bs = "unknown"
        }
        return RunState(batteryState: bs, lowPowerMode: ProcessInfo.processInfo.isLowPowerModeEnabled,
                        brightness: Double(UIScreen.main.brightness), brightnessAuto: nil,
                        refreshHz: UIScreen.main.maximumFramesPerSecond, thermalState: Int(ProcessInfo.processInfo.thermalState.rawValue))
    }
}

/// Minimal JSON value box so the core's build-info object round-trips into the summary verbatim.
struct AnyCodableValue: Encodable {
    let value: Any
    init(_ v: Any) { value = v }
    func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch value {
        case let b as Bool: try c.encode(b)
        case let i as Int: try c.encode(i)
        case let d as Double: try c.encode(d)
        case let s as String: try c.encode(s)
        default: try c.encodeNil()
        }
    }
}

enum ProcessMetrics {
    /// Resident footprint in MB (the number Xcode's memory gauge shows). -1 if the call fails.
    static func memoryFootprintMB() -> Float {
        var info = task_vm_info_data_t()
        var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
        let kr = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
                task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
            }
        }
        return kr == KERN_SUCCESS ? Float(info.phys_footprint) / 1_048_576 : -1
    }

    static func thermalState() -> Int32 { Int32(ProcessInfo.processInfo.thermalState.rawValue) }

    /// Battery level 0…1, or nil when unavailable (simulator, monitoring disabled).
    static func batteryLevel() -> Float? {
        UIDevice.current.isBatteryMonitoringEnabled = true
        let l = UIDevice.current.batteryLevel
        return l >= 0 ? l : nil
    }
}
