// SceneEffects.swift — render-cost effects for the heavy-scene axis (NeonBenchmarkConfig effectsPreset / bloom* /
// light*): real effects so native rendering costs what a shipped mobile game's does, and 30 Hz + frame generation can
// be compared with native 60 where it matters. Renderer-only: simulation, event hash and aux targets are unchanged.
//  - Dynamic lights: the first `lightCount` render instances are splatted additively into a full-resolution light
//    buffer before the scene pass; the grid shader (gridLitFS) reads it, so particles light the arena floor.
//  - Bloom: dual-filter pyramid (bright pass + `bloomLevels` downsamples, additive upsamples) composited back into
//    the HDR frame after the scene pass — frame generation, presentation and capture all see the bloomed image.
// Both run only on frames that render a scene; Shaders.metal holds the shaders.
import Metal

final class SceneEffects {
    struct Settings: Equatable {
        var bloomLevels = 0
        var bloomIntensity: Float = 0.5
        var bloomThreshold: Float = 1.0
        var lightCount = 0
        var lightRadius: Float = 8
        var lightIntensity: Float = 0.6
        var lightLoop = 0                      // lit floor: per-pixel loop over the first N lights (E4); 0 = off
        var any: Bool { bloomLevels > 0 || lightCount > 0 }
    }

    private let device: MTLDevice
    private let lightPipeline: MTLRenderPipelineState
    let gridLitPipeline: MTLRenderPipelineState
    private(set) var gridLitAuxPipeline: MTLRenderPipelineState?
    private let bloomDown: MTLRenderPipelineState, bloomUp: MTLRenderPipelineState, bloomComposite: MTLRenderPipelineState
    private(set) var lightTexture: MTLTexture?
    private var mips: [MTLTexture] = []
    private var size = (width: 0, height: 0)

    init(device: MTLDevice, library: MTLLibrary, hdrFormat: MTLPixelFormat) throws {
        self.device = device
        func fn(_ name: String) throws -> MTLFunction {
            guard let f = library.makeFunction(name: name) else { throw Renderer.RendererError.noFunction(name) }
            return f
        }
        func additive(_ a: MTLRenderPipelineColorAttachmentDescriptor, _ format: MTLPixelFormat) {
            a.pixelFormat = format; a.isBlendingEnabled = true
            a.sourceRGBBlendFactor = .one; a.destinationRGBBlendFactor = .one
            a.sourceAlphaBlendFactor = .one; a.destinationAlphaBlendFactor = .one
        }
        let light = MTLRenderPipelineDescriptor()
        light.label = "lights"; light.vertexFunction = try fn("lightVS"); light.fragmentFunction = try fn("lightFS")
        additive(light.colorAttachments[0], .rgba16Float)
        lightPipeline = try device.makeRenderPipelineState(descriptor: light)

        let grid = MTLRenderPipelineDescriptor()
        grid.label = "grid lit"; grid.vertexFunction = try fn("gridVS"); grid.fragmentFunction = try fn("gridLitFS")
        grid.colorAttachments[0].pixelFormat = hdrFormat
        gridLitPipeline = try device.makeRenderPipelineState(descriptor: grid)

        func fullscreen(_ label: String, _ fragment: String, format: MTLPixelFormat, blend: Bool) throws -> MTLRenderPipelineState {
            let d = MTLRenderPipelineDescriptor()
            d.label = label; d.vertexFunction = try fn("effectVS"); d.fragmentFunction = try fn(fragment)
            if blend { additive(d.colorAttachments[0], format) } else { d.colorAttachments[0].pixelFormat = format }
            return try device.makeRenderPipelineState(descriptor: d)
        }
        bloomDown = try fullscreen("bloom down", "bloomDownFS", format: .rgba16Float, blend: false)
        bloomUp = try fullscreen("bloom up", "bloomUpFS", format: .rgba16Float, blend: true)
        bloomComposite = try fullscreen("bloom composite", "bloomCompositeFS", format: hdrFormat, blend: true)
    }

    /// The lit grid with the aux targets (capture / frame generation); same attachment blending as Renderer's grid+aux.
    func ensureLitAuxPipeline(library: MTLLibrary, hdrFormat: MTLPixelFormat) {
        guard gridLitAuxPipeline == nil, let v = library.makeFunction(name: "gridVS"), let f = library.makeFunction(name: "gridLitFS_aux") else { return }
        let d = MTLRenderPipelineDescriptor()
        d.label = "grid lit+aux"; d.vertexFunction = v; d.fragmentFunction = f
        d.colorAttachments[0].pixelFormat = hdrFormat
        for (i, format) in [(Int(AuxAttachmentMotion.rawValue), MTLPixelFormat.rgba16Float), (Int(AuxAttachmentClass.rawValue), .rg16Float)] {
            let a = d.colorAttachments[i]!
            a.pixelFormat = format; a.isBlendingEnabled = true
            a.sourceRGBBlendFactor = .sourceAlpha; a.destinationRGBBlendFactor = .oneMinusSourceAlpha
            a.sourceAlphaBlendFactor = .one; a.destinationAlphaBlendFactor = .one
        }
        gridLitAuxPipeline = try? device.makeRenderPipelineState(descriptor: d)
    }

    /// (Re)allocates the light buffer and the bloom pyramid for this frame size and settings.
    func ensure(width: Int, height: Int, settings s: Settings) {
        let resized = size.width != width || size.height != height
        size = (width, height)
        func make(_ w: Int, _ h: Int, _ label: String) -> MTLTexture? {
            let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .rgba16Float, width: max(1, w), height: max(1, h), mipmapped: false)
            d.usage = [.renderTarget, .shaderRead]; d.storageMode = .private
            let t = device.makeTexture(descriptor: d); t?.label = label; return t
        }
        if s.lightCount > 0 { if lightTexture == nil || resized { lightTexture = make(width, height, "lights") } } else { lightTexture = nil }
        let levels = min(s.bloomLevels, 8)
        if mips.count != levels || resized {
            mips = (0..<levels).compactMap { i in make(width >> (i + 1), height >> (i + 1), "bloom\(i)") }
        }
    }

    /// Light pass (before the scene pass): the first `count` instances as additive discs into the light buffer.
    func encodeLights(_ cmd: MTLCommandBuffer, instances: MTLBuffer, count: Int, uniforms: inout FrameUniforms, settings s: Settings) {
        guard let target = lightTexture else { return }
        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = target
        pass.colorAttachments[0].loadAction = .clear
        pass.colorAttachments[0].storeAction = .store
        pass.colorAttachments[0].clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)
        guard let enc = cmd.makeRenderCommandEncoder(descriptor: pass) else { return }
        enc.label = "lights"
        let n = min(count, s.lightCount)
        if n > 0 {
            var l = LightUniforms(radiusScale: s.lightRadius, intensity: s.lightIntensity, loopCount: 0, pad1: 0)
            enc.setRenderPipelineState(lightPipeline)
            enc.setVertexBuffer(instances, offset: 0, index: Int(BufferIndexInstances.rawValue))
            enc.setVertexBytes(&uniforms, length: MemoryLayout<FrameUniforms>.stride, index: Int(BufferIndexUniforms.rawValue))
            enc.setVertexBytes(&l, length: MemoryLayout<LightUniforms>.stride, index: 2)
            enc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 6, instanceCount: n)
        }
        enc.endEncoding()
    }

    /// Lit grid inside the scene pass: the light buffer plus, for the per-pixel loop, the instances and the light block.
    func bindLitGrid(_ enc: MTLRenderCommandEncoder, light: MTLTexture, instances: MTLBuffer, count: Int, settings s: Settings) {
        var l = LightUniforms(radiusScale: s.lightRadius, intensity: s.lightIntensity,
                              loopCount: UInt32(max(0, min(s.lightLoop, count))), pad1: 0)
        enc.setFragmentTexture(light, index: 0)
        enc.setFragmentBuffer(instances, offset: 0, index: Int(BufferIndexInstances.rawValue))
        enc.setFragmentBytes(&l, length: MemoryLayout<LightUniforms>.stride, index: 2)
    }

    /// Bloom (after the scene pass): bright-pass downsample chain, additive upsample chain, composite into `hdr`.
    func encodeBloom(_ cmd: MTLCommandBuffer, hdr: MTLTexture, settings s: Settings) {
        guard !mips.isEmpty else { return }
        func pass(_ target: MTLTexture, load: Bool, _ pso: MTLRenderPipelineState, src: MTLTexture, prefilter: Bool, intensity: Float, label: String) {
            let d = MTLRenderPassDescriptor()
            d.colorAttachments[0].texture = target
            d.colorAttachments[0].loadAction = load ? .load : .dontCare
            d.colorAttachments[0].storeAction = .store
            guard let enc = cmd.makeRenderCommandEncoder(descriptor: d) else { return }
            enc.label = label
            var b = BloomUniforms(halfPixel: SIMD2<Float>(0.5 / Float(target.width), 0.5 / Float(target.height)), threshold: s.bloomThreshold,
                                  prefilter: prefilter ? 1 : 0, intensity: intensity, pad0: 0, pad1: 0, pad2: 0)
            enc.setRenderPipelineState(pso)
            enc.setFragmentTexture(src, index: 0)
            enc.setFragmentBytes(&b, length: MemoryLayout<BloomUniforms>.stride, index: 0)
            enc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
            enc.endEncoding()
        }
        for i in 0..<mips.count {
            pass(mips[i], load: false, bloomDown, src: i == 0 ? hdr : mips[i - 1], prefilter: i == 0, intensity: 1, label: "bloom down \(i)")
        }
        for i in stride(from: mips.count - 1, to: 0, by: -1) {
            pass(mips[i - 1], load: true, bloomUp, src: mips[i], prefilter: false, intensity: 1, label: "bloom up \(i)")
        }
        pass(hdr, load: true, bloomComposite, src: mips[0], prefilter: false, intensity: s.bloomIntensity, label: "bloom composite")
    }
}
