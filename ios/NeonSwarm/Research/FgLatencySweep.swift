// FgLatencySweep.swift — `-fgLatencySweep 1`: times every candidate fusion core in Documents/fg_sweep (written by
// training/nsfg/cost_sweep.py, pushed by tools/ios_fg_sweep.sh) on this device's compute units, BEFORE any of them is
// trained: latency does not depend on the weights. Each core runs with the app's own IOSurface-backed fp16 tensors
// (FrameGenerator.makeTensor), so the numbers are what the FUSION path would see minus the GPU passes. Runs on a
// background queue while the view is paused (nothing else on the GPU/ANE); writes fg_sweep.json into the run folder.
import Foundation
import CoreML
import Metal
import QuartzCore

enum FgLatencySweep {
    static let units: [(MLComputeUnits, String)] = [(.cpuAndNeuralEngine, "cpuAndNeuralEngine"), (.all, "all"), (.cpuAndGPU, "cpuAndGPU")]

    static func run(device: MTLDevice, deviceInfo: DeviceInfo, outDir: URL, iterations: Int = 100, completion: @escaping () -> Void) {
        DispatchQueue.global(qos: .userInitiated).async {
            let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("fg_sweep", isDirectory: true)
            let models = ((try? FileManager.default.contentsOfDirectory(at: docs, includingPropertiesForKeys: nil)) ?? [])
                .filter { $0.pathExtension == "mlmodelc" }.sorted { $0.lastPathComponent < $1.lastPathComponent }
            print("NeonSwarm FG sweep: \(models.count) cores in \(docs.path), \(iterations) predictions per compute-unit setting")
            let thermalStart = ProcessInfo.processInfo.thermalState.rawValue
            var rows: [[String: Any]] = []
            for url in models {
                var row: [String: Any] = ["name": url.deletingPathExtension().lastPathComponent]
                for (u, uname) in units { row[uname] = time(url, units: u, device: device, iterations: iterations) }
                row["computePlan"] = plan(url)
                rows.append(row)
                if let ane = row["cpuAndNeuralEngine"] as? [String: Any] { print("NeonSwarm FG sweep: \(row["name"]!) ANE p50 \(ane["p50"] ?? "-") ms") }
            }
            var out: [String: Any] = ["format": "neonswarm-fg-sweep-result-v1", "device": deviceInfo.modelIdentifier,
                                      "thermalStateStart": thermalStart, "thermalStateEnd": ProcessInfo.processInfo.thermalState.rawValue,
                                      "iterations": iterations, "results": rows,
                                      "note": "Core ML prediction wall time per core (ms), IOSurface x/y as in FrameGenerator; first predict and load excluded from the stats"]
            if let s = try? JSONSerialization.jsonObject(with: Data(contentsOf: docs.appendingPathComponent("sweep.json"))) { out["sweep"] = s }
            do {
                try FileManager.default.createDirectory(at: outDir, withIntermediateDirectories: true)
                try JSONSerialization.data(withJSONObject: out, options: [.prettyPrinted, .sortedKeys]).write(to: outDir.appendingPathComponent("fg_sweep.json"))
                print("NeonSwarm FG sweep: wrote \(outDir.appendingPathComponent("fg_sweep.json").path)")
            } catch { print("NeonSwarm FG sweep: write failed: \(error)") }
            DispatchQueue.main.async(execute: completion)
        }
    }

    private static func time(_ url: URL, units: MLComputeUnits, device: MTLDevice, iterations: Int) -> [String: Any] {
        do {
            let cfg = MLModelConfiguration(); cfg.computeUnits = units
            let t0 = CACurrentMediaTime()
            let m = try MLModel(contentsOf: url, configuration: cfg)
            let loadMs = (CACurrentMediaTime() - t0) * 1000
            guard let xs = m.modelDescription.inputDescriptionsByName["x"]?.multiArrayConstraint?.shape.map({ $0.intValue }),
                  let ys = m.modelDescription.outputDescriptionsByName["y"]?.multiArrayConstraint?.shape.map({ $0.intValue }),
                  xs.count == 4, ys.count == 4 else { return ["error": "no x/y multi-array shapes"] }
            let x = try FrameGenerator.makeTensor(device: device, channels: xs[1], height: xs[2], width: xs[3], label: "sweep.x")
            let y = try FrameGenerator.makeTensor(device: device, channels: ys[1], height: ys[2], width: ys[3], label: "sweep.y")
            let provider = try MLDictionaryFeatureProvider(dictionary: ["x": MLFeatureValue(multiArray: x.array)])
            let opts = MLPredictionOptions(); opts.outputBackings = ["y": y.array]
            let t1 = CACurrentMediaTime(); _ = try m.prediction(from: provider, options: opts)
            let firstMs = (CACurrentMediaTime() - t1) * 1000
            for _ in 0..<10 { _ = try m.prediction(from: provider, options: opts) }
            var ts: [Double] = []          // `iterations` predictions, or fewer if they take > 10 s (a core that fell back to the CPU)
            let tEnd = CACurrentMediaTime() + 10
            while ts.count < iterations && (ts.count < 5 || CACurrentMediaTime() < tEnd) {
                let t = CACurrentMediaTime(); _ = try m.prediction(from: provider, options: opts); ts.append((CACurrentMediaTime() - t) * 1000)
            }
            ts.sort()
            func r(_ v: Double) -> Double { (v * 1000).rounded() / 1000 }
            return ["loadMs": r(loadMs), "firstPredictMs": r(firstMs), "p50": r(ts[ts.count / 2]), "p95": r(ts[min(ts.count - 1, ts.count * 95 / 100)]),
                    "min": r(ts[0]), "mean": r(ts.reduce(0, +) / Double(ts.count)), "n": ts.count,
                    "inputBacking": x.backing, "outputBacking": y.backing, "x": xs, "y": ys]
        } catch { return ["error": "\(error)"] }
    }

    /// Preferred device per op for cpuAndNeuralEngine (MLComputePlan, iOS 17.4+): shows a core the ANE compiler rejects.
    private static func plan(_ url: URL) -> [String: Int] {
        guard #available(iOS 17.4, *) else { return [:] }
        let sem = DispatchSemaphore(value: 0)
        var counts: [String: Int] = [:]
        Task.detached {
            let cfg = MLModelConfiguration(); cfg.computeUnits = .cpuAndNeuralEngine
            if let p = try? await MLComputePlan.load(contentsOf: url, configuration: cfg), case .program(let program) = p.modelStructure,
               let main = program.functions["main"] {
                for op in main.block.operations {
                    guard let u = p.deviceUsage(for: op) else { continue }
                    switch u.preferred { case .cpu: counts["cpu", default: 0] += 1; case .gpu: counts["gpu", default: 0] += 1
                    case .neuralEngine: counts["neuralEngine", default: 0] += 1; @unknown default: counts["other", default: 0] += 1 }
                }
            }
            sem.signal()
        }
        sem.wait()
        return counts
    }
}
