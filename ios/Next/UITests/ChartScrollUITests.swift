import Network
import XCTest

/// The scroll cost of charts and a 3D page in the chat (item 2028): the fixture chat `n2-charts` (three chart cards and a
/// page) scrolled up and down six times, measured by the app's frame meter (`-DotNextScrollMeter 1`, one line per scroll in
/// `Library/Caches/dotnext-frames.txt`). Three rounds, each its own launch and label: the chart cards with no page drawn,
/// then with a three.js scene that turns without end, then the plain chat `n2-chat` as the control.
/// `scripts/chart_scroll.sh` runs it and prints the lines; it needs three.js on this Mac (`DOT_THREE_JS`, the script
/// fetches it once), as a test reaches nothing outside this Mac, so it is skipped elsewhere.
final class ChartScrollUITests: XCTestCase {
    func testScrollingPastChartsAndA3DPage() throws {
        guard let path: String = ProcessInfo.processInfo.environment["DOT_THREE_JS"], !path.isEmpty else {
            throw XCTSkip("DOT_THREE_JS names no three.js file: scripts/chart_scroll.sh sets it")
        }
        let three: String = try String(contentsOfFile: path, encoding: .utf8)
        let listener: NWListener = try pageServer(three: three)
        defer { listener.cancel() }
        let port: NWEndpoint.Port = try XCTUnwrap(listener.port)
        scroll(scene: "n2-charts", label: "charts", extra: [])
        scroll(scene: "n2-charts", label: "charts+3d", extra: ["-DotNextPageFixtureHost", "http://127.0.0.1:\(port.rawValue)"])
        scroll(scene: "n2-chat", label: "text", extra: [])
    }

    private func scroll(scene: String, label: String, extra: [String]) {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments =
            [
                "-DotNextScene", scene, "-DotNextScrollMeter", "1", "-DotNextScrollLabel", label, "-toolCallMode", "zen",
                "-AppleLanguages", "(en)", "-AppleLocale", "en_US",
            ] + extra
        app.launch()
        if scene == "n2-charts" {
            XCTAssertTrue(app.otherElements["shownChart"].firstMatch.waitForExistence(timeout: 15), label)
        }
        if !extra.isEmpty {
            let page: XCUIElement = app.buttons["shownPage.open"]
            XCTAssertTrue(page.waitForExistence(timeout: 20), "\(label): the page's card stands")
        }
        usleep(2_000_000)
        for _ in 1...6 {
            app.swipeDown(velocity: .default)
            usleep(1_500_000)
            app.swipeUp(velocity: .default)
            usleep(1_500_000)
        }
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "scroll-\(label)"
        shot.lifetime = .keepAlways
        add(shot)
        app.terminate()
    }

    /// Serves the fixture page with the daemon's own page sandbox; three.js is inlined, as the loopback page has no
    /// library host to load it from.
    private func pageServer(three: String) throws -> NWListener {
        let parameters: NWParameters = .tcp
        parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        let listener: NWListener = try NWListener(using: parameters)
        let ready: XCTestExpectation = expectation(description: "the fixture can serve the page")
        let queue: DispatchQueue = DispatchQueue(label: "dev.dotagent.phone.next.chart-scroll")
        let page: String = """
            <!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
            <style>html, body { margin: 0; background: transparent; color-scheme: light dark } canvas { display: block; width: 100%; height: 300px }</style>
            <canvas id="scene"></canvas>
            <script>\(three)</script>
            <script>
              const canvas = document.getElementById("scene");
              const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
              renderer.setPixelRatio(window.devicePixelRatio);
              const scene = new THREE.Scene();
              const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100);
              camera.position.set(6, 6, 8);
              camera.lookAt(0, 0, 0);
              scene.add(new THREE.AmbientLight(0xffffff, 0.6));
              const sun = new THREE.DirectionalLight(0xffffff, 0.9);
              sun.position.set(5, 10, 7);
              scene.add(sun);
              const floor = new THREE.Group();
              const colors = [0x2a78d6, 0xc4511f, 0x0f8c70, 0xa86f00, 0xc2457a, 0x008300, 0x6250d6, 0xd03b3b];
              for (let i = 0; i < 24; i += 1) {
                const box = new THREE.Mesh(new THREE.BoxGeometry(0.8, 0.4 + (i % 5) * 0.3, 0.8),
                  new THREE.MeshStandardMaterial({ color: colors[i % colors.length] }));
                box.position.set((i % 6) * 1.1 - 2.75, 0, Math.floor(i / 6) * 1.1 - 1.65);
                floor.add(box);
              }
              scene.add(floor);
              function resize() {
                const width = canvas.clientWidth;
                renderer.setSize(width, 300, false);
                camera.aspect = width / 300;
                camera.updateProjectionMatrix();
              }
              resize();
              addEventListener("resize", resize);
              renderer.setAnimationLoop((time) => {
                floor.rotation.y = time / 2000;
                renderer.render(scene, camera);
              });
            </script>
            """
        let response: Data = Data(
            ("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                + "Content-Security-Policy: sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval'; style-src 'unsafe-inline'\r\n"
                + "Content-Length: \(page.utf8.count)\r\nConnection: close\r\n\r\n" + page).utf8)
        listener.stateUpdateHandler = { state in
            if case .ready = state { ready.fulfill() }
        }
        let requestPrefix: String = "GET /pages/page_0123456789ABCDEFGHIJKLMN "
        listener.newConnectionHandler = { connection in
            connection.start(queue: queue)
            connection.receive(minimumIncompleteLength: requestPrefix.utf8.count, maximumLength: 4096) { data, _, _, _ in
                guard let data, String(decoding: data, as: UTF8.self).hasPrefix(requestPrefix) else {
                    connection.cancel()
                    return
                }
                connection.send(
                    content: response, contentContext: .finalMessage, isComplete: true,
                    completion: .contentProcessed { _ in connection.cancel() })
            }
        }
        listener.start(queue: queue)
        wait(for: [ready], timeout: 5)
        return listener
    }
}
