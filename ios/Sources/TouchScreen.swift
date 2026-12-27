import SwiftUI
import UIKit

struct TouchScreen: UIViewRepresentable {
    let picture: UIImage?
    let pointer: CGPoint
    let rightClick: Bool
    let send: ([String: Any]) -> Void

    func makeUIView(context: Context) -> TouchScreenView { TouchScreenView() }

    func updateUIView(_ view: TouchScreenView, context: Context) {
        view.send = send
        view.rightClick = rightClick
        view.show(picture, pointer: pointer)
    }
}

final class TouchScreenView: UIView, UIGestureRecognizerDelegate {
    var send: ([String: Any]) -> Void = { _ in }
    var rightClick = false
    private let image = UIImageView(), dot = UIView()
    private var zoom: CGFloat = 1, shift = CGPoint.zero, pointer = CGPoint(x: -1, y: -1)
    private var dragStart = CGPoint.zero, carry: CGFloat = 0

    override init(frame: CGRect) {
        super.init(frame: frame)
        clipsToBounds = true
        image.contentMode = .scaleToFill
        dot.frame.size = CGSize(width: 14, height: 14)
        dot.layer.cornerRadius = 7
        dot.layer.borderWidth = 2
        dot.layer.borderColor = UIColor(red: 0.965, green: 0.698, blue: 0.42, alpha: 1).cgColor
        dot.backgroundColor = .black.withAlphaComponent(0.4)
        addSubview(image)
        addSubview(dot)

        let tap = UITapGestureRecognizer(target: self, action: #selector(tapped))
        let hold = UILongPressGestureRecognizer(target: self, action: #selector(held))
        let drag = UIPanGestureRecognizer(target: self, action: #selector(dragged))
        drag.maximumNumberOfTouches = 1
        let scroll = UIPanGestureRecognizer(target: self, action: #selector(scrolled))
        scroll.minimumNumberOfTouches = 2
        let pinch = UIPinchGestureRecognizer(target: self, action: #selector(pinched))
        pinch.delegate = self
        for gesture in [tap, hold, drag, scroll, pinch] { addGestureRecognizer(gesture) }
    }

    @available(*, unavailable) required init?(coder: NSCoder) { fatalError() }

    func show(_ picture: UIImage?, pointer: CGPoint) {
        if image.image !== picture { image.image = picture }
        self.pointer = pointer
        place()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        place()
    }

    private func place() {
        let size = bounds.size
        shift.x = min(0, max(size.width - size.width * zoom, shift.x))
        shift.y = min(0, max(size.height - size.height * zoom, shift.y))
        image.frame = CGRect(x: shift.x, y: shift.y, width: size.width * zoom, height: size.height * zoom)
        dot.center = CGPoint(x: shift.x + pointer.x * size.width * zoom, y: shift.y + pointer.y * size.height * zoom)
    }

    /// A touch as a fraction of the laptop's screen.
    private func spot(_ p: CGPoint) -> (x: Double, y: Double) {
        guard bounds.width > 0, bounds.height > 0 else { return (0, 0) }
        return (min(max((p.x - shift.x) / (bounds.width * zoom), 0), 1), min(max((p.y - shift.y) / (bounds.height * zoom), 0), 1))
    }

    @objc private func tapped(_ g: UITapGestureRecognizer) {
        let at = spot(g.location(in: self))
        send(["t": "tap", "x": at.x, "y": at.y, "button": rightClick ? "right" : "left"])
    }

    @objc private func held(_ g: UILongPressGestureRecognizer) {
        guard g.state == .began else { return }
        UIImpactFeedbackGenerator(style: .medium).impactOccurred()
        let at = spot(g.location(in: self))
        send(["t": "tap", "x": at.x, "y": at.y, "button": "right"])
    }

    /// Zoomed in, one finger moves the view. Otherwise it drags on the laptop.
    @objc private func dragged(_ g: UIPanGestureRecognizer) {
        let now = g.location(in: self), moved = g.translation(in: self)
        if g.state == .began { dragStart = CGPoint(x: now.x - moved.x, y: now.y - moved.y) }
        if zoom > 1 {
            shift.x += moved.x
            shift.y += moved.y
            g.setTranslation(.zero, in: self)
            place()
        } else if g.state == .ended {
            let a = spot(dragStart), b = spot(now)
            send(["t": "drag", "x1": a.x, "y1": a.y, "x2": b.x, "y2": b.y])
        }
    }

    @objc private func scrolled(_ g: UIPanGestureRecognizer) {
        if g.state == .began { carry = 0 }
        carry += g.translation(in: self).y / 22
        g.setTranslation(.zero, in: self)
        let notches = carry.rounded(.towardZero)
        guard notches != 0 else { return }
        carry -= notches
        let at = spot(g.location(in: self))
        send(["t": "scroll", "dy": Int(notches), "x": at.x, "y": at.y])
    }

    @objc private func pinched(_ g: UIPinchGestureRecognizer) {
        let centre = g.location(in: self), new = min(5, max(1, zoom * g.scale))
        shift.x = centre.x - (centre.x - shift.x) * new / zoom
        shift.y = centre.y - (centre.y - shift.y) * new / zoom
        zoom = new
        g.scale = 1
        place()
    }
}
