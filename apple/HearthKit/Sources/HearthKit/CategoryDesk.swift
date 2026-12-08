import Foundation
import Observation

/// What came of an act on how categories read.
public enum CategoryActed: Equatable, Sendable {
    /// Saved; the token Undo takes back, and for a new group, its id.
    case saved(act: String?, group: String?)
    /// Taken back.
    case undone
    /// Not saved, as no label may be that: the engine's word and its sentence.
    case refused(why: String, said: String)
    /// Not there for this viewer, exactly as something that does not exist.
    case missing
    /// The engine could not be asked, or answered in a way this app does not know.
    case failed
}

/// The viewer's own desk of categories (`hearth.native.categories.ACTS`, `docs/categories.md`):
/// how a category or a group reads, which group a category is in, their order, and hiding when
/// unused, each display alone; and the acts that change the books, a category's kind,
/// forgetting a rule, merging one category into another, making and removing a category, and
/// starting from a set, which the engine works out again behind the app. After each act saved or
/// taken back, every screen on hand asks again, and keeps asking while the books are worked out.
@MainActor
@Observable
public final class CategoryDesk {
    /// True while an act is with the engine.
    public private(set) var isActing = false
    /// How many acts this desk has saved, counting up: what was said of one act holds only
    /// until the count passes the one it was said at.
    public private(set) var saved = 0

    private let engine: any Acting
    private let signedOut: @MainActor () -> Void
    @ObservationIgnored private let after: @MainActor () async -> Void

    public init(
        engine: any Acting, signedOut: @escaping @MainActor () -> Void = {},
        after: @escaping @MainActor () async -> Void = {}
    ) {
        self.engine = engine
        self.signedOut = signedOut
        self.after = after
    }

    /// Labels a category; nil reads it as its name says again.
    public func label(_ category: String, _ label: String?) async -> CategoryActed {
        await act("label_category", ["category": .text(category), "label": label.map(Asked.text) ?? .nothing])
    }

    /// Puts a category in a group made in its section, in no group (`""`), or back in its
    /// guess (nil).
    public func group(_ category: String, in group: String?) async -> CategoryActed {
        await act("group_category", ["category": .text(category), "group": group.map(Asked.text) ?? .nothing])
    }

    public func hide(_ category: String, _ hide: Bool) async -> CategoryActed {
        await act("hide_category", ["category": .text(category), "hide": .flag(hide)])
    }

    /// Puts those categories in that order.
    public func order(categories: [String]) async -> CategoryActed {
        await act("order_categories", ["categories": .list(categories)])
    }

    /// A group of `section`, whose id the reply says.
    public func newGroup(in section: String, label: String) async -> CategoryActed {
        await act("new_group", ["section": .text(section), "label": .text(label)])
    }

    /// Labels a made group, or a branch the viewer's own categories are guessed into; nil
    /// reads a branch as the ledger names it again.
    public func label(group: String, _ label: String?) async -> CategoryActed {
        await act("label_group", ["group": .text(group), "label": label.map(Asked.text) ?? .nothing])
    }

    public func order(groups: [String]) async -> CategoryActed {
        await act("order_groups", ["groups": .list(groups)])
    }

    /// Says what kind of money a category is, one its root takes; nil, as its name says again.
    /// It changes the books, which the engine works out again.
    public func setKind(_ category: String, _ kind: String?) async -> CategoryActed {
        await act("set_kind", ["category": .text(category), "kind": kind.map(Asked.text) ?? .nothing])
    }

    /// Has hearth forget a rule of the viewer's own owner sets, by the token its `forget` gave:
    /// what was decided so far teaches nothing, and what is decided next teaches again.
    public func forget(rule token: String) async -> CategoryActed {
        await act("forget_rule", ["rule": .text(token)])
    }

    /// Merges a category into another under its root: each of its rows the other can take is
    /// the other's from then on. It changes the books, which the engine works out again.
    public func merge(_ category: String, into: String) async -> CategoryActed {
        await act("merge_category", ["category": .text(category), "into": .text(into)])
    }

    /// Makes a category no row need book to yet: `category` its ledger name, in `section`,
    /// optionally in `group`, a group made there, and labelled `label`. It changes the books,
    /// which the engine works out again.
    public func newCategory(_ category: String, in section: String, group: String? = nil, label: String? = nil) async
        -> CategoryActed
    {
        var given: Given = ["category": .text(category), "section": .text(section)]
        if let group, !group.isEmpty { given["group"] = .text(group) }
        if let label, !label.isEmpty { given["label"] = .text(label) }
        return await act("new_category", given)
    }

    /// Removes a category a member made, while none of the viewer's rows book to it.
    public func remove(_ category: String) async -> CategoryActed {
        await act("remove_category", ["category": .text(category)])
    }

    /// Starts the household's categories from a way the `starters` screen offers: a set, which
    /// is one act one Undo takes back whole, or the household's own ledger.
    public func start(from way: String) async -> CategoryActed {
        await act("start_categories", ["start": .text(way)])
    }

    /// Takes back one of the viewer's own acts, whole.
    public func undo(_ act: String) async -> CategoryActed {
        await self.act("undo_category", ["act": .text(act)])
    }

    private func act(_ action: String, _ given: Given) async -> CategoryActed {
        isActing = true
        defer { isActing = false }
        let result: ActResult
        do {
            result = try await engine.act(action, with: given)
        } catch {
            return .failed
        }
        let acted: CategoryActed
        switch result.outcome {
        case .signedOut:
            signedOut()
            return .failed
        case .amended:
            acted = .saved(act: result.act, group: result.group)
            saved += 1
        case .undone:
            acted = .undone
            saved += 1
        case .refused:
            guard let refused = result.refused else { return .failed }
            return .refused(why: refused.why, said: refused.said)
        case .missing: return .missing
        default: return .failed
        }
        await after()
        return acted
    }
}
