import Contacts
import CoreLocation
import DotEngine
import EventKit
import Foundation
import UIKit
import os

/// Does Dot's asks on this iPhone (item 2051): reads its calendars through EventKit and says where it is through Core
/// Location (when in use). Each permission is asked by iOS the first time an ask needs
/// it, never at launch; a refusal is answered as one, with words the run reads. The engine's `PhoneAskLoop` brings the
/// asks while its streams are open, which may be some seconds after the app left the screen (item 3901): the place is said
/// only while the app is on the screen. Item 2621: finds people in the contacts, only while the app is in front and only once
/// the owner connected them on Access (a task never raises that question), returning the fields the ask names alone.
actor PhoneAsks: PhoneAskHandler {
    private let store: EKEventStore = EKEventStore()
    private let contacts: CNContactStore = CNContactStore()
    /// The longest a look for the phone's place waits for a fix (and the owner's answer to the permission).
    private static let locationWait: Double = 30
    private let isOnScreen: @MainActor @Sendable () -> Bool
    private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "asks")

    init(isOnScreen: @escaping @MainActor @Sendable () -> Bool) { self.isOnScreen = isOnScreen }

    /// Whether the app is on the screen, also under a question of iOS's own.
    @MainActor static func appIsOnScreen() -> Bool { UIApplication.shared.applicationState != .background }

    func answer(_ ask: PhoneAsk) async -> PhoneAnswer {
        switch ask {
        case .calendarEvents(let events): await readEvents(events)
        case .location: await locate()
        case .contactsSearch(let search): await searchContacts(search)
        }
    }

    // MARK: Permissions

    /// The phone's full access to the calendars, asked of the owner the first time; a refusal when it is not given.
    private func accessToEvents() async -> PhoneAnswer? {
        let what: String = "the calendars"
        switch EKEventStore.authorizationStatus(for: .event) {
        case .fullAccess:
            return nil
        case .restricted:
            return .refused(.restricted, message: "This iPhone's restrictions keep Dot Next from \(what).")
        case .denied, .writeOnly:
            return .refused(.denied, message: "The owner has not allowed Dot Next full access to \(what).")
        case .notDetermined:
            do {
                let given: Bool = try await store.requestFullAccessToEvents()
                return given ? nil : .refused(.denied, message: "The owner did not allow Dot Next access to \(what).")
            } catch {
                logger.error("access request failed error=\(String(describing: error), privacy: .public)")
                return .refused(.failed, message: "iOS could not ask for access to \(what): \(error.localizedDescription)")
            }
        @unknown default:
            return .refused(.failed, message: "iOS answered an access state this app does not know.")
        }
    }

    // MARK: Calendars

    private func readEvents(_ ask: CalendarEventsAsk) async -> PhoneAnswer {
        if let refused: PhoneAnswer = await accessToEvents() { return refused }
        guard let start: Date = PhoneTimes.moment(ask.start), let end: Date = PhoneTimes.moment(ask.end), end > start else {
            return .refused(.failed, message: "The time asked for is not one: \(ask.start) to \(ask.end).")
        }
        let words: String = ask.query.trimmingCharacters(in: .whitespacesAndNewlines)
        let found: [EKEvent] = store.events(matching: store.predicateForEvents(withStart: start, end: end, calendars: nil))
            .filter { event in
                words.isEmpty || [event.title, event.location, event.notes].contains { ($0 ?? "").localizedStandardContains(words) }
            }
            .sorted { $0.startDate < $1.startDate }
        let limit: Int = max(1, min(ask.limit, PhoneAskRules.mostEvents))
        return .events(found.prefix(limit).map(Self.phoneEvent), more: found.count > limit)
    }

    private static func phoneEvent(_ event: EKEvent) -> PhoneEvent {
        let calendar: Calendar = Calendar.current
        let start: String
        let end: String
        if event.isAllDay {
            start = PhoneTimes.wireDay(event.startDate, calendar: calendar)
            // EventKit ends an all-day event on its last day; the contract ends it on the day after.
            let after: Date = calendar.date(byAdding: .day, value: 1, to: event.endDate) ?? event.endDate
            end = PhoneTimes.wireDay(after, calendar: calendar)
        } else {
            start = PhoneTimes.wire(event.startDate, zone: event.timeZone ?? calendar.timeZone)
            end = PhoneTimes.wire(event.endDate, zone: event.timeZone ?? calendar.timeZone)
        }
        return PhoneEvent(
            id: event.eventIdentifier ?? event.calendarItemIdentifier, title: event.title ?? "", start: start, end: end, allDay: event.isAllDay,
            location: event.location ?? "", notes: event.notes ?? "", calendar: event.calendar?.title ?? "", organizer: event.organizer?.name ?? "")
    }

    // MARK: Contacts

    /// The keys a search reads: what it matches on and what it may return. Never the note (an entitlement Dot does not
    /// ask for), the image, the birthday, relations or social profiles.
    /// Made for each search: a key descriptor is not `Sendable`, so none is kept in a static.
    private static func contactKeys() -> [CNKeyDescriptor] {
        [
            CNContactFormatter.descriptorForRequiredKeys(for: .fullName),
            CNContactNicknameKey as CNKeyDescriptor,
            CNContactOrganizationNameKey as CNKeyDescriptor,
            CNContactJobTitleKey as CNKeyDescriptor,
            CNContactPhoneNumbersKey as CNKeyDescriptor,
            CNContactEmailAddressesKey as CNKeyDescriptor,
            CNContactPostalAddressesKey as CNKeyDescriptor,
        ]
    }

    private func searchContacts(_ ask: ContactsSearchAsk) async -> PhoneAnswer {
        // A woken app, or one that left the screen while the ask came, gives no contact: the owner sees what Dot reads.
        let inFront: Bool = await MainActor.run { UIApplication.shared.applicationState == .active }
        guard inFront else {
            return .refused(.failed, message: "Dot Next finds contacts only while it is open on the screen: ask the owner to open it.")
        }
        switch CNContactStore.authorizationStatus(for: .contacts) {
        case .authorized, .limited:
            break
        case .notDetermined:
            return .refused(.notAsked, message: "The owner has not connected the contacts on Access yet.")
        case .denied:
            return .refused(.denied, message: "The owner has not allowed Dot Next the contacts.")
        case .restricted:
            return .refused(.restricted, message: "This iPhone's restrictions keep Dot Next from the contacts.")
        @unknown default:
            return .refused(.failed, message: "iOS answered an access state this app does not know.")
        }
        guard let match: ContactMatch = ContactMatch.of(ask.query) else { return .contacts([], more: false) }
        let limit: Int = max(1, min(ask.limit, PhoneAskRules.mostContacts))
        let request: CNContactFetchRequest = CNContactFetchRequest(keysToFetch: Self.contactKeys())
        request.unifyResults = true
        request.sortOrder = .userDefault
        var found: [CNContact] = []
        var more: Bool = false
        do {
            try contacts.enumerateContacts(with: request) { contact, stop in
                let name: String = CNContactFormatter.string(from: contact, style: .fullName) ?? ""
                let matched: Bool = match.matches(
                    names: [name, contact.nickname, contact.organizationName],
                    emails: contact.emailAddresses.map { $0.value as String },
                    phones: contact.phoneNumbers.map { $0.value.stringValue })
                guard matched else { return }
                if found.count < limit {
                    found.append(contact)
                } else {
                    more = true
                    stop.pointee = true
                }
            }
        } catch {
            logger.error("contacts not read error=\(String(describing: error), privacy: .public)")
            return .refused(.failed, message: "The contacts could not be read: \(error.localizedDescription)")
        }
        let fields: Set<ContactField> = Set(ask.fields)
        return .contacts(found.map { Self.phoneContact($0, fields: fields) }, more: more)
    }

    /// A contact as the answer carries it: its name and id, and of `fields` alone the rest.
    private static func phoneContact(_ contact: CNContact, fields: Set<ContactField>) -> PhoneContact {
        func label(_ raw: String?) -> String { raw.map { CNLabeledValue<NSString>.localizedString(forLabel: $0) } ?? "" }
        let organization: Bool = fields.contains(.organization)
        return PhoneContact(
            id: contact.identifier,
            name: CNContactFormatter.string(from: contact, style: .fullName) ?? contact.organizationName,
            organization: organization ? contact.organizationName : "",
            jobTitle: organization ? contact.jobTitle : "",
            phones: fields.contains(.phones) ? contact.phoneNumbers.map { LabeledValue(label: label($0.label), value: $0.value.stringValue) } : [],
            emails: fields.contains(.emails) ? contact.emailAddresses.map { LabeledValue(label: label($0.label), value: $0.value as String) } : [],
            addresses: fields.contains(.addresses)
                ? contact.postalAddresses.map { address in
                    let line: String = CNPostalAddressFormatter.string(from: address.value, style: .mailingAddress)
                        .split(whereSeparator: \.isNewline).joined(separator: ", ")
                    return LabeledValue(label: label(address.label), value: line)
                } : [])
    }

    // MARK: Location

    /// Where the phone is, never of a phone put away: the owner sees Dot ask. Looked at again once the place is found, as the
    /// phone may be locked meanwhile.
    private func locate() async -> PhoneAnswer {
        let away: PhoneAnswer = .refused(.failed, message: "Dot Next says where the phone is only while it is open on the screen: ask the owner to open it.")
        guard await isOnScreen() else { return away }
        let place: PhoneAnswer = await findPlace()
        return await isOnScreen() ? place : away
    }

    private func findPlace() async -> PhoneAnswer {
        await withTaskGroup(of: PhoneAnswer.self) { group in
            group.addTask { await Self.firstFix() }
            group.addTask {
                do {
                    try await Task.sleep(for: .seconds(Self.locationWait))
                } catch {
                    // The fix came first and this wait was cancelled: its answer is never read.
                    return .refused(.failed, message: "cancelled")
                }
                return .refused(.failed, message: "No location fix in \(Int(Self.locationWait)) s (indoors, or the permission question is still open).")
            }
            let first: PhoneAnswer = await group.next() ?? .refused(.failed, message: "No location fix.")
            group.cancelAll()
            return first
        }
    }

    /// The first fix of the phone's place, holding a when-in-use session so iOS asks the owner the first time.
    private static func firstFix() async -> PhoneAnswer {
        let session: CLServiceSession = CLServiceSession(authorization: .whenInUse)
        defer { session.invalidate() }
        do {
            for try await update in CLLocationUpdate.liveUpdates() {
                if update.authorizationRestricted {
                    return .refused(.restricted, message: "This iPhone's restrictions keep Dot Next from its location.")
                }
                if update.authorizationDenied || update.authorizationDeniedGlobally {
                    return .refused(.denied, message: "The owner has not allowed Dot Next to use the location while it is open.")
                }
                if let location: CLLocation = update.location, location.horizontalAccuracy >= 0 {
                    return .location(
                        latitude: location.coordinate.latitude, longitude: location.coordinate.longitude, accuracyM: location.horizontalAccuracy,
                        at: PhoneTimes.wire(location.timestamp, zone: .current))
                }
            }
        } catch {
            return .refused(.failed, message: "Core Location failed: \(error.localizedDescription)")
        }
        return .refused(.failed, message: "Core Location ended with no fix.")
    }
}
