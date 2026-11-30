import HearthKit
import SwiftUI

/// Every key Hearth answers to, in one window: Help > Keyboard Shortcuts.
struct KeysWindow: View {
    static let id = "keys"

    /// The places of the books, in the sidebar's order, which Command and their number open.
    static let places: [(name: String, place: Place)] = [
        ("Overview", .overview), ("Review", .review), ("Transactions", .transactions),
        ("Holdings", .holdings), ("Statements", .statements), ("Accounts", .accounts),
    ]

    private struct Group: Identifiable {
        let title: String
        let keys: [(keys: String, does: String)]
        var id: String { title }
    }

    private var groups: [Group] {
        [
            Group(
                title: "Going places",
                keys: [("\u{2318}[", "Back"), ("\u{2318}]", "Forward")]
                    + Self.places.enumerated().map { ("\u{2318}\($0.offset + 1)", $0.element.name) }
                    + StatementsModel.Tab.allCases.enumerated().map {
                        ("\u{2325}\u{2318}\($0.offset + 1)", "Statements: \($0.element.title)")
                    }),
            Group(
                title: "The sidebar and lists",
                keys: [
                    ("\u{2191} \u{2193}", "Choose the place, or the row, above or below"),
                    ("\u{2192}  \u{21E5}", "From the sidebar into the list, on its first row"),
                    ("\u{2190}  \u{21E7}\u{21E5}", "From a list back to the sidebar; in a tree, from a closed row at its top"),
                    ("\u{21E5}", "From a list to what is beside it"),
                    ("Return", "Open the chosen account, or a statement row's transactions"),
                    ("Space", "Show or hide the chosen transaction's sides"),
                ]),
            Group(
                title: "Trees: Accounts, and the statements' accounts",
                keys: [
                    ("\u{2192}", "Open the chosen row"),
                    ("\u{2190}", "Close the chosen row, or go up to the row it is beneath"),
                ]),
            Group(
                title: "Accounts",
                keys: [
                    ("Return", "Open the chosen account, or open or close a group or a place"),
                    ("\u{2318}F", "Filter the accounts by name or ledger path"),
                    ("\u{2193} in the filter", "Into the accounts, on the first"),
                    ("Esc in the filter", "Clear it, back to the accounts"),
                ]),
            Group(
                title: "Review, while the queue has the keyboard",
                keys: [
                    ("\u{2191} \u{2193}", "Previous or next"),
                    ("Return", "Accept, or open a group that is not one decision"),
                    ("C", "Choose another category"),
                    ("X", "Exclude: not a transaction"),
                    ("S", "Skip"),
                    ("\u{2318}Z", "Undo the last decision"),
                ]),
        ]
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                ForEach(groups) { group in
                    VStack(alignment: .leading, spacing: 6) {
                        Text(group.title)
                            .font(.headline)
                            .foregroundStyle(Palette.ink)
                        Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 5) {
                            ForEach(Array(group.keys.enumerated()), id: \.offset) { _, key in
                                GridRow {
                                    Text(key.keys)
                                        .font(.system(size: 13, design: .rounded).monospacedDigit())
                                        .foregroundStyle(Palette.ink)
                                        .frame(minWidth: 64, alignment: .leading)
                                    Text(key.does)
                                        .foregroundStyle(Palette.ink2)
                                }
                            }
                        }
                        .font(.system(size: 13))
                    }
                }
            }
            .padding(24)
        }
        .frame(width: 460, height: 640)
        .background(Palette.surface)
        .accessibilityIdentifier("keys.window")
    }
}
