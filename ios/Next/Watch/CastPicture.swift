import DotEngine
import UIKit

/// The picture of a run's browser tab with Dot's pointer on it (item 4418). Chrome's picture has none, so the page seemed
/// to change by itself: the Mac says where the pointer goes (`CastPointer`), and here it glides there and rings where it
/// presses, wherever the picture is shown (the small player and the full screen share this one view).
final class CastPicture: UIImageView {
    private let pointer: CastPointerMark = CastPointerMark()
    private var place: CastPointer?
    private var rest: Task<Void, Never>?

    init() {
        super.init(frame: .zero)
        contentMode = .scaleAspectFit
        backgroundColor = .black
        pointer.alpha = 0
        addSubview(pointer)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { preconditionFailure("not made from a storyboard") }

    isolated deinit { rest?.cancel() }

    /// Where the tip stands in this view's points; `nil` with no pointer or no picture yet.
    var tip: CGPoint? {
        guard let place, let size: CGSize = image?.size, size.width > 0, size.height > 0, bounds.width > 0, bounds.height > 0 else { return nil }
        let scale: CGFloat = min(bounds.width / size.width, bounds.height / size.height)
        let drawn: CGSize = CGSize(width: size.width * scale, height: size.height * scale)
        return CGPoint(
            x: (bounds.width - drawn.width) / 2 + place.x * drawn.width, y: (bounds.height - drawn.height) / 2 + place.y * drawn.height)
    }

    /// Glides to `next`, which rings where it presses. The first one shows where it stands, with no way to come from.
    func point(_ next: CastPointer) {
        let shown: Bool = place != nil && pointer.alpha > 0
        place = next
        guard let tip else { return }
        pointer.grow(to: bounds.width)
        if shown, !UIAccessibility.isReduceMotionEnabled {
            UIView.animate(withDuration: Self.glide, delay: 0, options: [.curveEaseOut, .beginFromCurrentState, .allowUserInteraction]) {
                self.pointer.center = tip
                self.pointer.alpha = 1
            }
        } else {
            pointer.center = tip
            pointer.alpha = 1
        }
        if next.click { pointer.ring() }
        rest?.cancel()
        rest = Task { [weak self] in
            try? await Task.sleep(for: .seconds(Self.restsAfter))
            guard !Task.isCancelled, let self, self.place != nil else { return }
            UIView.animate(withDuration: 0.3, delay: 0, options: [.beginFromCurrentState, .allowUserInteraction]) { self.pointer.alpha = Self.resting }
        }
    }

    /// Takes the pointer away: the page is the owner's now, or there is none.
    func hidePointer() {
        rest?.cancel()
        place = nil
        pointer.alpha = 0
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard let tip else { return }
        pointer.grow(to: bounds.width)
        pointer.center = tip
    }

    /// As long as the Mac waits for it before the step goes on (`GLIDE_S` in `browser/pointer.py`).
    private static let glide: Double = 0.16
    private static let restsAfter: Double = 2.5
    private static let resting: CGFloat = 0.35
}

/// The arrow, whose tip is the view's centre, and the ring of a press around the tip.
private final class CastPointerMark: UIView {
    private let arrow: CAShapeLayer = CAShapeLayer()
    private var size: CGFloat = 0

    init() {
        super.init(frame: .zero)
        isUserInteractionEnabled = false
        arrow.strokeColor = UIColor.white.cgColor
        arrow.lineJoin = .round
        arrow.shadowColor = UIColor.black.cgColor
        arrow.shadowOpacity = 0.4
        arrow.shadowOffset = CGSize(width: 0, height: 1)
        arrow.shadowRadius = 1.5
        layer.addSublayer(arrow)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { preconditionFailure("not made from a storyboard") }

    private var colour: CGColor { UIColor.dynamic(\.live).resolvedColor(with: traitCollection).cgColor }

    /// The arrow for a picture this wide: small on the small player, never larger than a pointer on the full screen.
    func grow(to width: CGFloat) {
        arrow.fillColor = colour
        let next: CGFloat = min(max(width * 0.055, 12), 22)
        guard next != size else { return }
        size = next
        let points: [CGPoint] = Self.outline.map { CGPoint(x: $0.x * next, y: $0.y * next) }
        let path: UIBezierPath = UIBezierPath()
        path.move(to: points[0])
        points.dropFirst().forEach(path.addLine(to:))
        path.close()
        arrow.path = path.cgPath
        arrow.lineWidth = max(1, next * 0.08)
    }

    /// The press, seen: a ring that opens from the tip and fades; under Reduce Motion it only fades.
    func ring() {
        let ring: CAShapeLayer = CAShapeLayer()
        ring.path = UIBezierPath(ovalIn: CGRect(x: -size / 2, y: -size / 2, width: size, height: size)).cgPath
        ring.fillColor = colour
        ring.opacity = 0
        layer.insertSublayer(ring, below: arrow)
        let fade: CABasicAnimation = CABasicAnimation(keyPath: "opacity")
        fade.fromValue = 0.55
        fade.toValue = 0
        let open: CABasicAnimation = CABasicAnimation(keyPath: "transform.scale")
        open.fromValue = 0.6
        open.toValue = 2.4
        let group: CAAnimationGroup = CAAnimationGroup()
        group.animations = UIAccessibility.isReduceMotionEnabled ? [fade] : [fade, open]
        group.duration = 0.55
        group.timingFunction = CAMediaTimingFunction(name: .easeOut)
        CATransaction.begin()
        CATransaction.setCompletionBlock { ring.removeFromSuperlayer() }
        ring.add(group, forKey: "ring")
        CATransaction.commit()
    }

    /// The outline from the tip, as shares of the arrow's height: the shape of Dot's pointer on the Mac (`desktop/pointer.py`).
    private static let outline: [CGPoint] = [
        CGPoint(x: 0, y: 0), CGPoint(x: 0, y: 0.867), CGPoint(x: 0.214, y: 0.673), CGPoint(x: 0.357, y: 1), CGPoint(x: 0.5, y: 0.939),
        CGPoint(x: 0.357, y: 0.612), CGPoint(x: 0.643, y: 0.612),
    ]
}
