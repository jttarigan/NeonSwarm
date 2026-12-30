// BenchmarkConfig.swift — loads `configs/bench-*.json` (bundled as resources)
// through the core's parser so the app and the host runner accept exactly the
// same files. Launch with `-benchmark S2P2` to select one (read via UserDefaults,
// which mirrors `-key value` launch arguments).
import Foundation

enum BenchmarkLoader {
    enum LoadError: Error, CustomStringConvertible {
        case notFound(String)
        case parse(String)
        var description: String {
            switch self {
            case .notFound(let n): return "benchmark config not found: \(n).json"
            case .parse(let m): return "benchmark config error: \(m)"
            }
        }
    }

    static func requestedName() -> String? {
        guard let v = UserDefaults.standard.string(forKey: "benchmark"), !v.isEmpty else { return nil }
        return v
    }

    static func load(name: String) throws -> NeonBenchmarkConfig {
        let stem = name.hasPrefix("bench-") ? name : "bench-\(name)"
        // Documents/configs/<stem>.json wins over the bundle: generated configs (tools/make_dataset.py) reach the
        // app by file copy instead of a rebuild. The job's config.json records what actually ran either way.
        let pushed = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("configs", isDirectory: true).appendingPathComponent("\(stem).json")
        guard let url = FileManager.default.fileExists(atPath: pushed.path) ? pushed : Bundle.main.url(forResource: stem, withExtension: "json")
        else { throw LoadError.notFound(stem) }
        let text = try String(contentsOf: url, encoding: .utf8)
        return try parse(text)
    }

    static func parse(_ json: String) throws -> NeonBenchmarkConfig {
        var cfg = NeonBenchmarkConfig()
        var err = [CChar](repeating: 0, count: 256)
        let rc = json.withCString { neon_benchmark_config_from_json($0, &cfg, &err, UInt32(err.count)) }
        guard rc == 0 else { throw LoadError.parse(String(cString: err)) }
        return cfg
    }

    static func defaults() -> NeonBenchmarkConfig {
        var c = NeonBenchmarkConfig()
        neon_benchmark_config_default(&c)
        return c
    }

    static func toJSON(_ cfg: NeonBenchmarkConfig) -> String {
        var c = cfg
        let needed = neon_benchmark_config_to_json(&c, nil, 0)
        var buf = [CChar](repeating: 0, count: Int(needed) + 1)
        _ = neon_benchmark_config_to_json(&c, &buf, UInt32(buf.count))
        return String(cString: buf)
    }

    static func presetName(field: String, value: UInt32) -> String {
        for i in 0..<neon_field_count() where String(cString: neon_field_name(i)) == field {
            if let n = neon_field_enum_name(i, value) { return String(cString: n) }
        }
        return "-"
    }
}

extension NeonBenchmarkConfig {
    var testIdString: String {
        withUnsafePointer(to: testId) { $0.withMemoryRebound(to: CChar.self, capacity: 64) { String(cString: $0) } }
    }
}
