// fgbench — runs the frame-generation passes of FrameGen.metal (prep → pack → compose) next to the frozen 93278f7
// passes (fgPrepRef / fgPackRef / fgComposeRef) on the same synthetic frame, checks that the NPU input x and the
// generated image are bit for bit the same, and times every pass on this Mac's GPU.
// Built and run by tools/fg_pack_bench.sh (FgParams comes from ios/NeonSwarm/Rendering/ShaderTypes.h).
// Mac timings are only relative: the M5 has ~4x the iPhone 12's memory bandwidth and a much larger cache. The frame is
// synthetic but shaped like one: camera motion on the background, 16x16 objects with their own motion, class and age.
import Foundation
import Metal

struct Case { let name: String; let width: Int; let height: Int; let fuseDown: Int; let block: Int; let planes: [Int32] }
let pilot: [Int32] = [0, 1, 2, 3], all6: [Int32] = [0, 1, 2, 3, 4, 5]
let cases = [Case(name: "720p f1 (pilot planes)", width: 720, height: 1280, fuseDown: 1, block: 4, planes: pilot),
             Case(name: "720p f2 (pilot planes)", width: 720, height: 1280, fuseDown: 2, block: 4, planes: pilot),
             Case(name: "720p f1 (6 planes, aux)", width: 720, height: 1280, fuseDown: 1, block: 4, planes: all6),
             Case(name: "native f1 (pilot planes)", width: 1168, height: 2528, fuseDown: 1, block: 4, planes: pilot)]
guard CommandLine.arguments.count == 2 else { print("usage: fgbench <FgBench.metallib>"); exit(2) }

let dev = MTLCreateSystemDefaultDevice()!
let lib = try dev.makeLibrary(URL: URL(fileURLWithPath: CommandLine.arguments[1]))
let queue = dev.makeCommandQueue()!
print("device: \(dev.name)")
var rng = SystemRandomNumberGenerator()
func rnd() -> Float { Float.random(in: 0..<1, using: &rng) }
func pso(_ n: String) -> MTLComputePipelineState { try! dev.makeComputePipelineState(function: lib.makeFunction(name: n)!) }
func buffer(_ bytes: Int) -> MTLBuffer { dev.makeBuffer(length: bytes, options: .storageModeShared)! }
func texture(_ f: MTLPixelFormat, _ w: Int, _ h: Int, _ halfs: [Float16]? = nil) -> MTLTexture {
    let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: f, width: w, height: h, mipmapped: false)
    d.usage = [.shaderRead, .shaderWrite]; d.storageMode = .shared
    let t = dev.makeTexture(descriptor: d)!
    if let halfs { halfs.withUnsafeBytes { t.replace(region: MTLRegionMake2D(0, 0, w, h), mipmapLevel: 0, withBytes: $0.baseAddress!, bytesPerRow: $0.count / h) } }
    return t
}
func words<T>(_ b: MTLBuffer, _ n: Int, _: T.Type) -> [T] { Array(UnsafeBufferPointer(start: b.contents().bindMemory(to: T.self, capacity: n), count: n)) }

for cs in cases {
    let w = cs.width, h = cs.height, fd = cs.fuseDown, b = cs.block, px = w * h
    let cw = w / fd, ch = h / fd, bb = b * b, cin = 12 + 2 * cs.planes.count
    let rowStride = ((cw / b) * 2 + 63) / 64 * 64 / 2   // CoreVideo pads rows to 64 B
    let xHalfs = cin * bb * (ch / b) * rowStride, yHalfs = 4 * bb * (ch / b) * rowStride
    var p = FgParams()
    p.width = Int32(w); p.height = Int32(h); p.useMv = 1; p.nPlanes = Int32(cs.planes.count)
    let pl = cs.planes + Array(repeating: Int32(0), count: 6 - cs.planes.count)
    p.plane = (pl[0], pl[1], pl[2], pl[3], pl[4], pl[5]); p.cin = Int32(cin); p.block = Int32(b)
    p.exposure = 0.8; p.tickS = 1.0 / 60; p.bornWindow = 1; p.lifeS = 3; p.bgMv = SIMD2(1.25, -0.75)
    p.xRowStride = Int32(rowStride); p.yRowStride = Int32(rowStride); p.fuseDown = Int32(fd)
    p.auxPlanes = cs.planes.contains { $0 >= 4 } ? 1 : 0
    print("\n== \(cs.name): \(w)x\(h), core \(cw)x\(ch), block \(b), cin \(cin), x \(xHalfs * 2 / 1_000_000) MB, auxPlanes \(p.auxPlanes)")

    // Two rendered frames' scene + aux targets.
    var hdr = [MTLTexture](), motion = [MTLTexture](), cls = [MTLTexture]()
    for _ in 0..<2 {
        let bx = (w + 15) / 16
        let obj = (0..<(bx * ((h + 15) / 16))).map { _ in (rnd() < 0.15, rnd() * 24 - 12, rnd() * 24 - 12, Float(rnd() < 0.7 ? 1 : 2)) }
        var c = [Float16](repeating: 0, count: px * 4), m = [Float16](repeating: 0, count: px * 4), k = [Float16](repeating: 0, count: px * 2)
        for y in 0..<h { for x in 0..<w {
            let o = obj[(y / 16) * bx + x / 16], i = y * w + x
            for j in 0..<3 { c[4 * i + j] = Float16(rnd() * 3) }; c[4 * i + 3] = 1
            let fg = o.0 && rnd() < 0.6
            m[4 * i] = Float16(fg ? o.1 : 0); m[4 * i + 1] = Float16(fg ? o.2 : 0)
            m[4 * i + 2] = Float16(fg ? rnd() * 0.05 : 0); m[4 * i + 3] = Float16(fg ? 1 : 0)              // age_s, overlap
            k[2 * i] = Float16(fg ? o.3 : 0); k[2 * i + 1] = Float16(fg ? (rnd() < 0.3 ? -1 : rnd() * 0.08) : 0)   // class, remaining_s
        } }
        hdr.append(texture(.rgba16Float, w, h, c)); motion.append(texture(.rgba16Float, w, h, m)); cls.append(texture(.rg16Float, w, h, k))
    }
    let y = buffer(yHalfs * 2)
    let yp = y.contents().bindMemory(to: Float16.self, capacity: yHalfs)
    for i in 0..<yHalfs { yp[i] = Float16(rnd() * 4 - 2) }

    // Reference chain (old planes) and the app's chain (ldr bits + mv + aux).
    let ldrR = [buffer(px * 4), buffer(px * 4)], planesR = [buffer(px * 16), buffer(px * 16)], xR = buffer(xHalfs * 2)
    let ldrN = [buffer(px * 4), buffer(px * 4)], mvN = [buffer(px * 4), buffer(px * 4)], auxN = [buffer(px * 4), buffer(px * 4)], xN = buffer(xHalfs * 2)
    let outR = texture(.rgba8Unorm, w, h), outN = texture(.rgba8Unorm, w, h)
    memset(xR.contents(), 0xFF, xHalfs * 2); memset(xN.contents(), 0xFF, xHalfs * 2)   // NaN sentinel: a missed element shows

    let tw = 32
    func grid(_ e: MTLComputeCommandEncoder, _ gw: Int, _ gh: Int) { e.dispatchThreads(MTLSize(width: gw, height: gh, depth: 1), threadsPerThreadgroup: MTLSize(width: tw, height: 8, depth: 1)) }
    typealias Pass = (MTLComputeCommandEncoder) -> Void
    let passes: [(String, String, Pass)] = [
        ("prep", "fgPrepRef", { e in for s in 0..<2 { e.setTexture(hdr[s], index: 0); e.setTexture(motion[s], index: 1); e.setTexture(cls[s], index: 2)
            e.setBuffer(ldrR[s], offset: 0, index: 0); e.setBuffer(planesR[s], offset: 0, index: 1); e.setBytes(&p, length: MemoryLayout<FgParams>.stride, index: 2); grid(e, w, h) } }),
        ("prep", "fgPrep", { e in for s in 0..<2 { e.setTexture(hdr[s], index: 0); e.setTexture(motion[s], index: 1); e.setTexture(cls[s], index: 2)
            e.setBuffer(ldrN[s], offset: 0, index: 0); e.setBuffer(mvN[s], offset: 0, index: 1); e.setBytes(&p, length: MemoryLayout<FgParams>.stride, index: 2)
            e.setBuffer(auxN[s], offset: 0, index: 3); grid(e, w, h) } }),
        ("pack", "fgPackRef", { e in e.setBuffer(ldrR[0], offset: 0, index: 0); e.setBuffer(ldrR[1], offset: 0, index: 1); e.setBuffer(planesR[0], offset: 0, index: 2)
            e.setBuffer(planesR[1], offset: 0, index: 3); e.setBuffer(xR, offset: 0, index: 4); e.setBytes(&p, length: MemoryLayout<FgParams>.stride, index: 5); grid(e, cw, ch) }),
        ("pack", "fgPack", { e in e.setBuffer(ldrN[0], offset: 0, index: 0); e.setBuffer(ldrN[1], offset: 0, index: 1); e.setBuffer(mvN[0], offset: 0, index: 2)
            e.setBuffer(mvN[1], offset: 0, index: 3); e.setBuffer(xN, offset: 0, index: 4); e.setBytes(&p, length: MemoryLayout<FgParams>.stride, index: 5)
            e.setBuffer(auxN[0], offset: 0, index: 6); e.setBuffer(auxN[1], offset: 0, index: 7)
            e.dispatchThreads(MTLSize(width: cw / b, height: ch, depth: b), threadsPerThreadgroup: MTLSize(width: tw, height: 2, depth: b)) }),   // as FrameGenerator.encodePack
        ("compose", "fgComposeRef", { e in e.setBuffer(ldrR[0], offset: 0, index: 0); e.setBuffer(ldrR[1], offset: 0, index: 1); e.setBuffer(planesR[0], offset: 0, index: 2)
            e.setBuffer(planesR[1], offset: 0, index: 3); e.setBuffer(y, offset: 0, index: 4); e.setBytes(&p, length: MemoryLayout<FgParams>.stride, index: 5); e.setTexture(outR, index: 0); grid(e, w, h) }),
        ("compose", "fgCompose", { e in e.setBuffer(ldrN[0], offset: 0, index: 0); e.setBuffer(ldrN[1], offset: 0, index: 1); e.setBuffer(mvN[0], offset: 0, index: 2)
            e.setBuffer(mvN[1], offset: 0, index: 3); e.setBuffer(y, offset: 0, index: 4); e.setBytes(&p, length: MemoryLayout<FgParams>.stride, index: 5); e.setTexture(outN, index: 0); grid(e, w, h) }),
        ("diag", "diagWriteOnly", { e in e.setBuffer(xN, offset: 0, index: 4); e.setBytes(&p, length: MemoryLayout<FgParams>.stride, index: 5); grid(e, cw, ch) }),
        ("diag", "diagReadOnlyRef", { e in e.setBuffer(ldrR[0], offset: 0, index: 0); e.setBuffer(ldrR[1], offset: 0, index: 1); e.setBuffer(planesR[0], offset: 0, index: 2)
            e.setBuffer(planesR[1], offset: 0, index: 3); e.setBuffer(xR, offset: 0, index: 4); e.setBytes(&p, length: MemoryLayout<FgParams>.stride, index: 5); grid(e, cw, ch) }),
        ("diag", "diagReadOnly", { e in e.setBuffer(ldrN[0], offset: 0, index: 0); e.setBuffer(ldrN[1], offset: 0, index: 1); e.setBuffer(mvN[0], offset: 0, index: 2)
            e.setBuffer(mvN[1], offset: 0, index: 3); e.setBuffer(xN, offset: 0, index: 4); e.setBytes(&p, length: MemoryLayout<FgParams>.stride, index: 5)
            e.setBuffer(auxN[0], offset: 0, index: 6); e.setBuffer(auxN[1], offset: 0, index: 7); grid(e, cw, ch) }),
    ]
    func run(_ name: String, _ body: Pass, reps: Int) -> Double {
        let cmd = queue.makeCommandBuffer()!, e = cmd.makeComputeCommandEncoder()!
        e.setComputePipelineState(pso(name))
        for _ in 0..<reps { body(e) }
        e.endEncoding(); cmd.commit(); cmd.waitUntilCompleted()
        return (cmd.gpuEndTime - cmd.gpuStartTime) * 1000 / Double(reps)
    }

    // Correctness: one pass of each chain, in order, then compare.
    for (stage, name, body) in passes where stage != "diag" { _ = run(name, body, reps: 1) }
    let lr = (0..<2).map { words(ldrR[$0], px, UInt32.self) }, ln = (0..<2).map { words(ldrN[$0], px, UInt32.self) }
    let rgbDiff = (0..<2).reduce(0) { a, s in a + zip(lr[s], ln[s]).filter { ($0 & 0xFF_FFFF) != ($1 & 0xFF_FFFF) }.count }
    var mvDiff = 0, maskDiff = 0, auxDiff = 0
    for s in 0..<2 {
        let pr = words(planesR[s], px * 8, UInt16.self), mv = words(mvN[s], px * 2, UInt16.self), ax = words(auxN[s], px * 2, UInt16.self)
        for i in 0..<px {
            if pr[8 * i] != mv[2 * i] || pr[8 * i + 1] != mv[2 * i + 1] { mvDiff += 1 }
            let bits = ln[s][i] >> 24
            for k in 0..<4 where (Float(Float16(bitPattern: pr[8 * i + 2 + k])) == 1) != ((bits >> k) & 1 == 1) { maskDiff += 1 }
            if p.auxPlanes != 0 && (pr[8 * i + 6] != ax[2 * i] || pr[8 * i + 7] != ax[2 * i + 1]) { auxDiff += 1 }
        }
    }
    let xDiff = zip(words(xR, xHalfs, UInt16.self), words(xN, xHalfs, UInt16.self)).filter { $0 != $1 }.count
    var ir = [UInt8](repeating: 0, count: px * 4), inn = [UInt8](repeating: 0, count: px * 4)
    outR.getBytes(&ir, bytesPerRow: w * 4, from: MTLRegionMake2D(0, 0, w, h), mipmapLevel: 0)
    outN.getBytes(&inn, bytesPerRow: w * 4, from: MTLRegionMake2D(0, 0, w, h), mipmapLevel: 0)
    let genDiff = zip(ir, inn).filter { $0 != $1 }.count
    let ok = rgbDiff + mvDiff + maskDiff + auxDiff + xDiff + genDiff == 0
    print("check: ldr rgb \(rgbDiff), mv \(mvDiff), mask bits \(maskDiff), aux \(auxDiff), x \(xDiff) of \(xHalfs) halfs, generated \(genDiff) bytes differ → \(ok ? "BIT-EXACT" : "MISMATCH")")

    var times: [String: Double] = [:]
    for (stage, name, body) in passes {
        _ = run(name, body, reps: 5)
        let t = (0..<7).map { _ in run(name, body, reps: 10) }.sorted()
        times[name] = stage == "prep" ? t[3] / 2 : t[3]   // prep runs both slots per rep: report one frame's prep
        print("  " + "\(stage) \(name)".padding(toLength: 28, withPad: " ", startingAt: 0) + String(format: "median %6.3f ms  min %6.3f", times[name]!, (stage == "prep" ? t[0] / 2 : t[0])))
    }
    let old = times["fgPrepRef"]! + times["fgPackRef"]! + times["fgComposeRef"]!, new = times["fgPrep"]! + times["fgPack"]! + times["fgCompose"]!
    print(String(format: "  prep+pack+compose per generated frame: %.3f → %.3f ms (%.0f %%)", old, new, 100 * (new - old) / old))
}
