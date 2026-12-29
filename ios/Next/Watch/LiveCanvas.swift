import AVFoundation
import CoreMedia
import DotEngine
import SwiftUI
import Synchronization
import UIKit

// The live picture's stage (items 1838-1840): the Mac's screen decoded by the phone's own H.264 decoder, or a run's
// browser tab as JPEG frames, fitted to the stage, zoomed with two fingers and panned, and, while the owner holds the
// run, turned into the page's input (a tap clicks, a drag scrolls, a press held drags).

/// Draws H.264 frames of the live stream on its display layer. Fed by one reader at a time (`PictureTurn`); the layer's
/// renderer takes sample buffers from any thread.
final class VideoPicture: UIView {
    override class var layerClass: AnyClass { AVSampleBufferDisplayLayer.self }
    var displayLayer: AVSampleBufferDisplayLayer {
        guard let layer = layer as? AVSampleBufferDisplayLayer else { preconditionFailure("the layer class is AVSampleBufferDisplayLayer") }
        return layer
    }

    /// Told how many pixels of the phone's screen the picture's longest side is drawn at on a canvas that zooms it, and
    /// 0 once no canvas draws it (the mini player, a closed viewer), only when that changes.
    var onShown: ((Double) -> Void)?
    private var shownLongestSide: Double = 0

    func shown(longestSide: Double) {
        guard longestSide != shownLongestSide else { return }
        shownLongestSide = longestSide
        onShown?(longestSide)
    }

    override func didMoveToSuperview() {
        super.didMoveToSuperview()
        if !(superview is LiveCanvas) { shown(longestSide: 0) }
    }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        if window == nil { shown(longestSide: 0) } else { superview?.setNeedsLayout() }
    }

    override init(frame: CGRect) {
        super.init(frame: frame)
        displayLayer.videoGravity = .resizeAspect
        backgroundColor = .black
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { preconditionFailure("not made from a storyboard") }
}

/// Why a frame could not be drawn: the stream's configuration or a frame is not one the decoder takes.
struct VideoFeedError: Error, CustomStringConvertible {
    let description: String
}

/// Which of a feed's streams draws on its picture (item 4125): a newer one takes it with its first key frame, and an
/// older one draws nothing from then on, so that two never feed one decoder.
final class PictureTurn: Sendable {
    private struct Turn {
        var holder: Int = 0
        /// No stream up to this number may take the picture any more. Streams are numbered as they are opened.
        var barred: Int = 0
    }

    private let turn: Mutex<Turn> = Mutex(Turn())

    /// Runs `body` when `stream` has the picture, or takes it with this `key` frame; false when it is not its to draw.
    /// One whose `body` fails has not taken it: the stream before it goes on.
    func draw(stream: Int, key: Bool, _ body: () throws(VideoFeedError) -> Void) throws(VideoFeedError) -> Bool {
        try turn.withLock { (turn: inout Turn) throws(VideoFeedError) -> Bool in
            let takes: Bool = key && stream > turn.holder && stream > turn.barred
            guard takes || stream == turn.holder else { return false }
            try body()
            turn.holder = stream
            return true
        }
    }

    /// Keeps a stream that has not drawn yet from ever drawing; false when the picture is its own already.
    func bar(_ stream: Int) -> Bool {
        turn.withLock { turn in
            guard turn.holder != stream else { return false }
            turn.barred = max(turn.barred, stream)
            return true
        }
    }

    /// Ends every stream up to `stream`, the one that has the picture too: a frame of theirs that is still on its way
    /// draws nothing.
    func retire(upTo stream: Int) {
        turn.withLock { turn in
            turn.holder = 0
            turn.barred = max(turn.barred, stream)
        }
    }
}

/// Turns the stream's frames into sample buffers for the layer: the decoder's format from each key frame's `avcC`, each
/// frame shown at once (no clock: the newest frame is the screen now). Used by one reader's task only.
final class H264Feeder: @unchecked Sendable {
    private let renderer: AVSampleBufferVideoRenderer
    private var format: CMVideoFormatDescription?
    private var record: Data = Data()

    init(renderer: AVSampleBufferVideoRenderer) {
        self.renderer = renderer
    }

    /// Draws `frame`; returns the picture's size in pixels when a key frame (re)configured the decoder.
    func feed(_ frame: LiveFrame) throws(VideoFeedError) -> CGSize? {
        var data: Data = frame.payload
        var configured: CGSize?
        if frame.kind == .key {
            guard let split = splitKeyPayload(frame.payload) else { throw VideoFeedError(description: "a key frame shorter than it says") }
            data = split.frame
            if split.avcc != record {
                format = try Self.format(of: split.avcc)
                record = split.avcc
                renderer.flush()
                if let format {
                    let dimensions: CMVideoDimensions = CMVideoFormatDescriptionGetDimensions(format)
                    configured = CGSize(width: Int(dimensions.width), height: Int(dimensions.height))
                }
            }
        }
        // A delta before the first key frame has nothing to be decoded against.
        guard let format else { return nil }
        if renderer.status == .failed {
            // A decoder that failed (the app was away) starts again at the next key frame.
            renderer.flush()
            guard frame.kind == .key else { return configured }
        }
        renderer.enqueue(try Self.sample(data, format: format))
        return configured
    }

    private static func format(of record: Data) throws(VideoFeedError) -> CMVideoFormatDescription {
        guard let configuration: AVCConfiguration = avcConfiguration(record) else { throw VideoFeedError(description: "an avcC record the app cannot read") }
        let sets: [Data] = configuration.sequenceSets + configuration.pictureSets
        let joined: Data = sets.reduce(Data(), +)
        var made: CMVideoFormatDescription?
        let status: OSStatus = joined.withUnsafeBytes { (raw: UnsafeRawBufferPointer) -> OSStatus in
            guard let base: UnsafePointer<UInt8> = raw.bindMemory(to: UInt8.self).baseAddress else { return -1 }
            var offset: Int = 0
            var pointers: [UnsafePointer<UInt8>] = []
            for set in sets {
                pointers.append(base + offset)
                offset += set.count
            }
            return CMVideoFormatDescriptionCreateFromH264ParameterSets(
                allocator: kCFAllocatorDefault, parameterSetCount: sets.count, parameterSetPointers: pointers, parameterSetSizes: sets.map(\.count),
                nalUnitHeaderLength: Int32(configuration.nalLengthSize), formatDescriptionOut: &made)
        }
        guard status == noErr, let made else { throw VideoFeedError(description: "the decoder refused the stream's configuration (\(status))") }
        return made
    }

    private static func sample(_ data: Data, format: CMVideoFormatDescription) throws(VideoFeedError) -> CMSampleBuffer {
        var block: CMBlockBuffer?
        var status: OSStatus = CMBlockBufferCreateWithMemoryBlock(
            allocator: kCFAllocatorDefault, memoryBlock: nil, blockLength: data.count, blockAllocator: kCFAllocatorDefault, customBlockSource: nil,
            offsetToData: 0, dataLength: data.count, flags: 0, blockBufferOut: &block)
        guard status == noErr, let block else { throw VideoFeedError(description: "no memory for a frame (\(status))") }
        status = data.withUnsafeBytes { (raw: UnsafeRawBufferPointer) -> OSStatus in
            guard let base: UnsafeRawPointer = raw.baseAddress else { return -1 }
            return CMBlockBufferReplaceDataBytes(with: base, blockBuffer: block, offsetIntoDestination: 0, dataLength: data.count)
        }
        guard status == noErr else { throw VideoFeedError(description: "a frame could not be copied (\(status))") }
        var sample: CMSampleBuffer?
        var size: Int = data.count
        status = CMSampleBufferCreateReady(
            allocator: kCFAllocatorDefault, dataBuffer: block, formatDescription: format, sampleCount: 1, sampleTimingEntryCount: 0, sampleTimingArray: nil,
            sampleSizeEntryCount: 1, sampleSizeArray: &size, sampleBufferOut: &sample)
        guard status == noErr, let sample else { throw VideoFeedError(description: "a frame could not be made a sample (\(status))") }
        if let attachments: CFArray = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: true), CFArrayGetCount(attachments) > 0 {
            let first: CFMutableDictionary = unsafeBitCast(CFArrayGetValueAtIndex(attachments, 0), to: CFMutableDictionary.self)
            CFDictionarySetValue(
                first, Unmanaged.passUnretained(kCMSampleAttachmentKey_DisplayImmediately).toOpaque(), Unmanaged.passUnretained(kCFBooleanTrue).toOpaque())
        }
        return sample
    }
}

/// What the owner's touches on a held picture become: a run's page (`RunControl`) or the Mac (`MacControl`).
@MainActor
protocol CanvasControl: AnyObject {
    /// How long a finger rests before it is a press.
    var pressSeconds: TimeInterval { get }
    /// What VoiceOver says of the picture while it is held.
    var spokenHint: String { get }
    /// The canvas whose touches come here from now on, to be told where the pointer is.
    func attached(to canvas: LiveCanvas)
    func tap(at place: PictureFraction, clicks: Int)
    func scroll(by points: CGVector, at place: PictureFraction, drawnWidth: CGFloat)
    /// The finger left the scroll at `velocity`, points a second of the picture.
    func scrollEnded(velocity: CGVector, at place: PictureFraction, drawnWidth: CGFloat)
    /// `travel` is how far the finger is from where it was pressed, in points of the screen.
    func press(_ phase: UIGestureRecognizer.State, at place: PictureFraction, travel: CGFloat)
    /// A tap with two fingers.
    func secondTap(at place: PictureFraction)
}

/// A page's: it has no pointer of the phone's, no scroll that runs out and no second button.
extension CanvasControl {
    var pressSeconds: TimeInterval { 0.45 }
    var spokenHint: String {
        String(localized: "You control this page.", comment: "VoiceOver hint: the owner holds the run's page and touches go to it")
    }
    func attached(to canvas: LiveCanvas) {}
    func scrollEnded(velocity: CGVector, at place: PictureFraction, drawnWidth: CGFloat) {}
    func secondTap(at place: PictureFraction) {}
}

/// The pointer over the picture: a ring that reads on a light and on a dark window.
private final class PointerMark: UIView {
    init() {
        super.init(frame: CGRect(x: 0, y: 0, width: 22, height: 22))
        isUserInteractionEnabled = false
        layer.cornerRadius = 11
        layer.borderWidth = 2.5
        layer.borderColor = UIColor.white.cgColor
        layer.shadowColor = UIColor.black.cgColor
        layer.shadowOpacity = 0.9
        layer.shadowRadius = 1.5
        layer.shadowOffset = .zero
        backgroundColor = UIColor.black.withAlphaComponent(0.12)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { preconditionFailure("not made from a storyboard") }

    /// The ring answers a press: it grows back from small, or under Reduce Motion only its fill flashes.
    func pulse() {
        if !UIAccessibility.isReduceMotionEnabled { transform = CGAffineTransform(scaleX: 0.6, y: 0.6) }
        backgroundColor = UIColor.white.withAlphaComponent(0.6)
        UIView.animate(withDuration: 0.22, delay: 0, options: [.allowUserInteraction, .beginFromCurrentState]) {
            self.transform = .identity
            self.backgroundColor = UIColor.black.withAlphaComponent(0.12)
        }
    }
}

/// A scroll view that fits its picture, zooms it from 1x to 5x (two fingers, or a double tap while only watched), keeps
/// it centred, and while `control` is set hands one finger's taps, drags and presses to it.
final class LiveCanvas: UIScrollView, UIScrollViewDelegate {
    let picture: UIView
    /// The picture's own size in pixels: the drawn rect keeps its aspect.
    var pictureSize: CGSize = CGSize(width: 16, height: 10) {
        didSet { if pictureSize != oldValue { setNeedsLayout() } }
    }
    weak var control: (any CanvasControl)? {
        didSet { controlChanged() }
    }
    /// What VoiceOver reads after the picture's name, before the zoom: the title and status, or the host (item 3969).
    var spokenValue: String = "" {
        didSet { if spokenValue != oldValue { updateSpokenValue() } }
    }
    /// A tap while only watched (the chrome shows or hides).
    var onWatchTap: (() -> Void)?

    private var fitted: CGSize = .zero
    private var laidOut: CGSize = .zero
    private var lastTap: (at: Date, point: CGPoint, clicks: Int)?
    private let watchTap: UITapGestureRecognizer = UITapGestureRecognizer()
    private let zoomTap: UITapGestureRecognizer = UITapGestureRecognizer()
    private let controlTap: UITapGestureRecognizer = UITapGestureRecognizer()
    private let controlDrag: UIPanGestureRecognizer = UIPanGestureRecognizer()
    private let controlPress: UILongPressGestureRecognizer = UILongPressGestureRecognizer()
    private let controlSecond: UITapGestureRecognizer = UITapGestureRecognizer()
    private var pressedAt: CGPoint = .zero
    /// The pointer of a trackpad under the picture, drawn here at once: the Mac's own comes with the picture, later.
    private let pointer: PointerMark = PointerMark()
    private var pointerPlace: PictureFraction?

    init(picture: UIView) {
        self.picture = picture
        super.init(frame: .zero)
        delegate = self
        minimumZoomScale = 1
        maximumZoomScale = 5
        bouncesZoom = true
        showsVerticalScrollIndicator = false
        showsHorizontalScrollIndicator = false
        contentInsetAdjustmentBehavior = .never
        decelerationRate = .fast
        backgroundColor = .black
        // The picture may come from a canvas or a mini player that showed it before (a screen that changed its layout):
        // their touches, zoom and resizing are not this one's.
        picture.gestureRecognizers?.forEach(picture.removeGestureRecognizer)
        picture.transform = .identity
        picture.autoresizingMask = []
        addSubview(picture)
        zoomTap.numberOfTapsRequired = 2
        zoomTap.addTarget(self, action: #selector(zoomTapped(_:)))
        watchTap.require(toFail: zoomTap)
        watchTap.addTarget(self, action: #selector(watchTapped))
        controlTap.addTarget(self, action: #selector(controlTapped(_:)))
        controlDrag.maximumNumberOfTouches = 1
        controlDrag.addTarget(self, action: #selector(controlDragged(_:)))
        controlPress.addTarget(self, action: #selector(controlPressed(_:)))
        controlDrag.require(toFail: controlPress)
        controlSecond.numberOfTouchesRequired = 2
        controlSecond.addTarget(self, action: #selector(controlSecondTapped(_:)))
        for recognizer in [watchTap, zoomTap, controlTap, controlDrag, controlPress, controlSecond] { picture.addGestureRecognizer(recognizer) }
        pointer.isHidden = true
        addSubview(pointer)
        picture.isUserInteractionEnabled = true
        // The picture itself is what VoiceOver stops at (item 3969), as in `ZoomableImage`: the label and hint sat on
        // this scroll view, which is no accessibility element, so they were never read. The value (status, frames a
        // second, the zoom) changes under the finger, so it is marked as updating frequently.
        picture.isAccessibilityElement = true
        picture.accessibilityLabel = String(localized: "Live picture", comment: "VoiceOver: the live picture of the Mac's screen or Dot's browser")
        picture.accessibilityTraits = [.image, .updatesFrequently]
        picture.accessibilityIdentifier = "live.picture"
        picture.accessibilityCustomActions = [
            UIAccessibilityCustomAction(
                name: String(localized: "Zoom in", comment: "VoiceOver action: zooms the live picture in"), target: self, selector: #selector(zoomIn)),
            UIAccessibilityCustomAction(
                name: String(localized: "Zoom out", comment: "VoiceOver action: zooms the live picture out"), target: self, selector: #selector(zoomOut)),
        ]
        updateSpokenValue()
        controlChanged()
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { preconditionFailure("not made from a storyboard") }

    private func controlChanged() {
        let controlling: Bool = control != nil
        watchTap.isEnabled = !controlling
        zoomTap.isEnabled = !controlling
        controlTap.isEnabled = controlling
        controlDrag.isEnabled = controlling
        controlPress.isEnabled = controlling
        controlSecond.isEnabled = controlling
        if let control {
            controlPress.minimumPressDuration = control.pressSeconds
            control.attached(to: self)
            // The page is the owner's: Dot's pointer is no longer on it.
            (picture as? CastPicture)?.hidePointer()
        } else {
            show(pointer: nil)
        }
        // While the page is used, one finger is the page's: the picture moves with two.
        panGestureRecognizer.minimumNumberOfTouches = controlling ? 2 : 1
        sayHint()
    }

    /// The picture's VoiceOver hint. The zoom hint is only for watching: while the page is held, touches go to the page,
    /// not the picture. This runs on every SwiftUI update and when the control's picture goes stale or comes back, so an
    /// unchanged hint is not rewritten under VoiceOver's finger.
    func sayHint() {
        let hint: String = control?.spokenHint
            ?? String(localized: "Pinch to zoom, double-tap to zoom in", comment: "VoiceOver hint: how to zoom the live picture")
        if picture.accessibilityHint != hint { picture.accessibilityHint = hint }
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        // A picture another view took (the mini player, as this screen closes and turns upright) is that view's to lay out.
        guard picture.superview === self else { return }
        guard bounds.width > 0, bounds.height > 0, pictureSize.width > 0, pictureSize.height > 0 else { return }
        let scale: CGFloat = min(bounds.width / pictureSize.width, bounds.height / pictureSize.height)
        let size: CGSize = CGSize(width: (pictureSize.width * scale).rounded(), height: (pictureSize.height * scale).rounded())
        if size != fitted {
            // The keyboard takes height, not width: the picture stays as large as it was and shows the pointer's place,
            // rather than shrink to a stamp above it.
            let shrunk: Bool = control != nil && bounds.width == laidOut.width && fitted.width > 0
            let zoom: CGFloat = shrunk ? min(max(zoomScale * fitted.width / size.width, minimumZoomScale), maximumZoomScale) : zoomScale
            fitted = size
            zoomScale = 1
            picture.frame = CGRect(origin: .zero, size: size)
            contentSize = size
            zoomScale = zoom
            centre()
            if let pointerPlace { reveal(pointerPlace) }
        }
        laidOut = bounds.size
        centre()
        placePointer()
        tellShown()
    }

    /// How large the picture is drawn now, told to a video picture: its feed reads more pixels for a larger one.
    private func tellShown() {
        guard let video = picture as? VideoPicture, picture.superview === self else { return }
        video.shown(longestSide: Double(max(fitted.width, fitted.height) * zoomScale * traitCollection.displayScale))
    }

    /// Where the pointer is, drawn over the picture; `nil` takes the mark away.
    func show(pointer place: PictureFraction?) {
        pointerPlace = place
        pointer.isHidden = place == nil
        placePointer()
    }

    /// The pointer pressed: the mark answers the finger before the Mac's picture can.
    func pulsePointer() { pointer.pulse() }

    /// Moves a zoomed picture so that `place` is in sight, a little inside the edge.
    func reveal(_ place: PictureFraction) {
        guard zoomScale > 1 else { return }
        let point: CGPoint = CGPoint(x: place.x * contentSize.width, y: place.y * contentSize.height)
        func offset(_ at: CGFloat, now: CGFloat, length: CGFloat, whole: CGFloat) -> CGFloat {
            let margin: CGFloat = min(56, length / 4)
            guard whole > length else { return now }
            return min(max(min(max(now, at - length + margin), at - margin), 0), whole - length)
        }
        contentOffset = CGPoint(
            x: offset(point.x, now: contentOffset.x, length: bounds.width, whole: contentSize.width),
            y: offset(point.y, now: contentOffset.y, length: bounds.height, whole: contentSize.height))
    }

    private func placePointer() {
        guard let pointerPlace else { return }
        pointer.center = CGPoint(x: pointerPlace.x * contentSize.width, y: pointerPlace.y * contentSize.height)
    }

    private func centre() {
        let horizontal: CGFloat = max(0, (bounds.width - contentSize.width) / 2)
        let vertical: CGFloat = max(0, (bounds.height - contentSize.height) / 2)
        contentInset = UIEdgeInsets(top: vertical, left: horizontal, bottom: vertical, right: horizontal)
    }

    func viewForZooming(in scrollView: UIScrollView) -> UIView? { picture }
    func scrollViewDidZoom(_ scrollView: UIScrollView) {
        centre()
        placePointer()
        updateSpokenValue()
        tellShown()
    }

    /// The picture's spoken value: the caller's words, then the zoom as a percentage of the fitted picture. With no
    /// words yet (the sign-in sheet's host before its first frame) there is no value at all: the label alone is read,
    /// never a bare percentage saying nothing of what the picture shows.
    private func updateSpokenValue() {
        guard !spokenValue.isEmpty else {
            picture.accessibilityValue = nil
            return
        }
        let zoom: String = Double(zoomScale).formatted(.percent.precision(.fractionLength(0)))
        picture.accessibilityValue = "\(spokenValue), \(zoom)"
    }

    // VoiceOver's zoom (item 3969): half again as much, or back by the same step, at once so the spoken percentage is
    // the new one. There is no VoiceOver tap or scroll on the page itself: a blind click at the centre would click
    // whatever happens to be there, so that path is left open rather than faked.
    @objc private func zoomIn() -> Bool {
        guard zoomScale < maximumZoomScale else { return false }
        setZoomScale(min(zoomScale * 1.5, maximumZoomScale), animated: false)
        return true
    }

    @objc private func zoomOut() -> Bool {
        guard zoomScale > minimumZoomScale else { return false }
        setZoomScale(max(zoomScale / 1.5, minimumZoomScale), animated: false)
        return true
    }

    /// Back to the whole picture.
    func fit() { setZoomScale(1, animated: !UIAccessibility.isReduceMotionEnabled) }

    private func fraction(_ point: CGPoint) -> PictureFraction? {
        let size: CGSize = picture.bounds.size
        guard size.width > 0, size.height > 0, picture.bounds.contains(point) else { return nil }
        return PictureFraction(x: Double(point.x / size.width), y: Double(point.y / size.height))
    }

    private func clampedFraction(_ point: CGPoint) -> PictureFraction {
        let size: CGSize = picture.bounds.size
        return PictureFraction(x: Double(min(max(point.x / max(size.width, 1), 0), 1)), y: Double(min(max(point.y / max(size.height, 1), 0), 1)))
    }

    @objc private func watchTapped() { onWatchTap?() }

    @objc private func zoomTapped(_ recognizer: UITapGestureRecognizer) {
        if zoomScale > 1.01 {
            fit()
        } else {
            let point: CGPoint = recognizer.location(in: picture)
            let scale: CGFloat = 2.5
            let size: CGSize = CGSize(width: bounds.width / scale, height: bounds.height / scale)
            let around: CGRect = CGRect(x: point.x - size.width / 2, y: point.y - size.height / 2, width: size.width, height: size.height)
            zoom(to: around, animated: !UIAccessibility.isReduceMotionEnabled)
        }
    }

    @objc private func controlTapped(_ recognizer: UITapGestureRecognizer) {
        let point: CGPoint = recognizer.location(in: picture)
        guard let place: PictureFraction = fraction(point) else { return }
        // A second tap soon after and near the first is a double click; the first already went as a click, as a mouse's
        // first click of a double does.
        let now: Date = .now
        var clicks: Int = 1
        if let lastTap, now.timeIntervalSince(lastTap.at) < 0.35, hypot(point.x - lastTap.point.x, point.y - lastTap.point.y) < 24 / zoomScale {
            clicks = min(lastTap.clicks + 1, 3)
        }
        lastTap = (now, point, clicks)
        control?.tap(at: place, clicks: clicks)
    }

    @objc private func controlDragged(_ recognizer: UIPanGestureRecognizer) {
        let place: PictureFraction = clampedFraction(recognizer.location(in: picture))
        switch recognizer.state {
        case .changed:
            let moved: CGPoint = recognizer.translation(in: picture)
            recognizer.setTranslation(.zero, in: picture)
            control?.scroll(by: CGVector(dx: moved.x, dy: moved.y), at: place, drawnWidth: picture.bounds.width)
        case .ended, .cancelled, .failed:
            let left: CGPoint = recognizer.state == .ended ? recognizer.velocity(in: picture) : .zero
            control?.scrollEnded(velocity: CGVector(dx: left.x, dy: left.y), at: place, drawnWidth: picture.bounds.width)
        default:
            break
        }
    }

    @objc private func controlSecondTapped(_ recognizer: UITapGestureRecognizer) {
        guard let place: PictureFraction = fraction(recognizer.location(in: picture)) else { return }
        control?.secondTap(at: place)
    }

    @objc private func controlPressed(_ recognizer: UILongPressGestureRecognizer) {
        let onScreen: CGPoint = recognizer.location(in: nil)
        if recognizer.state == .began { pressedAt = onScreen }
        control?.press(
            recognizer.state, at: clampedFraction(recognizer.location(in: picture)), travel: hypot(onScreen.x - pressedAt.x, onScreen.y - pressedAt.y))
    }
}

/// The canvas in SwiftUI: the picture view is the caller's (a `VideoPicture` or a `UIImageView`), kept across redraws.
struct LiveCanvasView: UIViewRepresentable {
    let picture: UIView
    let pictureSize: CGSize
    let control: (any CanvasControl)?
    /// What VoiceOver reads of the picture after its name, before the zoom (item 3969): no default, so a caller
    /// cannot leave the picture saying nothing of what it shows.
    let spokenValue: String
    let onWatchTap: () -> Void
    /// Changes to fit the picture again (a new run, the hold ended).
    let fitToken: Int

    final class Coordinator {
        var fitToken: Int = 0
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> LiveCanvas { LiveCanvas(picture: picture) }

    func updateUIView(_ canvas: LiveCanvas, context: Context) {
        canvas.pictureSize = pictureSize
        canvas.control = control
        canvas.spokenValue = spokenValue
        canvas.onWatchTap = onWatchTap
        if context.coordinator.fitToken != fitToken {
            context.coordinator.fitToken = fitToken
            canvas.fit()
        }
    }
}
