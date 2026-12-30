// FrameCapture.swift — deterministic ground-truth frame export.
//
// Per rendered frame the renderer copies the tonemapped LDR colour (BGRA8) and
// the auxiliary targets into shared buffers from a small pool; the command
// buffer's completion hands the slot to a serial queue that writes
//   capture/F%05d.png   — colour exactly as presented (8-bit)
//   capture/F%05d.aux   — raw deflate of [motion plane rgba16f | class plane rg16f]
//   capture/index.csv   — frame, tick, sim time, camera, frame dt, files
//   capture/capture.json — format description for offline tools
// The frame loop blocks when all slots are busy, so capture never drops frames;
// capture runs are therefore not timing runs.
import Foundation
import Metal
import ImageIO
import UniformTypeIdentifiers
import Compression

struct CaptureFrameMeta {
    let tick: UInt64
    let simTime: Float
    let cameraX: Float
    let cameraY: Float
    let cameraDX: Float
    let cameraDY: Float
    let frameDt: Float
}

final class FrameCapture {
    struct Slot {
        let color: MTLBuffer
        let motion: MTLBuffer
        let cls: MTLBuffer
    }

    let directory: URL
    let maxFrames: Int
    let width: Int
    let height: Int
    let colorBytesPerRow: Int
    let motionBytesPerRow: Int
    let classBytesPerRow: Int
    private(set) var framesWritten = 0
    private(set) var framesEnqueued = 0
    private(set) var framesAcquired = 0
    private(set) var writeErrors = 0

    private let slots: [Slot]
    private let free: DispatchSemaphore
    private var freeSlots: [Int]
    private let lock = NSLock()
    private let queue = DispatchQueue(label: "neonswarm.capture", qos: .userInitiated)
    private var indexLines: [String] = []
    private var finished = false

    init?(device: MTLDevice, directory: URL, width: Int, height: Int, maxFrames: Int, slotCount: Int = 3) {
        self.directory = directory
        self.maxFrames = maxFrames
        self.width = width; self.height = height
        colorBytesPerRow = width * 4
        motionBytesPerRow = width * 8
        classBytesPerRow = width * 4
        var s: [Slot] = []
        for _ in 0..<slotCount {
            guard let c = device.makeBuffer(length: colorBytesPerRow * height, options: .storageModeShared),
                  let m = device.makeBuffer(length: motionBytesPerRow * height, options: .storageModeShared),
                  let k = device.makeBuffer(length: classBytesPerRow * height, options: .storageModeShared) else { return nil }
            s.append(Slot(color: c, motion: m, cls: k))
        }
        slots = s
        freeSlots = Array(0..<slotCount)
        free = DispatchSemaphore(value: slotCount)
        do { try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true) } catch { return nil }
    }

    /// Blocks until a slot is available (bounded memory, no dropped frames).
    /// Returns nil once `maxFrames` frames have been handed out — the budget is
    /// enforced here so the count is exact regardless of GPU latency.
    func acquireSlot() -> Int? {
        lock.lock()
        if framesAcquired >= maxFrames { lock.unlock(); return nil }
        framesAcquired += 1
        lock.unlock()
        free.wait()
        lock.lock(); defer { lock.unlock() }
        return freeSlots.removeLast()
    }

    var isComplete: Bool { lock.lock(); defer { lock.unlock() }; return framesAcquired >= maxFrames }

    func slot(_ i: Int) -> Slot { slots[i] }

    /// Call from the command buffer completion handler (any thread).
    func commit(slot i: Int, meta: CaptureFrameMeta) {
        lock.lock(); let frame = framesEnqueued; framesEnqueued += 1; lock.unlock()
        queue.async { [self] in
            write(frame: frame, slot: slots[i], meta: meta)
            lock.lock(); freeSlots.append(i); lock.unlock()
            free.signal()
        }
    }

    /// Waits for in-flight GPU frames and pending writes, then emits index.csv + capture.json.
    func finish(extra: [String: Any] = [:]) {
        // Frames acquired by the renderer but not yet committed by the GPU: wait (bounded).
        let deadline = Date().addingTimeInterval(3.0)
        while Date() < deadline {
            lock.lock(); let pending = framesAcquired - framesEnqueued; lock.unlock()
            if pending <= 0 { break }
            Thread.sleep(forTimeInterval: 0.005)
        }
        queue.sync { [self] in
            guard !finished else { return }
            finished = true
            let header = "frame,tick,sim_s,camera_x,camera_y,camera_dx,camera_dy,frame_dt_s,color_file,aux_file\n"
            try? (header + indexLines.joined()).write(to: directory.appendingPathComponent("index.csv"), atomically: true, encoding: .utf8)
            var desc: [String: Any] = [
                "format_version": 2,   // 2 (2026-09-21): class plane gained remaining_s (r16f → rg16f)
                "width": width, "height": height,
                "color": ["file": "F%05d.png", "encoding": "PNG 8-bit BGRA as presented (tonemapped)"],
                "aux": ["file": "F%05d.aux", "compression": "raw deflate (zlib wbits=-15)",
                        "planes": [
                            ["name": "motion", "channels": ["mv_x_px", "mv_y_px", "age_s", "overlap_count"], "dtype": "float16", "bytes_per_pixel": 8],
                            ["name": "class", "channels": ["object_class", "remaining_s"], "dtype": "float16", "bytes_per_pixel": 4,
                             "values": ["0": "background", "1": "particle", "2": "projectile", "3": "enemy", "4": "player"],
                             "remaining_s": "seconds until the front-most object expires by lifetime: exact for particles, upper bound for projectiles (a hit ends them earlier), -1 for enemies/player (event-driven), 0 on background. Birth mask: age_s < frame_dt_s; death mask: 0 < remaining_s <= frame_dt_s of the NEXT frame window"]],
                        "row_major": true, "origin": "top-left", "motion_convention": "displacement since previous rendered frame, +y down, first-order (velocity * frame_dt - camera_delta)"],
                "frames_written": framesWritten, "write_errors": writeErrors,
            ]
            extra.forEach { desc[$0.key] = $0.value }
            if let data = try? JSONSerialization.data(withJSONObject: desc, options: [.prettyPrinted, .sortedKeys]) {
                try? data.write(to: directory.appendingPathComponent("capture.json"))
            }
        }
    }

    // MARK: - Writers (serial queue)

    private func write(frame: Int, slot: Slot, meta: CaptureFrameMeta) {
        let colorName = String(format: "F%05d.png", frame)
        let auxName = String(format: "F%05d.aux", frame)
        var ok = writePNG(from: slot.color, to: directory.appendingPathComponent(colorName))
        ok = writeAux(slot: slot, to: directory.appendingPathComponent(auxName)) && ok
        if ok { framesWritten += 1 } else { writeErrors += 1 }
        indexLines.append(String(format: "%d,%llu,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%@,%@\n", frame, meta.tick, meta.simTime,
                                 meta.cameraX, meta.cameraY, meta.cameraDX, meta.cameraDY, meta.frameDt, colorName, auxName))
    }

    private func writePNG(from buffer: MTLBuffer, to url: URL) -> Bool {
        let data = Data(bytes: buffer.contents(), count: colorBytesPerRow * height)   // copy: the slot is reused
        let info = CGBitmapInfo(rawValue: CGImageAlphaInfo.noneSkipFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)
        guard let provider = CGDataProvider(data: data as CFData),
              let image = CGImage(width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: colorBytesPerRow,
                                  space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: info, provider: provider,
                                  decode: nil, shouldInterpolate: false, intent: .defaultIntent),
              let dest = CGImageDestinationCreateWithURL(url as CFURL, UTType.png.identifier as CFString, 1, nil) else { return false }
        CGImageDestinationAddImage(dest, image, nil)
        return CGImageDestinationFinalize(dest)
    }

    private func writeAux(slot: Slot, to url: URL) -> Bool {
        let motionBytes = motionBytesPerRow * height
        let classBytes = classBytesPerRow * height
        let srcSize = motionBytes + classBytes
        var raw = [UInt8](repeating: 0, count: srcSize)
        raw.withUnsafeMutableBytes { dst in
            dst.baseAddress!.copyMemory(from: slot.motion.contents(), byteCount: motionBytes)
            (dst.baseAddress! + motionBytes).copyMemory(from: slot.cls.contents(), byteCount: classBytes)
        }
        let dstCap = srcSize + srcSize / 8 + 1024
        var out = [UInt8](repeating: 0, count: dstCap)
        let n = raw.withUnsafeBufferPointer { src in
            out.withUnsafeMutableBufferPointer { dst in
                compression_encode_buffer(dst.baseAddress!, dstCap, src.baseAddress!, srcSize, nil, COMPRESSION_ZLIB)
            }
        }
        guard n > 0 else { return false }
        do { try Data(out[0..<n]).write(to: url); return true } catch { return false }
    }
}
