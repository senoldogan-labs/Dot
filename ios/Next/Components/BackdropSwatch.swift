import SwiftUI

/// One background's small live preview in Voice settings (item 2767): the background, its name at its foot, and a ring
/// round the one chosen. It moves only while `moving` (the app on the screen, Reduce Motion off) and while at least a
/// little of it is scrolled into view, so that the previews below the sheet's fold at its medium height draw nothing.
struct BackdropSwatch: View {
    let background: TalkBackground
    let chosen: Bool
    let moving: Bool
    @State private var shown: Bool = false

    var body: some View {
        Color.clear
            .aspectRatio(3.0 / 4.0, contentMode: .fit)
            .overlay { CallBackdrop(background: background, moving: moving && shown, speed: 4, framesPerSecond: 15) }
            .overlay(alignment: .bottom) { label }
            .clipShape(RoundedRectangle(cornerRadius: Radius.inner))
            .overlay {
                if chosen { RoundedRectangle(cornerRadius: Radius.inner).strokeBorder(Tone.action, lineWidth: 2.5) }
            }
            .contentShape(Rectangle())
            .onScrollVisibilityChange(threshold: 0.05) { visible in shown = visible }
    }

    private var label: some View {
        Text(background.title).textRole(.caption).lineLimit(1).minimumScaleFactor(0.7)
            .foregroundStyle(background == .plain ? Tone.text : Color.white)
            .padding(.top, Space.s).padding(.bottom, Space.xxs).padding(.horizontal, 2)
            .frame(maxWidth: .infinity)
            .background {
                if background != .plain {
                    LinearGradient(colors: [Color.clear, Color.black.opacity(0.7)], startPoint: .top, endPoint: .bottom)
                }
            }
    }
}
