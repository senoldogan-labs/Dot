import Foundation

/// A sentence of the Mac's catalogues, of apps and of ready-made bots, in the phone's language (item 3935): the Mac
/// sends it in English, and `tr.lproj/MacWords.strings` says it in Turkish. One a newer Mac sends that this build does
/// not hold stays as it is.
func macWords(_ english: String) -> String {
    Bundle.main.localizedString(forKey: english, value: english, table: "MacWords")
}
