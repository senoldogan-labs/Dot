#if DEBUG
    import SwiftUI
    import UIKit

    /// Two paused, local pictures. No feed starts and no control is requested.
    struct RunSwitchSample: View {
        @State private var follow: LiveFollow = RunSwitchSample.sample("Amber")

        var body: some View {
            let facts = LiveRunFacts(
                run: follow.run, surface: .browser, active: true, hold: .free, action: nil, workCall: nil, workWords: nil,
                helper: follow.run, choices: [])
            let menu = ["Amber", "Blue"].map { name in
                LiveMenuItem(id: name, title: name, chosen: follow.run == name, action: { follow = Self.sample(name) })
            }
            RunLiveScreen(follow: follow, facts: facts, menu: menu, close: {})
        }

        private static func sample(_ name: String) -> LiveFollow {
            let follow = LiveFollow(run: name, surface: .browser)
            let size = CGSize(width: 128, height: 80)
            follow.cast?.picture.image = UIGraphicsImageRenderer(size: size).image { context in
                (name == "Amber" ? UIColor.orange : UIColor.blue).setFill()
                context.fill(CGRect(origin: .zero, size: size))
            }
            return follow
        }
    }
#endif
