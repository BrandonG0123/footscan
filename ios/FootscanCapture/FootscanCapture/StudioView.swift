// Connecting the app to the studio, by scanning the code it shows.
import PhotosUI
import SwiftUI
import VisionKit

@MainActor
@Observable
final class StudioConnection {
    var link: StudioLink?
    private(set) var key: String?
    var status: String?
    /// Goes up by one on every successful connect, including reconnecting to
    /// the same studio, so waiting scans can be sent then.
    private(set) var connections = 0
    /// Goes up by one on every Disconnect. A connect or a test still waiting on the studio when it happened drops
    /// its answer, so a studio the person disconnected from isn't connected again (with its key saved) a moment later.
    private(set) var disconnects = 0

    init() {
        StudioStore.removeLeftoverKey() // a key an earlier install left behind (docs/PRIVACY.md)
        if let saved = StudioStore.load() { link = saved.link; key = saved.key }
    }

    var client: StudioClient? {
        guard let link, let key else { return nil }
        return StudioClient(link: link, key: key)
    }

    /// Try a connect code; save it only if the studio answers to it (at any of its addresses).
    func connect(_ text: String) async -> Bool {
        // one at a time: two codes connecting at once would leave whichever answered last, and waiting scans
        // would go there
        guard !connecting else {
            // said on the studio screen, so a code that came in meanwhile (a link, a screenshot) isn't lost unseen
            status = Self.busyConnecting
            return false
        }
        connecting = true
        defer { connecting = false }
        pendingSwitch = nil // connecting any way answers the question
        guard let parsed = StudioStore.parse(text) else {
            if let other = StudioStore.parse(text, allowPublic: true) {
                status = other.link.fingerprint != nil
                    // the person's own computer, at an address that isn't its home-network or Tailscale one
                    ? "This code names \(other.link.host), which isn't an address on your home network or Tailscale. This app connects to your studio only at one of those: start Footscan on that computer on your Wi-Fi (or with Tailscale on), show the connect code again and scan it."
                    : "This app connects only to a studio on your own computer, over your Wi-Fi or Tailscale, not to one at a public internet address. Show the connect code in the studio on that computer and scan it."
            } else {
                status = "That isn't a Footscan studio code. In the studio, open Import 3D and tap Show the connect code."
            }
            return false
        }
        status = "Checking \(parsed.link.addresses.map(StudioLink.host(of:)).joined(separator: " and "))…"
        let started = disconnects
        let reached: StudioClient
        do {
            reached = try await StudioClient(link: parsed.link, key: parsed.key).reach()
        } catch {
            if disconnects == started { status = error.localizedDescription }
            return false
        }
        // disconnected while the studio was being checked: that was the last word, and "Disconnected" stays on screen
        guard disconnects == started else { return false }
        guard StudioStore.save(reached.link, key: parsed.key) else {
            status = "The studio answered, but this phone couldn't keep its key (the iPhone's Keychain refused it). Try again; if it keeps happening, restart the phone."
            return false
        }
        link = reached.link
        key = parsed.key
        connections += 1
        status = "Connected to \(Self.describe(reached.link.url))."
        return true
    }

    nonisolated static let busyConnecting = "Still checking the last code. Once it has finished, use the new one again."

    /// A connect code that came from outside the app (a link, or the iPhone's own Camera app), waiting for a yes on
    /// the studio screen: to connect at all when no studio is connected, or to put this studio in place of the
    /// connected one. The studio's own Scan the code and screenshot paths don't ask: the person chose to connect
    /// there.
    var pendingSwitch: (code: String, address: String, at: Date)?
    /// A connect is under way (checking the studio answers): another waits until it's done.
    private(set) var connecting = false
    /// A question older than this isn't shown: the link was opened while something else covered the screen, and
    /// turning up later, out of the blue, it would only confuse.
    nonisolated static let switchQuestionLasts: TimeInterval = 5 * 60

    /// The pending switch, if it's recent enough to ask about.
    func currentSwitch(now: Date = .now) -> (code: String, address: String, at: Date)? {
        guard let p = pendingSwitch, Self.stillAsking(since: p.at, now: now) else { return nil }
        return p
    }

    nonisolated static func stillAsking(since asked: Date, now: Date) -> Bool {
        let age = now.timeIntervalSince(asked)
        return age >= 0 && age < switchQuestionLasts
    }

    /// A code from outside the app: asked about first, whether or not a studio is connected. Once connected, scans
    /// waiting to go are sent by themselves, so a link opened by mistake (or sent by someone else) mustn't pair
    /// the phone with a studio nobody said yes to. Only the connected studio again (a new key, say) connects
    /// without asking; a code that isn't a studio code goes to connect(), which says why.
    func open(_ code: String) async {
        if let address = Self.studioToAskAbout(in: code, connected: link) {
            pendingSwitch = (code, address, .now)
            status = nil
            return
        }
        _ = await connect(code)
    }

    /// Yes to the pending question: connect to the studio the link named.
    func confirmSwitch() async {
        guard let pending = currentSwitch() else { pendingSwitch = nil; return }
        guard !connecting else { status = Self.busyConnecting; return } // the question stays, to answer once it's done
        pendingSwitch = nil
        _ = await connect(pending.code)
    }

    /// The address of the studio `code` names, to ask about before connecting: when nothing is connected, and
    /// when it's a different studio from `connected`. nil when it's the connected studio again (a new key, say),
    /// or when it isn't a studio code at all (connect() then says why).
    nonisolated static func studioToAskAbout(in code: String, connected: StudioLink?) -> String? {
        guard let parsed = StudioStore.parse(code) else { return nil }
        if let connected, connected.isSameStudio(as: parsed.link) { return nil }
        return describe(parsed.link.url)
    }

    /// Test the connection: try every address the studio has, and say which one answered.
    func check() async {
        guard let client else { return }
        status = "Checking…"
        let started = disconnects
        do {
            let reached = try await client.reach()
            guard disconnects == started else { return } // disconnected meanwhile: nothing to say about that studio
            remember(reached.link)
            status = "The studio is answering at \(Self.describe(reached.link.url))."
            connections += 1 // back in touch: let waiting scans go
        } catch {
            if disconnects == started { status = error.localizedDescription }
        }
    }

    /// Before opening the studio's camera page: use whichever address answers from here. Quiet: if none
    /// does, the page itself says it couldn't reach the studio.
    func findAddress() async {
        guard let client, !client.link.alternates.isEmpty,
              let reached = try? await client.reach(timeout: 3) else { return }
        remember(reached.link)
    }

    /// The studio answered at this address: use it first from now on. Ignored if the studio changed meanwhile.
    func remember(_ reached: StudioLink) {
        guard let link, reached != link, Set(reached.addresses) == Set(link.addresses),
              reached.fingerprint == link.fingerprint, key != nil else { return }
        self.link = reached
        StudioStore.saveLink(reached) // only the address order changed: the key in the Keychain stays as it is
    }

    /// "100.88.1.2 (Tailscale)": the address, and how it's reached.
    nonisolated static func describe(_ url: URL) -> String {
        let host = StudioLink.host(of: url)
        return StudioAddressKind(host: host).label.map { "\(host) (\($0))" } ?? host
    }

    func disconnect() {
        disconnects += 1 // first: even if the key can't be removed, a connect under way mustn't save another studio
        guard StudioStore.clear() else {
            status = "Couldn't remove the studio's key from this phone. Try Disconnect again."
            return
        }
        link = nil
        key = nil
        status = "Disconnected. Scans stay on this phone."
    }
}

struct StudioView: View {
    @Environment(StudioConnection.self) private var studio
    /// The numbered dots of the connect steps grow with the text, so a large number still fits inside.
    @ScaledMetric(relativeTo: .headline) private var stepDot: CGFloat = 28
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var scanning = false
    @State private var confirmDisconnect = false
    /// A screenshot or photo of the code, chosen instead of pointing the camera at it.
    @State private var picture: PhotosPickerItem?
    /// A connect is under way (from the camera or a picture): one at a time, so their answers can't cross.
    @State private var connecting = false

    private var canScan: Bool { DataScannerViewController.isSupported && DataScannerViewController.isAvailable }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    PageIllustration(symbol: studio.link == nil ? "desktopcomputer" : "desktopcomputer.and.arrow.down")
                    VStack(alignment: .leading, spacing: 6) {
                        Text(studio.link == nil ? "Connect to your studio" : "Your studio")
                            .font(.system(.title, design: .rounded, weight: .bold))
                        Text("Scans go straight from this phone to the Footscan studio on your computer: over your Wi-Fi at home, or over Tailscale from anywhere if the studio has it.")
                            .foregroundStyle(Color.fsMuted)
                    }
                    if let pending = studio.currentSwitch() { switchQuestion(pending.address, replacing: studio.link != nil) }
                    if let link = studio.link { connected(link) } else { howTo }
                    // At the accessibility text sizes the buttons pinned to the bottom took half the screen, leaving
                    // the steps to scroll in the top half: there they come after the steps instead.
                    if typeSize.isAccessibilitySize { actions }
                    if let status = studio.status {
                        Label(status, systemImage: "info.circle")
                            .font(.footnote).foregroundStyle(Color.fsMuted)
                            .transition(.opacity)
                    }
                }
                .padding(20)
                .animation(.smooth, value: studio.status)
                .animation(.smooth, value: studio.link)
            }
            .background(Color.fsBackground.ignoresSafeArea())
            .safeAreaInset(edge: .bottom) {
                if !typeSize.isAccessibilitySize {
                    actions
                        .padding(.horizontal, 20).padding(.vertical, 10)
                        .background(.bar)
                }
            }
            .onChange(of: picture) { _, item in
                guard let item else { return }
                picture = nil // first, so the same picture can be chosen again later
                guard !connecting else { return }
                connecting = true
                Task {
                    await connect(from: item)
                    connecting = false
                }
            }
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
            .sheet(isPresented: $scanning) {
                CodeScanner { text in
                    scanning = false
                    guard !connecting else { return }
                    connecting = true
                    Task {
                        _ = await studio.connect(text)
                        connecting = false
                    }
                }
                .ignoresSafeArea()
            }
            .confirmationDialog("Disconnect from this studio?", isPresented: $confirmDisconnect, titleVisibility: .visible) {
                Button("Disconnect", role: .destructive) { studio.disconnect() }
            } message: {
                Text("Scans stay on this phone. You can connect again with the code.")
            }
        }
        .tint(.fsBrand)
        // a tap you can feel on connecting to a studio: not on Disconnect, nor when only the address it answered
        // at changed (Test the connection)
        .sensoryFeedback(.success, trigger: studio.link) { old, new in
            guard let new else { return false }
            return old.map { !$0.isSameStudio(as: new) } ?? true
        }
    }

    /// Connect with the code: the camera, or a screenshot of it.
    private var actions: some View {
        VStack(spacing: 8) {
            Group {
                if studio.link == nil {
                    Button { scanning = true } label: { Label("Scan the studio's code", systemImage: "qrcode.viewfinder") }
                        .buttonStyle(PrimaryButtonStyle())
                } else {
                    Button { scanning = true } label: { Label("Connect to a different studio", systemImage: "qrcode.viewfinder") }
                        .buttonStyle(SecondaryButtonStyle())
                }
            }
            .disabled(!canScan || connecting || studio.connecting)
            // the code on this phone's own screen (a remote-desktop app), or sent as a picture
            PhotosPicker(selection: $picture, matching: .images) {
                Label("Use a screenshot of the code", systemImage: "photo.on.rectangle")
                    .font(.subheadline.weight(.semibold))
            }
            .disabled(connecting || studio.connecting)
        }
    }

    /// Read the connect code from the chosen picture, and connect with it.
    private func connect(from item: PhotosPickerItem) async {
        studio.status = "Reading the picture…"
        guard let data = try? await item.loadTransferable(type: Data.self),
              let codes = await CodeInPicture.codes(inPicture: data) else {
            studio.status = "Couldn't open that picture. Choose it again, or scan the code with the camera."
            return
        }
        guard let code = codes.first else {
            studio.status = CodeInPicture.noneFound
            return
        }
        if await studio.connect(code) {
            studio.status = (studio.status.map { $0 + " " } ?? "") + CodeInPicture.deleteIt
        }
    }

    private var howTo: some View {
        VStack(alignment: .leading, spacing: 12) {
            step(1, "On your computer, open the Footscan studio")
            step(2, "Go to Import 3D and tap Show the connect code")
            step(3, "Tap Scan below and point this camera at it, or use a screenshot of it")
            if !canScan {
                Text("This device can't read codes with its camera. Point the iPhone's Camera app at the code instead (it opens this app), or take a screenshot of the code and use that.")
                    .font(.footnote).foregroundStyle(Color.fsWarn)
            }
        }
        .card()
    }

    private func step(_ n: Int, _ text: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text("\(n)").font(.headline).foregroundStyle(Color.fsBrandInk)
                .frame(width: stepDot, height: stepDot).background(Color.fsBrand, in: Circle())
            Text(text).font(.body).foregroundStyle(Color.fsInk).padding(.top, 3)
        }
    }

    /// A link named a studio: connect to it, or not. `replacing`: a different studio is connected now, and this one
    /// would take its place. Decided when shown, so after a Disconnect the question reads as connecting afresh.
    private func switchQuestion(_ address: String, replacing: Bool) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            if replacing {
                Label("Connect to a different studio?", systemImage: "arrow.left.arrow.right").font(.headline)
                Text("The code you opened is for the studio at \(address). Scans waiting to be sent would go there instead. "
                     + "Only connect if it's your own studio.")
                    .font(.subheadline).foregroundStyle(Color.fsMuted)
            } else {
                Label("Connect to the studio at \(address)?", systemImage: "link").font(.headline)
                Text("Scans you send will go there. Only connect if it's your own studio.")
                    .font(.subheadline).foregroundStyle(Color.fsMuted)
            }
            HStack {
                // just "Connect": the address is in the heading or the line under it, and with it the button
                // wrapped to three lines beside its neighbour (a Wi-Fi name after the address)
                Button("Connect") { Task { await studio.confirmSwitch() } }
                    .buttonStyle(PrimaryButtonStyle())
                    .disabled(studio.connecting)
                Button(replacing ? "Keep this one" : "Don't connect") { studio.pendingSwitch = nil }
                    .buttonStyle(SecondaryButtonStyle())
            }
        }
        .card()
    }

    private func connected(_ link: StudioLink) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                Image(systemName: "checkmark.circle.fill").font(.title2).foregroundStyle(Color.fsOK)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Connected").font(.headline)
                    ForEach(link.addresses, id: \.self) { address in
                        Text(StudioConnection.describe(address)).font(.subheadline.monospaced()).foregroundStyle(Color.fsMuted)
                    }
                }
            }
            Label(link.fingerprint == nil ? "Public address, checked the normal way (development builds only)" : "Talks only to this studio's computer (its certificate is pinned)",
                  systemImage: "lock.fill")
                .font(.footnote).foregroundStyle(Color.fsMuted)
            HStack {
                Button("Test the connection") { Task { await studio.check() } }
                Spacer()
                Button("Disconnect", role: .destructive) { confirmDisconnect = true }
                    .disabled(connecting || studio.connecting) // one at a time: once the code being checked has its answer
            }
            .font(.subheadline.weight(.semibold))
        }
        .card()
    }
}

/// The camera, looking for a QR code; reports the first one it reads.
struct CodeScanner: UIViewControllerRepresentable {
    var onCode: (String) -> Void

    func makeUIViewController(context: Context) -> DataScannerViewController {
        let vc = DataScannerViewController(recognizedDataTypes: [.barcode(symbologies: [.qr])],
                                           qualityLevel: .balanced, isHighlightingEnabled: true)
        vc.delegate = context.coordinator
        try? vc.startScanning()
        return vc
    }

    func updateUIViewController(_ vc: DataScannerViewController, context: Context) {}

    func makeCoordinator() -> Coordinator { Coordinator(onCode: onCode) }

    final class Coordinator: NSObject, DataScannerViewControllerDelegate {
        let onCode: (String) -> Void
        private var done = false
        init(onCode: @escaping (String) -> Void) { self.onCode = onCode }

        func dataScanner(_ scanner: DataScannerViewController, didAdd items: [RecognizedItem], allItems: [RecognizedItem]) {
            for case .barcode(let code) in items {
                guard !done, let text = code.payloadStringValue else { continue }
                done = true
                scanner.stopScanning()
                onCode(text)
                return
            }
        }
    }
}
