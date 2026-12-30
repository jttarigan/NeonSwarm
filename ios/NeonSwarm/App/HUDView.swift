// HUDView.swift — minimal developer HUD. All numbers shown are measured values
// from the simulation or the renderer; nothing here is estimated.
import UIKit

final class HUDView {
    private let statsLabel = UILabel()
    private let centerLabel = UILabel()

    func install(in view: UIView) {
        statsLabel.font = UIFont.monospacedSystemFont(ofSize: 12, weight: .medium)
        statsLabel.textColor = UIColor(white: 1, alpha: 0.85)
        statsLabel.numberOfLines = 0
        statsLabel.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(statsLabel)

        centerLabel.font = UIFont.monospacedSystemFont(ofSize: 22, weight: .bold)
        centerLabel.textColor = UIColor(red: 1, green: 0.4, blue: 0.6, alpha: 0.95)
        centerLabel.textAlignment = .center
        centerLabel.numberOfLines = 0
        centerLabel.text = "GAME OVER\ntap to restart"
        centerLabel.isHidden = true
        centerLabel.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(centerLabel)

        let g = view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            statsLabel.leadingAnchor.constraint(equalTo: g.leadingAnchor, constant: 12),
            statsLabel.topAnchor.constraint(equalTo: g.topAnchor, constant: 8),
            centerLabel.centerXAnchor.constraint(equalTo: g.centerXAnchor),
            centerLabel.centerYAnchor.constraint(equalTo: g.centerYAnchor),
        ])
    }

    func update(stats s: NeonStats, timing t: Renderer.FrameTiming, renderSize: (width: Int, height: Int),
                instances: Int, autopilot: Bool, gameOver: Bool, workloadLine: String) {
        statsLabel.text = String(
            format: "HP %3.0f  LV %u  XP %u  KILLS %u\nENEMIES %u  PROJ %u  PARTICLES %u (ambient %u)%@\nFPS %4.1f  CPU %.2fms  GPU %.2fms\nRENDER %dx%d  INST %d  TICK %llu  %@\n%@",
            s.playerHp, s.playerLevel, s.playerXp, s.kills,
            s.enemiesAlive, s.projectilesAlive, s.particlesAlive, s.particlesAmbient, s.particlesDropped > 0 ? " dropped \(s.particlesDropped)" : "",
            t.fps, t.cpuEncodeMs, t.gpuMs,
            renderSize.width, renderSize.height, instances, s.tick, autopilot ? "AUTOPILOT" : "MANUAL", workloadLine)
        centerLabel.isHidden = !gameOver
    }
}
