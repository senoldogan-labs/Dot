import DotEngine
import SwiftUI
import UIKit

extension Notification.Name {
    /// The owner shook the iPhone (item 3138); the object is the window that felt it.
    static let dotShake: Notification.Name = Notification.Name("dev.dotagent.shake")
}

extension UIWindow {
    /// A shake, which UIKit hands the window and SwiftUI never sees: told to the report as a notification (item 3138).
    override open func motionEnded(_ motion: UIEvent.EventSubtype, with event: UIEvent?) {
        if motion == .motionShake {
            NotificationCenter.default.post(name: .dotShake, object: self)
        }
        super.motionEnded(motion, with: event)
    }
}

/// One picture of a report: the JPEG that is sent, and the image its thumbnail draws.
struct ReportPicture: Identifiable {
    let id: UUID
    let jpeg: Data
    let image: UIImage
}

/// The report being written (item 3138). It outlives the sheet: the owner closes it, goes to another screen, shakes
/// again, and that screen is added to the same report, until it is sent or thrown away.
@MainActor
@Observable
final class ReportDraft {
    var pictures: [ReportPicture] = []
    var text: String = ""
    var shown: Bool = false
    var sending: Bool = false
    var sent: ProblemReportView?
    var failure: String?

    var isFull: Bool { pictures.count >= maxReportPictures }

    func add(jpeg: Data) {
        guard !isFull, let image: UIImage = UIImage(data: jpeg) else { return }
        pictures.append(ReportPicture(id: UUID(), jpeg: jpeg, image: image))
    }

    func remove(_ id: UUID) {
        pictures.removeAll { $0.id == id }
    }

    func discard() {
        pictures = []
        text = ""
        failure = nil
        sent = nil
        shown = false
    }

    /// Sends the report through `api`; once kept, the draft is emptied and the id is shown.
    func send(api: DaemonAPI, screen: String) async {
        guard !sending else { return }
        sending = true
        failure = nil
        let app: ReportApp = ReportApp(
            version: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?",
            build: Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?",
            system: "iOS \(UIDevice.current.systemVersion)",
            model: hardwareModel())
        do {
            let kept: ProblemReportView = try await api.sendReport(
                text: text, screen: screen, app: app, jpegs: pictures.map(\.jpeg))
            pictures = []
            text = ""
            sent = kept
        } catch {
            failure = error.description
        }
        sending = false
    }
}

/// `iPhone18,2`: the phone's model as the hardware names it.
func hardwareModel() -> String {
    var info: utsname = utsname()
    uname(&info)
    return withUnsafeBytes(of: &info.machine) { raw in
        String(decoding: raw.prefix { $0 != 0 }, as: UTF8.self)
    }
}

/// A JPEG of what `window` shows now, as the owner sees it, before the report's sheet covers it.
@MainActor
func screenJPEG(_ window: UIWindow) -> Data? {
    let renderer: UIGraphicsImageRenderer = UIGraphicsImageRenderer(bounds: window.bounds)
    let image: UIImage = renderer.image { _ in
        window.drawHierarchy(in: window.bounds, afterScreenUpdates: false)
    }
    return image.jpegData(compressionQuality: 0.8)
}

/// Shake to report a problem (item 3138): a shake takes a picture of the screen, adds it to the draft and opens the
/// report. A shake while the report is open adds nothing (it would picture the report itself).
struct ShakeToReport: ViewModifier {
    @Environment(AppModel.self) private var model: AppModel
    @AppStorage(PrefKey.shakeToReport) private var enabled: Bool = true
    @State private var draft: ReportDraft = ReportDraft()

    func body(content: Content) -> some View {
        content
            .onReceive(NotificationCenter.default.publisher(for: .dotShake)) { note in
                guard enabled, !draft.shown, let window: UIWindow = note.object as? UIWindow else { return }
                if let jpeg: Data = screenJPEG(window) { draft.add(jpeg: jpeg) }
                draft.sent = nil
                draft.shown = true
            }
            .sheet(isPresented: Binding(get: { draft.shown }, set: { draft.shown = $0 })) {
                ReportSheet(draft: draft, api: model.engine?.api)
            }
    }
}
