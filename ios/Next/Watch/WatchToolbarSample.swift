#if DEBUG
    import SwiftUI
    import UIKit

    /// A synthetic live frame with a switch for the viewer's reading input, not the phone's VoiceOver setting.
    struct WatchToolbarSample: View {
        @State private var reading: Bool = false
        @State private var picture = UIView()

        var body: some View {
            LiveViewer(
                title: "Sample", state: .live, voiceOver: reading, status: "Live", connecting: "", retry: {}, picture: picture,
                pictureSize: CGSize(width: 16, height: 10), control: nil, fitToken: 0,
                menu: [LiveMenuItem(id: "one", title: "Sample", chosen: true, action: {})], menuLabel: "Choose run", close: {}
            ) {
                Button(action: { reading.toggle() }) { Text(verbatim: "Toggle fixture reader") }
                    .accessibilityIdentifier("sample.reader")
            }
        }
    }
#endif
