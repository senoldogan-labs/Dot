import SwiftUI

/// The capture view of "Show Dot" (item 2844), over the call screen while the camera is on: the rear camera's picture
/// full screen, a close button, and a shutter. One press takes the one photo, and the view goes away as the photo goes to
/// the Mac. The call goes on under it: the microphone and the voice are Talk's, and this view touches neither.
struct ShowDotView: View {
    let showDot: ShowDot

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            ShowDotPreview(camera: showDot.camera)
                .ignoresSafeArea()
                .accessibilityHidden(true)
            VStack {
                top
                Spacer()
                shutter
                    .padding(.bottom, Space.xxl)
            }
            .padding(.horizontal, Space.gutter)
        }
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(.isModal)
        .accessibilityIdentifier("showdot.view")
    }

    private var top: some View {
        HStack(alignment: .top) {
            Button { showDot.stop(.closed) } label: {
                Image(pen: "xmark")
                    .font(.system(.title3, weight: .semibold))
                    .foregroundStyle(.white)
                    .frame(width: 44, height: 44)
                    .background(.black.opacity(0.45), in: Circle())
                    .contentShape(Circle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(String(localized: "Close the camera", comment: "Show Dot: the capture view's close button; VoiceOver label"))
            .accessibilityIdentifier("showdot.close")
            Spacer(minLength: Space.m)
            Text(String(localized: "Point the camera at what you want Dot to see.", comment: "Show Dot: the line over the capture view"))
                .textRole(.label)
                .foregroundStyle(.white)
                .multilineTextAlignment(.trailing)
                .padding(.horizontal, Space.s)
                .padding(.vertical, Space.xs)
                .background(.black.opacity(0.45), in: RoundedRectangle(cornerRadius: Radius.inner))
        }
        .padding(.top, Space.xs)
    }

    private var shutter: some View {
        Button { showDot.shutter() } label: {
            Circle()
                .fill(.white)
                .frame(width: 64, height: 64)
                .padding(Space.xxs + 1)
                .overlay { Circle().strokeBorder(.white, lineWidth: 3) }
                .opacity(showDot.ready && showDot.phase == .previewing ? 1 : 0.4)
        }
        .buttonStyle(.plain)
        .disabled(!showDot.ready || showDot.phase != .previewing)
        .sensoryFeedback(.impact(weight: .medium), trigger: showDot.phase == .taking)
        .accessibilityLabel(String(localized: "Take the photo", comment: "Show Dot: the shutter button; VoiceOver label"))
        .accessibilityIdentifier("showdot.shutter")
    }
}
