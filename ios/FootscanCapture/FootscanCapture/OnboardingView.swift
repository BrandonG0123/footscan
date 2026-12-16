// First launch: what footscan is, the safety points, how to scan well, the
// camera, and (optionally) the studio. Shown once; replayable from Settings.
import AVFoundation
import SwiftUI

struct OnboardingView: View {
    @Environment(AppSettings.self) private var settings
    @Environment(StudioConnection.self) private var studio
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// The welcome headline: 40 points at the usual text size, larger or smaller with the phone's text size.
    @ScaledMetric(relativeTo: .largeTitle) private var headlineSize = 40.0
    @Environment(\.dynamicTypeSize) private var typeSize

    enum Page: Int, CaseIterable { case welcome, safety, howTo, camera, studio }
    @State private var page: Page = .welcome
    @State private var forward = true
    @State private var acks = Set<Int>()
    @State private var camera = AVCaptureDevice.authorizationStatus(for: .video)
    @State private var showStudio = false
    /// iOS's camera prompt is up: a second Continue or swipe waits for its answer instead of asking again.
    @State private var askingCamera = false
    /// The full break-in under the break-in point: open from the start, so nobody ticks and agrees without the
    /// day-by-day schedule, the skin check and the stop rule in front of them; it can be closed.
    @State private var breakInOpen = true

    // docs/SAFETY.md, in the words the studio and the website use (web/index.html's ticks, web/assets/break-in.js).
    static let acknowledgments: [(String, String)] = [
        ("This is not a medical device.", "It's homemade. A doctor didn't prescribe it, and it doesn't treat any illness or injury."),
        // requirement 1: a clinician (an athletic trainer only if certified) checks it and signs the summary sheet
        ("Before sport, a clinician signs it off.", "A foot doctor (podiatrist), sports doctor, physical therapist or certified athletic trainer checks it and signs its summary sheet. No signed sheet, no sport. The wrong shape under a foot can hurt knees, hips or back."),
        // requirement 2, short but whole: the schedule's outline, walking only, the skin check of both feet, every
        // sign of the stop rule, and no wearing it again until it has been looked at. It says all of that on its own,
        // and the day-by-day schedule and what the skin check looks for (BreakInDetails) stand open under it, in a
        // disclosure that can be closed to reach the last point sooner. Each screen shows its own pointer to them
        // (here a disclosure in its card, under its words; in Settings a row that opens them), so the point itself names none.
        ("I'll wear it a little at a time.", "1 hour on day one, building up over two weeks to all day, walking only. I check the skin of both feet after every wear. I stop at once for any new pain, numbness, tingling or burning, a red mark, blister or other skin finding still there the next day, or an old pain getting worse, and I don't wear it again until it has been looked at."),
        ("Scans I send are kept.", "Scans stay on this phone until I send them; the studio keeps the ones I send, so an insole can be made."),
    ]
    /// The break-in point, which has the full schedule, skin check and stop rule to open under it.
    static let breakInIndex = 2
    /// What opens them, on the safety page, and what closes them again (they start open).
    static let breakInMore = "See the two-week schedule, skin check and stop rule"
    static let breakInLess = "Hide the two-week schedule, skin check and stop rule"
    static func breakInLabel(open: Bool) -> String { open ? breakInLess : breakInMore }

    var body: some View {
        VStack(spacing: 0) {
            progress
                .padding(.horizontal, 24).padding(.top, 12).padding(.bottom, 8)
                .frame(maxWidth: .infinity)
                // opaque and on top: a page scrolled up passes under the bar, not through it
                .background(Color.fsBackground.ignoresSafeArea(edges: .top))
                .zIndex(1)
            ZStack {
                content(page)
                    .id(page)
                    .transition(reduceMotion ? .opacity : .asymmetric(
                        insertion: .move(edge: forward ? .trailing : .leading).combined(with: .opacity),
                        removal: .move(edge: forward ? .leading : .trailing).combined(with: .opacity)))
            }
            .frame(maxHeight: .infinity)
            .clipped()
            .gesture(DragGesture(minimumDistance: 30).onEnded { g in
                if g.translation.width < -60 { goForward() } else if g.translation.width > 60 { back() }
            })
            controls
                .padding(.horizontal, 24).padding(.bottom, 16)
        }
        .background(Color.fsBackground.ignoresSafeArea())
        .sensoryFeedback(.selection, trigger: page)
        .sheet(isPresented: $showStudio) { StudioView() }
    }

    // MARK: pieces

    private var progress: some View {
        HStack(spacing: 6) {
            ForEach(Page.allCases, id: \.self) { p in
                Capsule()
                    .fill(p.rawValue <= page.rawValue ? Color.fsBrand : Color.fsLine)
                    .frame(height: 5)
                    .frame(maxWidth: p == page ? .infinity : 28)
            }
        }
        .animation(.spring(duration: 0.45, bounce: 0.3), value: page)
        .accessibilityLabel("Step \(page.rawValue + 1) of \(Page.allCases.count)")
    }

    @ViewBuilder private func content(_ p: Page) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                switch p {
                case .welcome: welcome
                case .safety: safety
                case .howTo: howTo
                case .camera: cameraPage
                case .studio: studioPage
                }
            }
            .padding(.horizontal, 24).padding(.vertical, 20)
        }
        .scrollBounceBehavior(.basedOnSize)
    }

    private var welcome: some View {
        VStack(alignment: .leading, spacing: 16) {
            OrbitScene()
                // at the Accessibility text sizes the scene steps back, so the words under it fit on the screen
                .frame(maxWidth: .infinity, maxHeight: typeSize.isAccessibilitySize ? 200 : nil)
                .padding(.horizontal, 8)
            Text("Scan it.\nMeasure it.")
                .font(.system(size: min(headlineSize, 64), weight: .bold, design: .rounded)) // capped at 64 points, so it still fits under the scene
                .foregroundStyle(Color.fsInk)
                .accessibilityAddTraits(.isHeader)
            // the not-a-medical-device line is on the first screen at every text size: at the Accessibility sizes
            // the paragraph runs below the button, so the line goes above it there
            if typeSize.isAccessibilitySize { SafetyStrip() }
            Text("Footscan turns a walk round your foot with your iPhone into a 3D model in real millimetres. Try it: drag the phone round the foot above.")
                .font(.body).foregroundStyle(Color.fsMuted)
            if !typeSize.isAccessibilitySize { SafetyStrip() }
        }
    }

    private var safety: some View {
        VStack(alignment: .leading, spacing: 14) {
            header("Before anything else", "Please read these and tick all four. They stay true for every scan.", symbol: "checkmark.shield.fill")
            ForEach(Array(Self.acknowledgments.enumerated()), id: \.offset) { i, ack in
                if i == Self.breakInIndex {
                    // the days, the skin check and the stop rule in full, inside the card of the point that says them
                    // in short, under its words, so they read as that point's; closed, the fourth point is right below
                    VStack(alignment: .leading, spacing: 12) {
                        ackButton(i, ack, inCard: false)
                        DisclosureGroup(isExpanded: $breakInOpen) {
                            BreakInDetails()
                                // cut to its card's rounded shape (CardModifier's), here only: opened in the
                                // disclosure, its shadow was cut off square at the disclosure's edges and showed as a
                                // faint square-cornered background behind the rounded corners
                                .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
                                .padding(.top, 8)
                        } label: {
                            Text(Self.breakInLabel(open: breakInOpen))
                                .font(.subheadline.weight(.semibold))
                                .multilineTextAlignment(.leading)
                        }
                        .disclosureGroupStyle(BrandDisclosureStyle())
                    }
                    .card(padding: 16)
                    .overlay(ackBorder(i))
                } else {
                    ackButton(i, ack, inCard: true)
                }
            }
        }
    }

    /// One point to tick. ``inCard``: the point is a card of its own; otherwise its card also holds what opens under
    /// it, and the whole row is still the tick's button.
    private func ackButton(_ i: Int, _ ack: (String, String), inCard: Bool) -> some View {
        Button {
            if acks.contains(i) { acks.remove(i) } else { acks.insert(i) }
        } label: {
            let row = HStack(alignment: .top, spacing: 14) {
                ZStack {
                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                        .fill(acks.contains(i) ? Color.fsBrand : Color.fsSurface)
                        .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous)
                            .stroke(acks.contains(i) ? Color.fsBrand : Color.fsLine, lineWidth: 2))
                    Image(systemName: "checkmark")
                        .font(.system(size: 14, weight: .heavy))
                        .foregroundStyle(Color.fsBrandInk)
                        .scaleEffect(acks.contains(i) ? 1 : 0.2)
                        .opacity(acks.contains(i) ? 1 : 0)
                }
                .frame(width: 28, height: 28)
                VStack(alignment: .leading, spacing: 4) {
                    Text(ack.0).font(.headline).foregroundStyle(Color.fsInk)
                    Text(ack.1).font(.subheadline).foregroundStyle(Color.fsMuted).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
            }
            if inCard {
                row.card(padding: 16).overlay(ackBorder(i))
            } else {
                row.contentShape(Rectangle())  // the whole row ticks it, as a card of its own does
            }
        }
        .buttonStyle(PressableStyle())
        .animation(.spring(duration: 0.3, bounce: 0.5), value: acks)
        .sensoryFeedback(.impact(weight: .light), trigger: acks.contains(i))
        .accessibilityAddTraits(acks.contains(i) ? [.isSelected] : [])
    }

    /// A ticked point's card is ringed in the brand colour.
    private func ackBorder(_ i: Int) -> some View {
        RoundedRectangle(cornerRadius: 22, style: .continuous)
            .stroke(acks.contains(i) ? Color.fsBrand.opacity(0.6) : .clear, lineWidth: 1.5)
    }

    private var howTo: some View {
        VStack(alignment: .leading, spacing: 14) {
            header("Three things make a good scan", "The phone does the measuring. Your part is easy.", symbol: "sparkles")
            tip("sun.max.fill", "Bright, even light", "No harsh shadows. Matte things scan best; shiny or plain white ones come out patchy.", 0)
            tip("arrow.trianglehead.2.clockwise.rotate.90", "Walk all the way round", "Slowly, keeping it in the middle of the screen. Then a lap higher up, looking down. 2 or 3 laps in all.", 1)
            // the scan an insole is made from is the sole, facing up (Subject.rightSole's get-ready list)
            tip("person.2.fill", "Keep it still, and let a helper scan", "What's scanned stays still while someone else walks round with the phone. For the sole: lie face down with the knee bent, sole to the ceiling. Each kind of scan has its own short get-ready list first.", 2)
        }
    }

    private var cameraPage: some View {
        VStack(alignment: .leading, spacing: 16) {
            header("The camera", "Scanning uses the camera (and, on iPhones that have one, the LiDAR sensor next to it). Nothing leaves this phone unless you send it.", symbol: "camera.aperture")
            HStack(spacing: 14) {
                Image(systemName: cameraSymbol)
                    .font(.system(size: 30, weight: .semibold))
                    .foregroundStyle(camera == .authorized ? Color.fsOK : Color.fsBrand)
                    .symbolEffect(.bounce, value: camera == .authorized)
                    .frame(width: 44)
                VStack(alignment: .leading, spacing: 3) {
                    Text(cameraTitle).font(.headline)
                    Text(cameraDetail).font(.subheadline).foregroundStyle(Color.fsMuted)
                }
            }
            .card()
            if camera == .denied {
                Button("Open Settings") {
                    if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
                }
                .buttonStyle(SecondaryButtonStyle())
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.didBecomeActiveNotification)) { _ in
            camera = AVCaptureDevice.authorizationStatus(for: .video)
        }
    }

    private var studioPage: some View {
        VStack(alignment: .leading, spacing: 16) {
            header("Send scans to your computer", "Optional. Connect to the Footscan studio once and every finished scan is sent there by itself.", symbol: "desktopcomputer.and.arrow.down")
            HStack(spacing: 14) {
                Image(systemName: studio.link == nil ? "desktopcomputer" : "checkmark.circle.fill")
                    .font(.system(size: 28, weight: .semibold))
                    .foregroundStyle(studio.link == nil ? Color.fsBrand : Color.fsOK)
                    .contentTransition(.symbolEffect(.replace))
                    .frame(width: 44)
                VStack(alignment: .leading, spacing: 3) {
                    Text(studio.link == nil ? "Not connected" : "Connected to \(studio.link!.host)").font(.headline)
                    Text(studio.link == nil
                         ? "On your computer, open the Footscan studio, go to Import 3D and tap Show the connect code. Then tap Connect and point the camera at it."
                         : "Finished scans will be sent there by themselves.")
                        .font(.subheadline).foregroundStyle(Color.fsMuted)
                }
            }
            .card()
            if studio.link == nil {
                Button("Connect now") { showStudio = true }.buttonStyle(SecondaryButtonStyle())
            }
        }
    }

    private var controls: some View {
        HStack(spacing: 12) {
            if Self.canGoBack(from: page, camera: camera) {
                Button { back() } label: { Image(systemName: "chevron.left").font(.headline) }
                    .buttonStyle(SecondaryButtonStyle())
                    .frame(width: 64)
                    .accessibilityLabel("Back")
            }
            Button(nextTitle) { goForward() }
            .buttonStyle(PrimaryButtonStyle())
            .disabled(page == .safety && acks.count < Self.acknowledgments.count)
        }
    }

    /// Going forward, by Continue or by a swipe: on the camera page before iOS has asked, it shows iOS's own camera
    /// prompt, where the person says yes or no; everywhere else it moves on. App Review (guideline 5.1.1(iv), and
    /// Apple's privacy guidance) turns away a page shown before the system prompt that can be left without seeing
    /// the prompt, so there is no "Not now", a swipe asks just as Continue does, and Back is gone from that page
    /// until iOS has asked (``canGoBack(from:camera:)``). Once iOS has asked, whatever the answer, it moves on.
    enum CameraStep: Equatable { case ask, moveOn }
    static func forwardStep(from page: Page, camera status: AVAuthorizationStatus) -> CameraStep {
        page == .camera && status == .notDetermined ? .ask : .moveOn
    }

    /// Back (the button, or a swipe the other way): not from the first page, and not from the camera page while it
    /// stands before iOS's prompt, which may only lead to the prompt.
    static func canGoBack(from page: Page, camera status: AVAuthorizationStatus) -> Bool {
        page != .welcome && forwardStep(from: page, camera: status) == .moveOn
    }

    private func goForward() {
        guard Self.forwardStep(from: page, camera: camera) == .ask else { next(); return }
        askCamera()
    }

    /// Ask once; if allowed, carry straight on. If not, the page stays to say where to turn it on, and Continue moves on.
    private func askCamera() {
        guard !askingCamera else { return }
        askingCamera = true
        AVCaptureDevice.requestAccess(for: .video) { granted in
            Task { @MainActor in
                askingCamera = false
                camera = AVCaptureDevice.authorizationStatus(for: .video)
                if granted {
                    try? await Task.sleep(for: .milliseconds(650)) // let the tick land first
                    if page == .camera { next() }
                }
            }
        }
    }

    // MARK: helpers

    private func header(_ title: String, _ detail: String, symbol: String? = nil) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if let symbol { PageIllustration(symbol: symbol).padding(.bottom, 10) }
            Text(title).font(.system(.title, design: .rounded, weight: .bold)).foregroundStyle(Color.fsInk)
            Text(detail).font(.body).foregroundStyle(Color.fsMuted)
        }
        .padding(.bottom, 4)
    }

    private func tip(_ symbol: String, _ title: String, _ detail: String, _ index: Int) -> some View {
        HStack(alignment: .top, spacing: 14) {
            Image(systemName: symbol)
                .font(.system(size: 22, weight: .semibold))
                .foregroundStyle(Color.fsBrand)
                .frame(width: 44, height: 44)
                .background(Color.fsBrandSoft, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.headline)
                Text(detail).font(.subheadline).foregroundStyle(Color.fsMuted).fixedSize(horizontal: false, vertical: true)
            }
        }
        .card(padding: 16)
        .modifier(StaggeredAppear(index: index))
    }

    private var nextTitle: String {
        switch page {
        case .welcome: "Get started"
        case .safety: acks.count < Self.acknowledgments.count ? "Tick all four to continue" : "I agree"
        case .studio: "Start scanning"
        default: "Continue"
        }
    }

    private var cameraSymbol: String {
        switch camera {
        case .authorized: "checkmark.circle.fill"
        case .denied, .restricted: "camera.badge.ellipsis"
        default: "camera.fill"
        }
    }
    private var cameraTitle: String {
        switch camera {
        case .authorized: "Camera allowed"
        case .denied: "Camera is off for this app"
        case .restricted: "Camera is blocked on this iPhone"
        default: "Not asked yet"
        }
    }
    private var cameraDetail: String {
        switch camera {
        case .authorized: "You're ready to scan."
        case .denied: "Turn it on in Settings > Footscan > Camera."
        // Screen Time or the phone's management: Footscan's own switch can't lift it, so no Open Settings either
        case .restricted: CameraAccess.blockedMessage
        default: "iOS will ask once."
        }
    }

    private func next() {
        if page == .safety && acks.count < Self.acknowledgments.count { return }
        if page == .safety && settings.safetyAcknowledgedAt == nil { settings.safetyAcknowledgedAt = Date() }
        guard let n = Page(rawValue: page.rawValue + 1) else {
            withAnimation(.smooth) { settings.onboarded = true }
            return
        }
        forward = true
        withAnimation(.spring(duration: 0.5, bounce: 0.15)) { page = n }
    }

    private func back() {
        guard Self.canGoBack(from: page, camera: camera), let p = Page(rawValue: page.rawValue - 1) else { return }
        forward = false
        withAnimation(.spring(duration: 0.5, bounce: 0.15)) { page = p }
    }
}

/// Rises into place a beat after the one before it.
struct StaggeredAppear: ViewModifier {
    let index: Int
    @State private var shown = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func body(content: Content) -> some View {
        content
            .opacity(shown || reduceMotion ? 1 : 0)
            .offset(y: shown || reduceMotion ? 0 : 22)
            .onAppear {
                withAnimation(.spring(duration: 0.55, bounce: 0.25).delay(0.08 + Double(index) * 0.08)) { shown = true }
            }
    }
}

/// A big symbol in a soft disc, at the top of each intro page.
struct PageIllustration: View {
    let symbol: String
    @State private var shown = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ZStack {
            Circle().fill(Color.fsBrandSoft).frame(width: 96, height: 96)
            Circle().stroke(Color.fsBrand.opacity(0.15), lineWidth: 10).frame(width: 118, height: 118)
                .scaleEffect(shown || reduceMotion ? 1 : 0.7).opacity(shown || reduceMotion ? 1 : 0)
            Image(systemName: symbol)
                .font(.system(size: 40, weight: .semibold))
                .foregroundStyle(Color.fsBrand)
                .symbolEffect(.bounce, value: shown)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityHidden(true)
        .onAppear { withAnimation(.spring(duration: 0.6, bounce: 0.4).delay(0.1)) { shown = true } }
    }
}
