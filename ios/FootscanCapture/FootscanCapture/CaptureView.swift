// The capture itself: Apple's Object Capture, with plain-language coaching.
//
// Object Capture does the hard parts: it tracks the phone with ARKit, uses
// LiDAR to find the object and give the model real-world size, shows which
// sides still need photos, and only keeps sharp, useful shots. The steps:
//
//   ready      -> point at the object, tap Continue
//   detecting  -> a box appears round it; adjust, tap Start capture
//                 (for a sole: the checks to make first, and after a
//                 refusal, what went wrong last time)
//   capturing  -> walk all the way round slowly; a ring fills in
//                 (after one lap: Finish, or Another lap higher up)
//   finishing  -> it saves the last photos
//   completed  -> on to building the model
import Combine
import RealityKit
import SwiftUI

struct CaptureView: View {
    let scan: Scan
    /// Scanning again after the studio refused the last one: what went wrong then, shown until capture starts.
    var retake: [RetakeAdvice] = []
    var onDone: (Scan) -> Void
    var onCancel: () -> Void

    @State private var session: ObjectCaptureSession?
    @State private var passes = 1
    /// A lap has been completed: Object Capture's ring has photos from every side. Finish waits for this.
    @State private var allSides = false
    @State private var startError: String?
    /// Object Capture stopped by itself partway: what to say about it.
    @State private var stopped: CaptureStopped.Words?
    @State private var releaseScreen: (() -> Void)?
    /// The X was tapped after photos were taken: ask before ending the scan (a helper's thumb can hit it halfway
    /// round a foot, and the person scanned may have gone by the time anyone notices).
    @State private var confirmCancel = false
    /// Photos taken when the X was tapped: the session may end (fail) while the question is open.
    @State private var shotsWhenAsked = 0
    /// How hot the phone is: a long capture warms it, and iOS slows a hot phone down.
    @State private var thermal = ProcessInfo.processInfo.thermalState

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            if let session {
                // The camera view gets its own space and nothing is drawn over its
                // middle or bottom, where Object Capture draws the box and the
                // progress ring: the hints sit along its top edge, the
                // instructions and buttons in a panel below it.
                VStack(spacing: 8) {
                    ObjectCaptureView(session: session)
                        .clipShape(RoundedRectangle(cornerRadius: 28, style: .continuous))
                        .overlay(alignment: .top) {
                            VStack(spacing: 6) {
                                Controls(session: session, subject: scan.record?.subject ?? .other, retake: retake, passes: $passes,
                                         allSides: $allSides, part: .top, onCancel: askCancel)
                                // over the camera's top edge, like the hints: the camera view never changes size mid-lap
                                if let hot = CaptureCoaching.thermalWarning(thermal) {
                                    Label(hot, systemImage: "thermometer.sun.fill")
                                        .font(.footnote.weight(.semibold))
                                        .foregroundStyle(Color.fsAccentInk)
                                        .padding(.horizontal, 14).padding(.vertical, 8)
                                        .frame(maxWidth: .infinity, alignment: .leading)
                                        .background(Color.fsAccent, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                                        .padding(.horizontal, 12)
                                        .transition(.move(edge: .top).combined(with: .opacity))
                                }
                            }
                        }
                    Controls(session: session, subject: scan.record?.subject ?? .other, retake: retake, passes: $passes,
                             allSides: $allSides, part: .panel, onCancel: askCancel)
                }
                .task { await follow(session) }
            } else if let stopped {
                VStack(spacing: 14) {
                    Text(stopped.title).font(.title3.weight(.bold))
                    Text(stopped.body)
                    if let cause = stopped.cause {
                        Label(cause, systemImage: "exclamationmark.triangle.fill").foregroundStyle(Color.fsWarn)
                    }
                    Text(stopped.detail).font(.footnote).foregroundStyle(.white.opacity(0.6))
                    Button("Back") {
                        // nothing was kept: no empty scan left in the list
                        if scan.photoCount == 0 { ScanStore.delete(scan) }
                        onCancel()
                    }
                    .buttonStyle(.borderedProminent).padding(.top, 6)
                }
                .foregroundStyle(.white)
                .multilineTextAlignment(.center)
                .padding(24)
            } else if let startError {
                VStack(spacing: 16) {
                    Text(startError).foregroundStyle(.white).multilineTextAlignment(.center)
                    Button("Back", action: onCancel).buttonStyle(.borderedProminent)
                }.padding()
            } else {
                ProgressView().tint(.white)
            }
        }
        .onAppear {
            // no dimming halfway round; onAppear can come twice without an onDisappear between, and a second claim
            // would leave the first never let go (the screen kept on after the capture)
            if releaseScreen == nil { releaseScreen = KeepAlive.screen() }
            start()
        }
        .onDisappear { releaseScreen?(); releaseScreen = nil }
        .onReceive(NotificationCenter.default.publisher(for: ProcessInfo.thermalStateDidChangeNotification)
            .receive(on: DispatchQueue.main)) { _ in
            let now = ProcessInfo.processInfo.thermalState
            if now != thermal, let hot = CaptureCoaching.thermalWarning(now) { CaptureCoaching.announce(hot) }
            withAnimation(.smooth) { thermal = now }
        }
        .statusBarHidden()
        .confirmationDialog("Stop this scan?", isPresented: $confirmCancel, titleVisibility: .visible) {
            Button("Stop scanning", role: .destructive, action: cancel)
            Button("Keep scanning", role: .cancel) {}
        } message: {
            Text("The photos taken so far stay on the phone, but this scan won't go on from here.")
        }
        // the session ended under the question (it failed, or finished): nothing left to stop
        .onChange(of: session == nil) { _, ended in if ended { confirmCancel = false } }
    }

    /// Before any photo there's nothing to lose: cancel at once. After, ask first.
    private func askCancel() {
        shotsWhenAsked = session?.numberOfShotsTaken ?? 0
        if shotsWhenAsked > 0 { confirmCancel = true } else { cancel() }
    }

    private func start() {
        guard session == nil else { return }
        guard ObjectCaptureSession.isSupported else {
            startError = "This device can't run Object Capture. It needs an iPhone or iPad with LiDAR."
            return
        }
        var config = ObjectCaptureSession.Configuration()
        config.checkpointDirectory = scan.checkpoint
        config.isOverCaptureEnabled = false
        let s = ObjectCaptureSession()
        s.start(imagesDirectory: scan.images, configuration: config)
        session = s
    }

    /// Watch the session's state; when it has saved everything, hand over.
    private func follow(_ session: ObjectCaptureSession) async {
        for await state in session.stateUpdates {
            switch state {
            case .completed:
                var rec = scan.record
                rec?.shotsTaken = session.numberOfShotsTaken
                rec?.scanPasses = passes
                if let rec { scan.save(rec) }
                self.session = nil // free the camera and memory before the model is built
                onDone(scan)
                return
            case .failed(let error):
                // the photos actually saved (what the scan's page builds from), not the session's count, which can
                // include shots it hadn't finished writing when it stopped
                let photos = scan.photoCount
                var rec = scan.record
                rec?.error = error.localizedDescription
                rec?.shotsTaken = photos
                rec?.scanPasses = passes
                if let rec { scan.save(rec) }
                stopped = CaptureStopped.words(photos: photos, error: error.localizedDescription,
                                               free: DiskSpace.available(),
                                               hot: ProcessInfo.processInfo.thermalState.rawValue
                                                   >= ProcessInfo.ThermalState.serious.rawValue)
                UINotificationFeedbackGenerator().notificationOccurred(.error)
                self.session = nil
                return
            default:
                continue
            }
        }
    }

    private func cancel() {
        let shots = max(session?.numberOfShotsTaken ?? 0, shotsWhenAsked)
        if shots > 0, var rec = scan.record {
            // stopped partway on purpose: kept, but home doesn't ask for it to be built (ScanRecord.stoppedEarly)
            rec.stoppedEarly = Date()
            rec.shotsTaken = shots
            rec.scanPasses = passes
            scan.save(rec)
        }
        session?.cancel()
        session = nil
        onCancel()
    }
}

/// What the screen says when Object Capture stops by itself partway (it failed: not the person's own Stop). Its
/// own error is technical, so it comes last; first what was kept, what to do, and a likely cause the phone can see.
enum CaptureStopped {
    struct Words: Equatable {
        var title: String
        var body: String
        /// A cause the phone can see for itself (short of space, too hot), when there is one.
        var cause: String?
        var detail: String
    }

    /// Free space under this, after a capture has written its photos, makes a full phone a likely cause. A judgment,
    /// not measured: a capture's photos take a few hundred MB, and the 1.5 GB asked for before a capture
    /// (DiskSpace.neededForCapture) is often gone by the end of one that had nothing to do with space.
    static let nearlyFull: Int64 = 300_000_000

    /// `photos`: saved in the scan's folder. `free`: bytes free now (nil: not known). `hot`: thermal state serious or
    /// critical, which outranks space (it's seen for certain; space only makes a cause likely).
    static func words(photos: Int, error: String, free: Int64?, hot: Bool) -> Words {
        let body = switch photos {
        case 0: "No photos were saved, so nothing was kept. Go back and scan again."
        case 1: "The 1 photo taken so far is kept with the scan, but a model needs many more. Go back and scan again."
        default: "The \(photos) photos taken so far are kept with the scan. Its page can build a model from them, though "
            + "a capture stopped partway may be missing a side. Or go back and scan again."
        }
        let cause: String? = if hot {
            "The phone is hot, and iOS slows a hot phone down. Let it cool, out of direct sun, before scanning again."
        } else if let free, free < nearlyFull {
            "The phone is nearly full (\(ByteCountFormatter.string(fromByteCount: free, countStyle: .file)) free). Delete "
                + "some old scans (Settings shows how much they use) or other files before scanning again."
        } else { nil }
        return Words(title: "The capture stopped", body: body, cause: cause, detail: "What the phone said: \(error)")
    }
}

/// The capture's controls: along the camera view's top edge, and in a panel below it.
private struct Controls: View {
    let session: ObjectCaptureSession
    let subject: Subject
    let retake: [RetakeAdvice]
    @Binding var passes: Int
    @Binding var allSides: Bool
    /// The cancel button, photo count and hints (over the top edge of the camera), or the panel below it.
    enum Part { case top, panel }
    var part: Part
    var onCancel: () -> Void
    @State private var announcedTips = TipRepeats()
    /// Counts each warning said, for its buzz: the helper walking round may be watching the foot, not the screen.
    @State private var warningsSaid = 0

    static let legsFlatPhotos = 40
    private var enoughPhotos: Bool { subject.scanKind == "sole_hanging" && session.numberOfShotsTaken >= Self.legsFlatPhotos }

    /// Where you are: 0 point at it, 1 fit the box, 2 walk round.
    private var stepIndex: Int {
        switch session.state {
        case .ready, .initializing: 0
        case .detecting: 1
        default: 2
        }
    }

    var body: some View {
        Group {
            switch part {
            case .top: top
            case .panel: panel
            }
        }
    }

    private var top: some View {
        VStack(spacing: 0) {
            HStack {
                Button(action: onCancel) {
                    Image(systemName: "xmark").font(.headline).frame(width: 40, height: 40)
                        .background(.ultraThinMaterial, in: Circle())
                }
                .tint(.white)
                .accessibilityLabel("Cancel this scan")
                Spacer()
                if session.state == .capturing {
                    HStack(spacing: 6) {
                        Image(systemName: "camera.fill").font(.caption)
                        Text("\(session.numberOfShotsTaken)")
                            .font(.callout.monospacedDigit().weight(.bold))
                            .contentTransition(.numericText(value: Double(session.numberOfShotsTaken)))
                        Text("photos").font(.callout)
                        Divider().frame(height: 14).overlay(Color.white.opacity(0.4))
                        Image(systemName: allSides ? "checkmark.circle.fill" : "circle.dashed")
                            .foregroundStyle(allSides ? Color.fsAccent : .white)
                            .contentTransition(.symbolEffect(.replace))
                        Text(allSides ? "All sides" : "Sides").font(.callout.weight(allSides ? .bold : .regular))
                    }
                    .accessibilityElement(children: .combine)
                    .accessibilityLabel("\(Scan.photosWords(session.numberOfShotsTaken)). \(allSides ? "Every side has photos." : "Not every side has photos yet.")")
                    .foregroundStyle(.white)
                    .padding(.horizontal, 12).padding(.vertical, 8)
                    .background(.ultraThinMaterial, in: Capsule())
                    .animation(.snappy, value: session.numberOfShotsTaken)
                    .transition(.move(edge: .top).combined(with: .opacity))
                }
            }
            .padding(12)
            if let tip = feedbackText {
                Label(tip, systemImage: "exclamationmark.triangle.fill")
                    .font(.headline)
                    .padding(.horizontal, 14).padding(.vertical, 9)
                    .background(Color.fsAccent, in: Capsule())
                    .foregroundStyle(Color.fsAccentInk)
                    .transition(.move(edge: .top).combined(with: .opacity))
                    .padding(.top, 4)
            }
        }
        .animation(.spring(duration: 0.35, bounce: 0.3), value: feedbackText)
    }

    private var panel: some View {
        VStack(spacing: 14) {
            StepDots(index: stepIndex)
            Text(instruction)
                .font(.title3.weight(.semibold))
                .multilineTextAlignment(.center)
                .foregroundStyle(.white)
                .contentTransition(.opacity)
                .fixedSize(horizontal: false, vertical: true)
            if stepIndex < 2 { beforeStart }
            buttons
        }
        .padding(18)
        .frame(maxWidth: .infinity)
        .background(Color.white.opacity(0.08), in: RoundedRectangle(cornerRadius: 28, style: .continuous))
        .environment(\.colorScheme, .dark)
        .padding(.horizontal, 12)
        .padding(.bottom, 8)
        .animation(.spring(duration: 0.45, bounce: 0.2), value: stepIndex)
        // the haptics live here only: the top part is a second copy of this view
        .sensoryFeedback(.selection, trigger: session.numberOfShotsTaken)
        // a lap just went all the way round: not when the flag goes back to false as the next lap starts
        .sensoryFeedback(.success, trigger: session.userCompletedScanPass) { old, new in !old && new }
        // once any lap has gone all the way round, Finish stays available (a further lap only adds photos)
        .onChange(of: session.userCompletedScanPass, initial: true) { _, done in if done { allSides = true } }
        .sensoryFeedback(.impact(weight: .medium), trigger: stepIndex)
        // VoiceOver reads each new instruction and warning out, so whoever holds the phone hears it without
        // looking for it on screen (here only: the top part is a second copy of this view)
        .onChange(of: instruction, initial: true) { _, said in CaptureCoaching.announce(said) }
        .onChange(of: feedbackText) { _, tip in
            // Object Capture's flags flicker on and off while walking round: the same tip at most every few seconds
            if let tip, announcedTips.shouldSay(tip, at: Date()) {
                CaptureCoaching.announce(tip)
                warningsSaid += 1
            }
        }
        // a light warning buzz with each new tip (same few-seconds rule, so a flickering flag doesn't keep buzzing)
        .sensoryFeedback(.warning, trigger: warningsSaid)
    }

    /// Until capture starts: what went wrong last time (after a refusal), and the checks to make before Start.
    private var beforeStart: some View {
        VStack(spacing: 6) {
            ForEach(Array(retake.enumerated()), id: \.offset) { _, a in
                Label("Last time: \(a.title.lowercased())", systemImage: "arrow.uturn.backward.circle.fill")
                    .font(.subheadline.weight(.semibold)).foregroundStyle(Color.fsAccent)
            }
            if let checks = subject.startChecks {
                Text(checks).font(.footnote).foregroundStyle(.white.opacity(0.75))
            }
        }
        .multilineTextAlignment(.center)
        .fixedSize(horizontal: false, vertical: true)
        .transition(.opacity)
    }

    private var instruction: String {
        switch session.state {
        case .initializing: "Getting the camera ready…"
        case .ready:
            switch subject.scanKind {
            case "sole_up": "Point the phone down at the sole, from about arm's length."
            case "sole_hanging": "Stand behind the feet and point the phone at the sole."
            case "impression": "Point the phone at the foam box, from about arm's length."
            default: "Point the phone at it, from about arm's length."
            }
        case .detecting:
            switch subject.scanKind {
            case "sole_up", "sole_hanging": "Drag the box's edges so it holds this foot, past the toe tips and the back of the heel, and a hand's width of the leg. Not the other foot. Then Start."
            case "impression": "Drag the box's edges so it holds the whole foam box, then Start."
            default: "A box appears round it. Drag the box's edges so it holds just the object, then Start."
            }
        case .capturing:
            switch (subject.scanKind, session.userCompletedScanPass) {
            case ("sole_hanging", _):
                enoughPhotos
                    ? "Enough photos. Another sweep a little higher or lower makes it better; or Finish."
                    : "Sweep slowly from the inner side, round behind the foot, to the outer side. Then again higher and lower."
            case ("sole_up", false): "Walk slowly all the way round the foot, looking down at the sole, until the ring is full. Finish unlocks then."
            // the outer side too: a left sole scan whose outer edge came out 8-21 mm in was most likely missing it;
            // and the tips of the toes: looking down at the sole, no real scan has had them, and each read short
            // (docs/scanning-guide.md)
            case ("sole_up", true): "Lap done. Now one more, closer: the arch, the toes, the back of the heel, and low along the outer (little-toe) side. Last, hold the phone level with the toes and go slowly round their tips. Then Finish."
            case ("impression", false): "Walk slowly all the way round, looking down into the print, until the ring is full. Finish unlocks then."
            case ("impression", true): "Lap done. One more, higher up and looking straight down into the print, makes it better. Then Finish."
            case (_, true): "Lap done. Best results: 2 or 3 laps, one higher up looking down, one low. Then Finish."
            default: "Walk slowly all the way round until the ring is full. Finish unlocks then."
            }
        case .finishing: "Saving the last photos…"
        case .completed: "Done."
        case .failed: "Something went wrong."
        @unknown default: ""
        }
    }

    @ViewBuilder private var buttons: some View {
        switch session.state {
        case .ready:
            big("Continue") { _ = session.startDetecting() }
        case .detecting:
            HStack(spacing: 10) {
                Button("Find it again") { session.resetDetection() }
                    .buttonStyle(SecondaryButtonStyle())
                big("Start capture") { session.startCapturing() }
            }
        case .capturing:
            HStack(spacing: 10) {
                if session.userCompletedScanPass {
                    Button("Another lap") {
                        passes += 1
                        session.beginNewScanPass()
                    }
                    .buttonStyle(SecondaryButtonStyle())
                }
                // Not a photo count: twenty photos can all be from one side. Finish waits until
                // Object Capture says a lap went all the way round.
                // Legs flat: the bed is in the way, so Apple's ring can't fill all the way round; enough
                // photos from behind (the side the sole faces) is what counts there.
                let ready = allSides || enoughPhotos
                big(ready ? "Finish" : subject.scanKind == "sole_hanging"
                    ? "Keep sweeping (\(session.numberOfShotsTaken)/\(Self.legsFlatPhotos))" : "Go all the way round") { session.finish() }
                    .disabled(!ready)
            }
        default:
            EmptyView()
        }
    }

    private func big(_ title: String, action: @escaping () -> Void) -> some View {
        Button(title, action: action)
            .buttonStyle(PrimaryButtonStyle(tint: .fsAccent, ink: .fsAccentInk))
    }

    /// Object Capture's own warnings, in footscan's words. The most useful one wins.
    private var feedbackText: String? { CaptureCoaching.tip(session.feedback) }
}

/// Three dots and labels: point at it, fit the box, walk round.
private struct StepDots: View {
    let index: Int
    private let labels = ["Point", "Box", "Walk round"]

    var body: some View {
        HStack(spacing: 8) {
            ForEach(0..<3, id: \.self) { i in
                HStack(spacing: 6) {
                    Circle()
                        .fill(i <= index ? Color.fsAccent : Color.white.opacity(0.3))
                        .frame(width: 8, height: 8)
                    if i == index {
                        Text(labels[i]).font(.caption.weight(.bold)).foregroundStyle(.white)
                            .transition(.opacity.combined(with: .scale(scale: 0.8, anchor: .leading)))
                    }
                }
                if i < 2 { Capsule().fill(i < index ? Color.fsAccent : Color.white.opacity(0.25)).frame(width: 18, height: 2) }
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Step \(index + 1) of 3: \(labels[index])")
    }
}

/// What the capture says beyond Object Capture's own coaching.
enum CaptureCoaching {
    /// Object Capture's own warnings, in footscan's words: the one most worth acting on first, or nil for none.
    /// Light first (nothing else helps in the dark), then the ones that spoil the photos being taken now, then
    /// the one that only wastes time.
    static func tip(_ f: Set<ObjectCaptureSession.Feedback>) -> String? {
        if f.contains(.environmentTooDark) { return "Too dark. Turn on more lights." }
        if f.contains(.environmentLowLight) { return "A bit dark. More light helps." }
        if f.contains(.movingTooFast) { return "Slow down a little." }
        // it has lost what it was scanning: photos now don't add to the model
        if f.contains(.objectNotDetected) { return "Lost track. Point the phone back at it." }
        if f.contains(.objectTooClose) { return "Step back a little." }
        if f.contains(.objectTooFar) { return "Move a little closer." }
        if f.contains(.outOfFieldOfView) { return "Keep it in the middle of the screen." }
        // enough from this angle: more photos here only fill the phone
        if f.contains(.overCapturing) { return "Plenty from here. Move on round to a new angle." }
        return nil
    }

    /// A warning when the phone is hot enough for iOS to slow it down; nil when it's fine.
    static func thermalWarning(_ state: ProcessInfo.ThermalState) -> String? {
        switch state {
        case .serious: "This iPhone is getting hot. iOS slows a hot phone down, which can stop the capture: keep out of direct sun, and let it cool before another scan."
        case .critical: "This iPhone is too hot and iOS is slowing it right down, which can stop the capture. Stop when you can, and let it cool before scanning again."
        default: nil
        }
    }

    /// Say it out loud to VoiceOver, if VoiceOver is on: queued after whatever it's saying, not cutting it off.
    @MainActor static func announce(_ text: String) {
        guard UIAccessibility.isVoiceOverRunning, !text.isEmpty else { return }
        let queued = NSAttributedString(string: text, attributes: [.accessibilitySpeechQueueAnnouncement: true])
        UIAccessibility.post(notification: .announcement, argument: queued)
    }
}

/// When each of Object Capture's tips was last read out, so one that flickers on and off isn't read again and again.
struct TipRepeats {
    /// The same tip isn't read out again sooner than this.
    static let quiet: TimeInterval = 8
    private var last: [String: Date] = [:]

    mutating func shouldSay(_ tip: String, at now: Date) -> Bool {
        if let when = last[tip], now.timeIntervalSince(when) < Self.quiet { return false }
        last[tip] = now
        return true
    }
}
