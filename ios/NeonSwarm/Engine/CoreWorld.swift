// CoreWorld.swift — Swift ownership wrapper around the C simulation core.
// All gameplay lives in core/; this class only manages the handle lifetime and
// gives the rest of the app typed access.
import Foundation

final class CoreWorld {
    private(set) var handle: OpaquePointer
    private(set) var config: NeonConfig

    static func defaultConfig() -> NeonConfig {
        var c = NeonConfig()
        neon_config_default(&c)
        return c
    }

    init(config: NeonConfig = CoreWorld.defaultConfig()) {
        self.config = config
        var c = config
        guard let h = neon_world_create(&c) else { fatalError("neon_world_create failed") }
        handle = h
    }

    deinit { neon_world_destroy(handle) }

    func reset(config newConfig: NeonConfig? = nil) {
        if let n = newConfig { config = n }
        var c = config
        neon_world_reset(handle, &c)
    }

    @inline(__always) func step(_ input: NeonInput) { neon_world_step(handle, input) }

    var stats: NeonStats { neon_world_get_stats(handle) }
    var camera: NeonCamera { neon_world_get_camera(handle) }
    var instanceCapacity: Int { Int(neon_world_instance_capacity(handle)) }
    var stateHash: UInt64 { neon_world_state_hash(handle) }
    var eventHash: UInt64 { neon_world_event_hash(handle) }
    static var coreVersion: String { String(cString: neon_core_version()) }

    /// Writes render instances directly into `buffer` (typically a shared MTLBuffer).
    func fillInstances(into buffer: UnsafeMutablePointer<NeonInstance>, capacity: Int) -> Int {
        Int(neon_world_fill_instances(handle, buffer, UInt32(capacity)))
    }
}
