import AppKit
import SwiftUI

extension View {
    /// A field for finding, not writing: no completion offered as one types, no spelling
    /// corrected or marked, nothing replaced, and nothing of its typing on the window's undo
    /// stack. A merchant's name or a category is looked for exactly as it is typed, the system's
    /// completion window has no place over a search, and Command-Z is the window's own Undo,
    /// never a step back through what was typed into a field that may be gone by then.
    ///
    /// An experiment as much as a fix: that window was on screen just before the test runner's
    /// app stopped answering twice in three times (`apple/scripts/hang-evidence.sh`).
    func plainTyping() -> some View {
        autocorrectionDisabled()
            .background(PlainTyping())
    }
}

/// Finds the text field drawn where it is and turns off what `plainTyping` says, on the field
/// and, while the field is being typed in, on the window's field editor, which every field
/// shares: what the editor did before is put back when the field is left.
private struct PlainTyping: NSViewRepresentable {
    func makeNSView(context: Context) -> Finder { Finder() }

    func updateNSView(_ view: Finder, context: Context) {
        view.find()
    }

    final class Finder: NSView {
        private weak var field: NSTextField?
        private var observers: [NSObjectProtocol] = []
        /// What the field editor checked before this field had it.
        private var before: (completion: Bool, spelling: Bool, checking: Bool, replacing: Bool, undo: Bool)?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            // The field is made beside this view, in the same pass.
            DispatchQueue.main.async { [weak self] in self?.find() }
        }

        override func layout() {
            super.layout()
            find()
        }

        func find() {
            guard field == nil, bounds.width > 0, let root = window?.contentView, let found = field(in: root)
            else { return }
            field = found
            found.isAutomaticTextCompletionEnabled = false
            let center = NotificationCenter.default
            observers = [
                center.addObserver(forName: NSControl.textDidBeginEditingNotification, object: found, queue: .main) {
                    [weak self] _ in MainActor.assumeIsolated { self?.began() }
                },
                center.addObserver(forName: NSControl.textDidEndEditingNotification, object: found, queue: .main) {
                    [weak self] _ in MainActor.assumeIsolated { self?.ended() }
                },
            ]
            if found.currentEditor() != nil { began() }
        }

        private func began() {
            guard let editor = field?.currentEditor() as? NSTextView, before == nil else { return }
            before = (
                editor.isAutomaticTextCompletionEnabled, editor.isAutomaticSpellingCorrectionEnabled,
                editor.isContinuousSpellCheckingEnabled, editor.isAutomaticTextReplacementEnabled,
                editor.allowsUndo
            )
            editor.isAutomaticTextCompletionEnabled = false
            editor.inlinePredictionType = .no
            editor.isAutomaticSpellingCorrectionEnabled = false
            editor.isContinuousSpellCheckingEnabled = false
            editor.isAutomaticTextReplacementEnabled = false
            editor.allowsUndo = false
        }

        private func ended() {
            defer { before = nil }
            guard let before, let editor = window?.fieldEditor(false, for: field) as? NSTextView else { return }
            editor.isAutomaticTextCompletionEnabled = before.completion
            editor.inlinePredictionType = .default
            editor.isAutomaticSpellingCorrectionEnabled = before.spelling
            editor.isContinuousSpellCheckingEnabled = before.checking
            editor.isAutomaticTextReplacementEnabled = before.replacing
            editor.allowsUndo = before.undo
        }

        isolated deinit {
            for observer in observers { NotificationCenter.default.removeObserver(observer) }
        }

        /// The editable text field drawn where this view is: SwiftUI names the field for
        /// accessibility in its own tree, not on the AppKit field, so it is found by place.
        private func field(in view: NSView) -> NSTextField? {
            let here = convert(bounds, to: nil)
            let middle = CGPoint(x: here.midX, y: here.midY)
            if let field = view as? NSTextField, field.isEditable,
                field.convert(field.bounds, to: nil).contains(middle)
            {
                return field
            }
            for child in view.subviews {
                if let found = field(in: child) { return found }
            }
            return nil
        }
    }
}
