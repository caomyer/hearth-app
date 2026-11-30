import Foundation

/// Left and Right on a table that draws a tree of its own, by the Mac's rules for an outline,
/// so it answers them as a real outline does (`ListKey`, `SidebarKeys`): Right opens a closed
/// row; Left closes an open one, and on a closed one goes up to the row it is beneath, and
/// only on a closed row at the top is it no key of the table's, giving the keyboard back to
/// the sidebar.
enum OutlineKeys {
    /// One row as the table draws it: how deep, whether anything is beneath it, and whether
    /// that is shown.
    struct Line<ID: Hashable> {
        let id: ID
        let depth: Int
        let branch: Bool
        let open: Bool
    }

    enum Move<ID: Hashable>: Equatable {
        case open(ID)
        case close(ID)
        case choose(ID)
        /// No key of the table's: Left goes on to the sidebar, Right to nothing.
        case none
    }

    static func left<ID>(_ lines: [Line<ID>], chosen: ID?) -> Move<ID> {
        guard let chosen, let at = lines.firstIndex(where: { $0.id == chosen }) else { return .none }
        let line = lines[at]
        if line.branch, line.open { return .close(line.id) }
        // The row it is beneath: the nearest above it set in one level less.
        guard line.depth > 0, let parent = lines[..<at].last(where: { $0.depth < line.depth }) else {
            return .none
        }
        return .choose(parent.id)
    }

    static func right<ID>(_ lines: [Line<ID>], chosen: ID?) -> Move<ID> {
        guard let chosen, let line = lines.first(where: { $0.id == chosen }) else { return .none }
        return line.branch && !line.open ? .open(line.id) : .none
    }
}
