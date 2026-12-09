import Foundation
import HearthKit

/// `-claim <state>` and `-keys <state>` in a debug build: once the books are in, saying whose a
/// bank's accounts are after the first run, and entering a Plaid account's keys in Settings, are
/// pressed to a state as a person would, so each can be looked at without a click, on the first
/// run's throwaway household through the stand-in for Plaid (`-firstRun books`, or
/// `books:unkeyed` for one whose keys were skipped). A Release build reads none of it.
///
/// `-claim`: `sheet` (hearth allowed to ask the banks, a bank connected, and whose its accounts
/// are asked next in the same sheet), `refused` (that, with a ledger name the books cannot keep
/// typed and saved), `banner` (that, left for later: Accounts' line), `found` (a bank connected
/// while hearth may not ask, then asking allowed, so the books open again to find its accounts
/// nobody's) and `claimed` (whose they are said, as proposed). `-keys`: `form` (the form open),
/// `refused` (keys the engine refuses, saved) and `saved` (the stand-in's invented keys saved).
enum ClaimLaunch {
    static var claim: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "claim")
        #else
            nil
        #endif
    }

    static var keys: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "keys")
        #else
            nil
        #endif
    }

    @MainActor
    static func run(_ session: Session) async {
        #if DEBUG
            guard claim != nil || keys != nil else { return }
            Snapshot.waiting += 1
            defer { Snapshot.waiting -= 1 }
            guard await until(90, { opened(session) }) else { return }
            if let keys { await press(keys: keys, session) }
            if let claim { await press(claim: claim, session) }
            // A moment for the sheet to be up before the window is drawn.
            try? await Task.sleep(for: .seconds(1))
        #endif
    }

    #if DEBUG
        @MainActor
        private static func press(keys state: String, _ session: Session) async {
            guard let keys = session.desk?.keys else { return }
            await keys.refresh()
            SettingsRoute.shared.pane = .banks
            switch state {
            case "form":
                SettingsRoute.shared.entersKeys = true
            case "refused":
                SettingsRoute.shared.entersKeys = true
                await keys.save(clientID: "not a client id", secret: "not a secret", environment: "demo", household: false)
            case "saved":
                await keys.save(
                    clientID: "demo-invented-id", secret: "demo-invented-secret", environment: "demo", household: false)
            default:
                FileHandle.standardError.write(Data("keys: no state \(state)\n".utf8))
            }
        }

        @MainActor
        private static func press(claim state: String, _ session: Session) async {
            switch state {
            case "sheet", "refused", "banner", "claimed":
                guard await allowAsking(session), await connect(session) else { return }
                // Whose its accounts are follows on in the sheet, once the bridge has them.
                guard
                    await until(90, {
                        guard let desk = session.desk else { return false }
                        return !desk.bringingIn && !(desk.claiming?.unsaid.isEmpty ?? true)
                    }), let claiming = session.desk?.claiming
                else { return }
                switch state {
                case "refused":
                    if let first = claiming.unsaid.first {
                        claiming.ledgers[first.id] = "Assets:juniper brokerage"
                        _ = await claiming.claim()
                    }
                case "banner":
                    claiming.reset()
                    session.connect.dismiss()
                case "claimed":
                    _ = await claiming.claim()
                    session.connect.dismiss()
                    // The books worked out again with the accounts in them.
                    _ = await until(60) { settled(session) }
                default: break
                }
            case "found":
                guard await connect(session) else { return }
                session.connect.dismiss()
                guard await allowAsking(session) else { return }
                _ = await until(90) { !(session.desk?.claiming?.unsaid.isEmpty ?? true) }
            default:
                FileHandle.standardError.write(Data("claim: no state \(state)\n".utf8))
            }
        }

        /// Asking the banks for new transactions turned on, as Settings does, and the books
        /// open again on an engine approved for it.
        @MainActor
        private static func allowAsking(_ session: Session) async -> Bool {
            var consent = session.consent
            consent.transactions = true
            await session.allow(consent)
            return await until(90) {
                opened(session) && session.desk?.sync.banks?.asking.contains("read") == true
            }
        }

        /// A bank not connected yet connected through the stand-in, its first click confirmed.
        @MainActor
        private static func connect(_ session: Session) async -> Bool {
            let flow = session.connect!
            await flow.begin()
            if case .confirming = flow.phase { flow.confirm() }
            guard await until(60, { if case .opening = flow.phase { true } else { false } }),
                case .opening(let opening) = flow.phase
            else { return false }
            let known = Set((session.desk?.sync.banks?.banks ?? []).map(\.institution))
            flow.choose((opening.banks.first { !known.contains($0.name) } ?? opening.banks.first)?.id)
            return await until(60) { flow.phase == .ended(.connected) }
        }

        @MainActor
        private static func opened(_ session: Session) -> Bool {
            guard case .open = session.screen, let desk = session.desk else { return false }
            return desk.accounts.content != nil && desk.sync.banks != nil
        }

        /// The books are in and no longer being worked out, and nothing waits to be said.
        @MainActor
        private static func settled(_ session: Session) -> Bool {
            guard let desk = session.desk, let accounts = desk.accounts.content else { return false }
            return !accounts.recomputing && (desk.claiming?.unsaid.isEmpty ?? true)
        }

        @MainActor
        private static func until(_ seconds: Double, _ done: () -> Bool) async -> Bool {
            let end = Date().addingTimeInterval(seconds)
            while Date() < end {
                if done() { return true }
                try? await Task.sleep(for: .milliseconds(200))
            }
            return done()
        }
    #endif
}
