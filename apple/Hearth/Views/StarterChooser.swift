import HearthKit
import SwiftUI

/// The ways to start the household's categories, as the engine's `starters` answer says them
/// (`docs/categories.md`, "Starting from a set"; `.lavish/hearth-whole.html`, `#start/5`): each
/// way's label and summary to choose among, and beside them what the one picked makes, by
/// section and group, and which of the viewer's categories its map folds into its own.
///
/// It takes only the engine's answer and reports the pick through `selection`, starting
/// nothing itself, so Categories' "Start from a set" and the first run's "How you think about
/// spending" draw the same chooser. A way the engine does not offer is drawn but cannot be
/// picked; once the household has chosen, its choice is shown and nothing can be.
struct StarterChooser: View {
    let starters: Starters
    @Binding var selection: String?

    /// What the preview shows: the pick, else the way chosen, else the first offered.
    private var shown: Starters.Way? {
        selection.flatMap(starters.way) ?? starters.firstChoice.flatMap(starters.way)
    }

    var body: some View {
        HStack(alignment: .top, spacing: 18) {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(starters.ways) { way in
                    VStack(alignment: .leading, spacing: 4) {
                        WayChoice(
                            way: way, picked: shown?.key == way.key, chosen: starters.chosen == way.key,
                            open: starters.chosen == nil && way.offered
                        ) {
                            selection = way.key
                        }
                        // Why a way cannot be picked, in the engine's words, under it and not
                        // greyed with it so it reads. The way chosen already needs none.
                        if let why = way.whyNot, starters.chosen != way.key {
                            Text(why)
                                .font(.system(size: 11.5))
                                .foregroundStyle(Palette.ink2)
                                .fixedSize(horizontal: false, vertical: true)
                                .padding(.horizontal, 12)
                                .accessibilityIdentifier("starters.whyNot.\(way.key)")
                        }
                    }
                }
            }
            .frame(width: 232)
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("starters.ways")
            if let shown {
                WayPreview(way: shown)
            }
        }
        .onAppear {
            if selection == nil { selection = starters.firstChoice }
        }
    }
}

/// One way to start, as a card with its radio: picked, or chosen already, in the accent.
private struct WayChoice: View {
    let way: Starters.Way
    let picked: Bool
    let chosen: Bool
    /// Whether it may be picked: offered, while nobody has chosen.
    let open: Bool
    let pick: () -> Void

    var body: some View {
        Button(action: pick) {
            HStack(alignment: .center, spacing: 10) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(way.label)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(Palette.ink)
                    Text(way.summary)
                        .font(.system(size: 11.5))
                        .foregroundStyle(Palette.ink2)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                Radio(on: picked || chosen)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .background(
                RoundedRectangle(cornerRadius: 8).fill(picked && open ? Palette.accentBackground : Palette.surface))
            .overlay(
                RoundedRectangle(cornerRadius: 8)
                    .strokeBorder(picked && open ? Palette.accent : Palette.lineStrong, lineWidth: picked && open ? 1.5 : 1))
            .contentShape(RoundedRectangle(cornerRadius: 8))
            .opacity(open || chosen ? 1 : 0.5)
        }
        .buttonStyle(.plain)
        .disabled(!open)
        .accessibilityAddTraits(picked ? .isSelected : [])
        .accessibilityIdentifier("starters.way.\(way.key)")
    }
}

/// A radio's circle, filled when on.
private struct Radio: View {
    let on: Bool

    var body: some View {
        ZStack {
            Circle().strokeBorder(on ? Palette.accent : Palette.control, lineWidth: on ? 5 : 1.5)
                .background(Circle().fill(Palette.surface))
        }
        .frame(width: 16, height: 16)
        .accessibilityHidden(true)
    }
}

/// What a way makes: spending on the left, and income and what is not counted on the right,
/// each by its groups, then which of the viewer's categories it folds into its own.
private struct WayPreview: View {
    let way: Starters.Way

    private var spending: [Starters.Section] { way.sections.filter { $0.key == "spending" } }
    private var others: [Starters.Section] { way.sections.filter { $0.key != "spending" } }
    /// How tall the fade over the list's foot is.
    private let fade: CGFloat = 28

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline) {
                Text("Your categories")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(Palette.ink2)
                Spacer(minLength: 8)
                Text(way.label)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
            }
            .padding(.horizontal, 12)
            .frame(height: 32)
            .background(Palette.sunk)
            .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
            if way.sections.isEmpty && way.folds.isEmpty {
                // A way that makes nothing, as the household's own ledger: its summary, quietly.
                Text(way.summary)
                    .font(.system(size: 12.5))
                    .foregroundStyle(Palette.ink3)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(24)
                    .frame(maxWidth: .infinity)
                    .frame(height: 320)
            } else {
                ScrollView {
                    // Spending, the longest, on the left; on the right the rest, and under them
                    // what it folds in, where the shorter column leaves room for it whole.
                    HStack(alignment: .top, spacing: 16) {
                        column(spending)
                        VStack(alignment: .leading, spacing: 14) {
                            column(others)
                            if !way.folds.isEmpty {
                                folds
                            }
                        }
                        .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                    }
                    .padding(12)
                    // Room under the last row, so at the end of the list it clears the fade.
                    .padding(.bottom, fade - 12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                // More than fits scrolls, and its scroller shows it does.
                .scrollIndicators(.visible)
                // A row cut by the panel's edge fades out instead of sitting sliced on it.
                .overlay(alignment: .bottom) {
                    LinearGradient(
                        colors: [Palette.surface.opacity(0), Palette.surface],
                        startPoint: .top, endPoint: .bottom
                    )
                    .frame(height: fade)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
                }
                // As tall in every way, so picking another never moves the sheet's foot.
                .frame(height: 320)
            }
        }
        .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(Palette.surface))
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Palette.lineStrong, lineWidth: 1))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("starters.preview")
    }

    private func column(_ sections: [Starters.Section]) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            ForEach(sections) { section in
                VStack(alignment: .leading, spacing: 0) {
                    Text(section.label)
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(Palette.ink3)
                        .padding(.bottom, 4)
                    ForEach(Array(section.groups.enumerated()), id: \.offset) { _, group in
                        if let label = group.label {
                            Text(label)
                                .font(.system(size: 12.5, weight: .semibold))
                                .foregroundStyle(Palette.ink)
                                .frame(height: 22)
                        }
                        ForEach(group.categories) { category in
                            CategoryLine(category: category)
                                .padding(.leading, group.label == nil ? 0 : 12)
                        }
                    }
                }
            }
        }
        .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
    }

    /// Which of the viewer's categories the way's map folds into its own.
    private var folds: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Folds in")
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(Palette.ink3)
                .padding(.bottom, 4)
            ForEach(way.folds) { fold in
                // A long name wraps onto further lines, never cut; what it folds into stays whole.
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(fold.label)
                        .foregroundStyle(Palette.ink2)
                        .fixedSize(horizontal: false, vertical: true)
                    Image(systemName: "arrow.right")
                        .font(.system(size: 9.5, weight: .semibold))
                        .foregroundStyle(Palette.ink3)
                        .accessibilityLabel("into")
                    Text(fold.into.label)
                        .foregroundStyle(Palette.ink)
                        .fixedSize(horizontal: false, vertical: true)
                        .layoutPriority(1)
                }
                .font(.system(size: 12.5))
                .padding(.vertical, 3)
                .frame(minHeight: 22)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("starters.fold")
            }
        }
        .padding(.top, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
    }
}

/// One category a way makes: its label, and, for tax, its kind as the list's chip says it.
private struct CategoryLine: View {
    let category: Starters.Category

    var body: some View {
        HStack(spacing: 6) {
            Text(category.label)
                .font(.system(size: 12.5))
                .foregroundStyle(Palette.ink)
                .lineLimit(1)
            // Tax is told apart from the rest of what is not counted as spending, which its
            // section already says.
            if category.kind == "tax", category.kindLabel != category.label {
                Text(category.kindLabel)
                    .font(.system(size: 10.5, weight: .semibold))
                    .foregroundStyle(Palette.ink3)
                    .padding(.horizontal, 5)
                    .frame(height: 16)
                    .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Palette.lineStrong, lineWidth: 1))
            }
        }
        .frame(height: 22)
        .accessibilityIdentifier("starters.category.\(category.label)")
    }
}
