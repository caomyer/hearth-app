import HearthKit
import SwiftUI

/// Pieces the bodies of Investments, Accounts, Transactions and Reports share beyond the frame
/// (`Frame.swift`): who the members are, for the owner pill's colours, and a gain's colour.

extension Desk {
    /// The household's members, the viewer first, as the owner pill colours their marks: the
    /// parts Home's net worth adds up that are a member's own, never the joint accounts.
    var members: [String] {
        let parts = overview.content?.netWorth.parts ?? []
        return parts.filter { $0.yours && !$0.joint }.map(\.name)
            + parts.filter { !$0.yours && !$0.joint }.map(\.name)
    }
}

/// The small button a screen's head offers its one main action with, beside `SmallButtonStyle`'s
/// others: the accent's ground.
struct SmallPrimaryButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12, weight: .semibold))
            .foregroundStyle(isEnabled ? Palette.onAccent : Palette.ink3)
            .lineLimit(1)
            .fixedSize()
            .padding(.horizontal, 10)
            .frame(height: 24)
            .background(
                RoundedRectangle(cornerRadius: 6)
                    .fill(isEnabled ? Palette.accent : Palette.line)
                    .opacity(configuration.isPressed ? 0.85 : 1))
            .contentShape(RoundedRectangle(cornerRadius: 6))
    }
}

/// A gain's colour, good or bad for the household, once its sign has said which.
enum GainColour {
    static func of(_ gain: Money) -> Color {
        switch Figures.gainDirection(gain) {
        case .up: Palette.favourable
        case .down: Palette.unfavourable
        case .none: Palette.ink2
        }
    }

    static func of(_ direction: Figures.Direction) -> Color {
        switch direction {
        case .up: Palette.favourable
        case .down: Palette.unfavourable
        case .none: Palette.ink2
        }
    }
}
