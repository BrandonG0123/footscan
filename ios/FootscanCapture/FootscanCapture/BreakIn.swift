// The break-in of docs/SAFETY.md requirement 2, in full: the default two-week schedule, the skin check after every
// wear and the stop rule. The onboarding safety page has it to open under the break-in point (which says it all in
// short), and Settings > Safety has a row that opens it, for the two weeks themselves. The words are the studio's and the
// summary sheet's (web/assets/break-in.js, insole.py's BREAK_IN_HTML and SPORT_AFTER_BREAK_IN_HTML). These are
// safety requirements: don't soften or shorten them.
import SwiftUI

enum BreakIn {
    struct Step: Hashable {
        let days: String
        let wear: String
    }
    /// The default schedule, day by day: walking only for all of it.
    static let schedule: [Step] = [
        Step(days: "Day 1", wear: "1 hour"),
        Step(days: "Days 2–3", wear: "2 hours"),
        Step(days: "Days 4–5", wear: "3 hours"),
        Step(days: "Days 6–7", wear: "4 hours"),
        Step(days: "Days 8–10", wear: "6 hours"),
        Step(days: "Days 11–14", wear: "All day"),
    ]
    static let walkingOnly = "Walking only, every day of the two weeks. A clinician may change this schedule; nobody else may shorten it."
    /// SAFETY.md's last row: day 15 on, sport only once a clinician has signed.
    static let sportAfter = "Day 15 on: sport only after a clinician has signed the summary sheet and ticked training or match play, starting with a short, low-intensity session. Not signed: walking only, however long it has been."

    static let skinCheck = "After every wear, check the skin of both feet for redness that has not faded after 20 minutes, blisters, hot spots, calluses forming, or pressure marks at the arch's edge, the heel cup's rim, the outer border of the midfoot and under the ball. Note what you find."

    static let stopIf = "Stop wearing it at once if:"
    /// SAFETY.md's stop rule, every sign of it.
    static let stopSigns = [
        "anything new hurts: foot, ankle, shin, knee, hip or back",
        "a red mark, blister or other skin finding is still there the next day",
        "a foot feels numb, tingly or burning",
        "a pain you already had gets worse",
    ]
    static let untilReviewed = "Don't wear it again until it has been looked at. Never push through it: a stop is not a failure."
}

/// The full break-in as a card: schedule, sport from day 15, skin check, stop rule.
struct BreakInDetails: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("The two weeks, the skin check and when to stop").font(.headline).foregroundStyle(Color.fsInk)
                .accessibilityAddTraits(.isHeader)
            VStack(alignment: .leading, spacing: 6) {
                ForEach(BreakIn.schedule, id: \.self) { row in
                    HStack(alignment: .firstTextBaseline) {
                        Text(row.days).font(.subheadline.weight(.semibold)).foregroundStyle(Color.fsInk)
                        Spacer(minLength: 12)
                        Text(row.wear).font(.subheadline.monospacedDigit()).foregroundStyle(Color.fsInk)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            Text(BreakIn.walkingOnly).font(.subheadline).foregroundStyle(Color.fsMuted).fixedSize(horizontal: false, vertical: true)
            Text(BreakIn.sportAfter).font(.subheadline).foregroundStyle(Color.fsMuted).fixedSize(horizontal: false, vertical: true)
            Text(BreakIn.skinCheck).font(.subheadline).foregroundStyle(Color.fsMuted).fixedSize(horizontal: false, vertical: true)
            VStack(alignment: .leading, spacing: 4) {
                Text(BreakIn.stopIf).font(.subheadline.weight(.semibold)).foregroundStyle(Color.fsStop)
                ForEach(BreakIn.stopSigns, id: \.self) { sign in
                    // the bullet apart from the words, so a sign that wraps lines up under its words, not the bullet;
                    // hidden from VoiceOver, which reads each sign's words alone, not "bullet" before them
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text("•").font(.subheadline).foregroundStyle(Color.fsInk)
                            .accessibilityHidden(true)
                        Text(sign).font(.subheadline).foregroundStyle(Color.fsInk).fixedSize(horizontal: false, vertical: true)
                    }
                }
                Text(BreakIn.untilReviewed).font(.subheadline.weight(.semibold)).foregroundStyle(Color.fsInk)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityElement(children: .combine)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .card(padding: 16)
        // cut to the card's own rounded shape (CardModifier's): opened in a disclosure, its shadow was cut off square
        // at the disclosure's edges and showed as a faint square-cornered background behind the rounded corners
        .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
    }
}
