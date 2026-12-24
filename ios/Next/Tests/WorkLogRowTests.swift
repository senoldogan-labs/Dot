import DotEngine
import SwiftUI
import UIKit
import XCTest

@testable import DotNext

/// Item 4151: at the accessibility sizes a command's line wraps in full, so a long one is not cut at four lines.
@MainActor
final class WorkLogRowTests: XCTestCase {
    func testALongCommandWrapsInFullAtAX3() {
        let command: String =
            "pnpm vitest run --reporter=verbose --coverage --watch=false src/pages/booking.test.tsx src/pages/checkout.test.tsx"
        let entry: ToolEntry = ToolEntry(
            id: "c", tool: "shell", kind: .command, target: command, args: "", output: "ok", state: .done, images: [],
            startedAt: 0, endedAt: 1, waitsAwayUpTo: nil)
        let height: CGFloat = measured(WorkToolRow(entry: entry), width: 320, size: .accessibility3).height
        let line: CGFloat = TypeRole.footnote.scaled(at: .accessibility3).lineHeight
        XCTAssertGreaterThan(height, line * 4 + 8, "AX3: a long command is not cut at four lines, height \(height) line \(line)")
    }

    private func measured<V: View>(_ view: V, width: CGFloat, size: DynamicTypeSize) -> CGSize {
        let host: UIHostingController<AnyView> = UIHostingController(rootView: AnyView(view.dynamicTypeSize(size)))
        return host.sizeThatFits(in: CGSize(width: width, height: CGFloat.greatestFiniteMagnitude))
    }
}
