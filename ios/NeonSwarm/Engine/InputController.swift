// InputController.swift — floating virtual joystick (touch) with a keyboard
// fallback (WASD / arrows via GameController's GCKeyboard, works in Simulator).
import UIKit
import GameController

final class InputController {
    private weak var hostView: UIView?
    private var activeTouch: UITouch?
    private var anchor = CGPoint.zero
    private var touchVector = SIMD2<Float>(0, 0)

    private let baseLayer = CAShapeLayer()
    private let knobLayer = CAShapeLayer()
    private let radius: CGFloat = 64
    private let deadZone: Float = 0.08

    /// Fired for developer gestures (e.g. three-finger tap toggles autopilot).
    var onThreeFingerTap: (() -> Void)?

    init(hostView: UIView) {
        self.hostView = hostView
        for (layer, r, alpha) in [(baseLayer, radius, 0.18), (knobLayer, radius * 0.4, 0.45)] {
            layer.path = UIBezierPath(ovalIn: CGRect(x: -r, y: -r, width: 2 * r, height: 2 * r)).cgPath
            layer.fillColor = UIColor(red: 0.4, green: 0.9, blue: 1.0, alpha: alpha * 0.4).cgColor
            layer.strokeColor = UIColor(red: 0.4, green: 0.9, blue: 1.0, alpha: alpha).cgColor
            layer.lineWidth = 2
            layer.isHidden = true
            hostView.layer.addSublayer(layer)
        }
    }

    // MARK: Touch forwarding (called by the view controller)

    func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        if let all = event?.allTouches, all.count >= 3 { onThreeFingerTap?(); return }
        guard activeTouch == nil, let t = touches.first, let v = hostView else { return }
        activeTouch = t
        anchor = t.location(in: v)
        touchVector = .zero
        setLayers(hidden: false)
        baseLayer.position = anchor
        knobLayer.position = anchor
    }

    func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) {
        guard let t = activeTouch, touches.contains(t), let v = hostView else { return }
        let p = t.location(in: v)
        var d = CGPoint(x: p.x - anchor.x, y: p.y - anchor.y)
        let len = hypot(d.x, d.y)
        if len > radius { d.x *= radius / len; d.y *= radius / len }
        knobLayer.position = CGPoint(x: anchor.x + d.x, y: anchor.y + d.y)
        // Screen y grows downward; world y grows upward.
        touchVector = SIMD2<Float>(Float(d.x / radius), Float(-d.y / radius))
    }

    func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) {
        guard let t = activeTouch, touches.contains(t) else { return }
        activeTouch = nil
        touchVector = .zero
        setLayers(hidden: true)
    }

    private func setLayers(hidden: Bool) {
        CATransaction.begin(); CATransaction.setDisableActions(true)
        baseLayer.isHidden = hidden; knobLayer.isHidden = hidden
        CATransaction.commit()
    }

    // MARK: Polling

    /// Combined movement vector, magnitude <= 1. Touch wins over keyboard.
    func currentInput() -> NeonInput {
        var v = touchVector
        if activeTouch == nil { v = keyboardVector() }
        let len = simd_length(v)
        if len < deadZone { return NeonInput(moveX: 0, moveY: 0) }
        if len > 1 { v /= len }
        return NeonInput(moveX: v.x, moveY: v.y)
    }

    private func keyboardVector() -> SIMD2<Float> {
        guard let kb = GCKeyboard.coalesced?.keyboardInput else { return .zero }
        func down(_ codes: GCKeyCode...) -> Bool { codes.contains { kb.button(forKeyCode: $0)?.isPressed == true } }
        var v = SIMD2<Float>(0, 0)
        if down(.keyA, .leftArrow)  { v.x -= 1 }
        if down(.keyD, .rightArrow) { v.x += 1 }
        if down(.keyW, .upArrow)    { v.y += 1 }
        if down(.keyS, .downArrow)  { v.y -= 1 }
        return v
    }

    func isKeyPressed(_ code: GCKeyCode) -> Bool {
        GCKeyboard.coalesced?.keyboardInput?.button(forKeyCode: code)?.isPressed == true
    }
}
