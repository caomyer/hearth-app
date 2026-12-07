import HearthKit
import SwiftUI

/// Every key Hearth answers to, in one window: Help > Keyboard Shortcuts.
struct KeysWindow: View {
    static let id = "keys"

    /// The places of the books Command and their number open, each on the key it has always
    /// had; Spending and Categories, which are not built yet, have none.
    static let places: [(name: String, place: Place)] = [
        Place.overview, .review, .transactions, .holdings, .statements, .accounts,
    ].map { ($0.name, $0) }

    /// The keys that matter most, as Settings lists them beside its way to every key: each one
    /// a key the app answers to, said as the menus say what it does.
    static let essentials: [(keys: String, does: String)] = [
        ("\u{2318}1 to \u{2318}\(places.count)", "Each place, as the Go menu has them"),
        ("\u{2318}[ and \u{2318}]", "Back and forward"),
        ("\u{2318}F", "Filter accounts, or find a merchant"),
        ("\u{2318},", "Settings"),
        ("Return", "Accept, in Review"),
        ("C", "Type a category, in Review"),
        ("J and K", "Next and previous, in Review"),
        ("U or \u{2318}Z", "Undo the last decision, in Review"),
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
                        ("\u{2325}\u{2318}\($0.offset + 1)", "Reports: \($0.element.title)")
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
                title: "Trees: Accounts, and the reports' accounts",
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
        ]
            + ReviewKeyMap.groups.map { group in
                Group(
                    title: "Review: \(group.title.lowercased())",
                    keys: group.keys.map { ($0.keys.joined(separator: " "), $0.long) })
            }
            + [Group(title: "Review: closing", keys: [("esc", "Close what is open, never undo")])]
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
