import UIKit
import WebKit
import Capacitor

/// 220-km.com locks the document and scrolls `#layoutMainScroll`.
/// The EMS WKWebView keeps its own scroller enabled so EMS pages can move.
/// While the driver site is open, that extra scroller pans and shifts the page.
final class DriverSiteScrollPolicy: NSObject {
    static let shared = DriverSiteScrollPolicy()

    private weak var window: UIWindow?
    private weak var webView: WKWebView?
    private var urlObservation: NSKeyValueObservation?
    private var attachAttempts = 0

    func start(in window: UIWindow?) {
        self.window = window
        attachAttempts = 0
        attachIfNeeded()
    }

    private func attachIfNeeded() {
        guard let webView = Self.findWebView(in: window?.rootViewController) else {
            attachAttempts += 1
            guard attachAttempts <= 25 else { return }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { [weak self] in
                self?.attachIfNeeded()
            }
            return
        }

        if self.webView !== webView {
            self.webView = webView
            urlObservation = webView.observe(\.url, options: [.initial, .new]) { [weak self] view, _ in
                self?.apply(to: view)
            }
        } else {
            apply(to: webView)
        }
    }

    private func apply(to webView: WKWebView) {
        let driverSite = Self.isDriverSite(webView.url)
        let scrollView = webView.scrollView
        scrollView.isScrollEnabled = !driverSite
        scrollView.bounces = !driverSite
        scrollView.alwaysBounceHorizontal = false
        scrollView.alwaysBounceVertical = !driverSite
        scrollView.contentInsetAdjustmentBehavior = driverSite ? .never : .automatic
        if driverSite {
            scrollView.setZoomScale(1, animated: false)
            scrollView.contentOffset = .zero
            scrollView.contentInset = .zero
        }
    }

    /// Driver UI is 220-km.com / preprod on 443, or localhost:3000.
    /// EMS stays on port 9220, including localhost:9220.
    static func isDriverSite(_ url: URL?) -> Bool {
        guard let url, let host = url.host?.lowercased() else { return false }
        let port = url.port
        if host == "localhost" || host == "127.0.0.1" {
            return port == 3000
        }
        let driverHosts: Set<String> = [
            "220-km.com",
            "www.220-km.com",
            "220-km-preprod.com",
            "www.220-km-preprod.com",
        ]
        guard driverHosts.contains(host) else { return false }
        return port == nil || port == 443
    }

    private static func findWebView(in viewController: UIViewController?) -> WKWebView? {
        if let bridge = viewController as? CAPBridgeViewController {
            return bridge.webView
        }
        for child in viewController?.children ?? [] {
            if let found = findWebView(in: child) {
                return found
            }
        }
        if let presented = viewController?.presentedViewController {
            return findWebView(in: presented)
        }
        return nil
    }
}
