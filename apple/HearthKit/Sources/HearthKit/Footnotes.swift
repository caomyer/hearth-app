import Foundation

/// One sentence of a screen's footnote, and what it is, which decides whether it may give way
/// where the footnote is narrow (`FrameWords.footnoteLines`).
public struct FootnoteSentence: Equatable, Sendable {
    public enum Kind: Int, Sendable, Comparable {
        /// When the figures were worked out: the first to give way.
        case asOf
        /// What a word or a figure means, such as how the usual month is worked out, or that
        /// tax is not counted as spending: gives way after the moment.
        case explains
        /// That a figure is incomplete or rests on rows nobody has reviewed, what it leaves
        /// out, or a price it rests on that is old: never gives way, at any width.
        case caveat

        public static func < (lhs: Kind, rhs: Kind) -> Bool { lhs.rawValue < rhs.rawValue }
    }

    public let text: String
    public let kind: Kind
    /// What accessibility knows the line it begins by.
    public let identifier: String?
    /// It begins a line of its own, as a screen that gives its footnote line by line asks.
    public let startsLine: Bool

    public init(_ text: String, _ kind: Kind, identifier: String? = nil, startsLine: Bool = false) {
        self.text = text
        self.kind = kind
        self.identifier = identifier
        self.startsLine = startsLine
    }
}

/// A line of a footnote as drawn: its sentences, and what accessibility knows it by.
public struct FootnoteDrawn: Equatable, Sendable {
    public let sentences: [FootnoteSentence]
    public var text: String { sentences.map(\.text).joined(separator: " ") }
    public var identifier: String? { sentences.first?.identifier }
}

extension FrameWords {
    /// The footnote's sentences laid in lines `width` wide, as `measure` says a sentence's
    /// width: in the order given, a sentence to a line where it is wider than the line.
    ///
    /// A caveat never gives way: where the footnote is narrow it takes more lines, and never
    /// cuts or drops one. What may give way does so in its order, the moment first, then what
    /// explains, only where keeping it would take the footnote past the lines it is given
    /// (`lines`, or as many as the caveats alone take, if more).
    public static func footnoteLines(
        _ sentences: [FootnoteSentence], width: Double, lines: Int = 2, measure: (String) -> Double
    ) -> [FootnoteDrawn] {
        let caveats = sentences.filter { $0.kind == .caveat }
        let budget = max(lines, flow(caveats, width: width, measure: measure).count)
        for least in [FootnoteSentence.Kind.asOf, .explains, .caveat] {
            let kept = sentences.filter { $0.kind >= least }
            let flowed = flow(kept, width: width, measure: measure)
            if flowed.count <= budget { return flowed }
        }
        return flow(caveats, width: width, measure: measure)
    }

    private static func flow(
        _ sentences: [FootnoteSentence], width: Double, measure: (String) -> Double
    ) -> [FootnoteDrawn] {
        var lines: [[FootnoteSentence]] = []
        var current: [FootnoteSentence] = []
        for sentence in sentences.flatMap({ pieces(of: $0, width: width, measure: measure) }) {
            let joined = (current + [sentence]).map(\.text).joined(separator: " ")
            if current.isEmpty || (!sentence.startsLine && measure(joined) <= width) {
                current.append(sentence)
            } else {
                lines.append(current)
                current = [sentence]
            }
        }
        if !current.isEmpty { lines.append(current) }
        return lines.map(FootnoteDrawn.init(sentences:))
    }

    /// A sentence wider than a line, in pieces a line wide each, broken between words: the
    /// sentence goes on to the next line rather than being cut.
    private static func pieces(
        of sentence: FootnoteSentence, width: Double, measure: (String) -> Double
    ) -> [FootnoteSentence] {
        guard measure(sentence.text) > width else { return [sentence] }
        var pieces: [String] = []
        var current = ""
        for word in sentence.text.split(separator: " ") {
            let joined = current.isEmpty ? String(word) : current + " " + word
            if current.isEmpty || measure(joined) <= width {
                current = joined
            } else {
                pieces.append(current)
                current = String(word)
            }
        }
        if !current.isEmpty { pieces.append(current) }
        return pieces.enumerated().map { index, text in
            FootnoteSentence(
                text, sentence.kind, identifier: index == 0 ? sentence.identifier : nil,
                startsLine: index == 0 && sentence.startsLine)
        }
    }

    /// A line of words as given, every sentence of it a caveat that never gives way: how a
    /// screen that does not yet say what each of its sentences is has its footnote laid out.
    public static func caveats(_ line: String, identifier: String? = nil) -> [FootnoteSentence] {
        sentences(of: line).enumerated().map { index, text in
            FootnoteSentence(text, .caveat, identifier: index == 0 ? identifier : nil, startsLine: index == 0)
        }
    }

    /// A line's sentences, each with its full stop.
    public static func sentences(of line: String) -> [String] {
        var found: [String] = []
        var rest = Substring(line)
        while let end = rest.range(of: ". ") {
            found.append(String(rest[..<rest.index(after: end.lowerBound)]))
            rest = rest[end.upperBound...]
        }
        if !rest.isEmpty { found.append(String(rest)) }
        return found.isEmpty ? [line] : found
    }
}
