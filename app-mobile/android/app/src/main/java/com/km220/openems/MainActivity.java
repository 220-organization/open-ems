package com.km220.openems;

import android.net.Uri;
import android.os.Bundle;
import android.webkit.WebView;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    private final Runnable scrollPolicyTick = new Runnable() {
        @Override
        public void run() {
            WebView webView = getBridge() != null ? getBridge().getWebView() : null;
            if (webView == null) {
                return;
            }
            applyDriverScrollPolicy(webView);
            webView.postDelayed(this, 400);
        }
    };

    @Override
    public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        WebView webView = getBridge() != null ? getBridge().getWebView() : null;
        if (webView != null) {
            webView.post(scrollPolicyTick);
        }
    }

    @Override
    public void onDestroy() {
        WebView webView = getBridge() != null ? getBridge().getWebView() : null;
        if (webView != null) {
            webView.removeCallbacks(scrollPolicyTick);
        }
        super.onDestroy();
    }

    /** 220-km.com scrolls an inner container; keep the WebView from panning with it. */
    private void applyDriverScrollPolicy(WebView webView) {
        boolean driverSite = isDriverSite(webView.getUrl());
        webView.setHorizontalScrollBarEnabled(!driverSite);
        webView.setOverScrollMode(driverSite ? WebView.OVER_SCROLL_NEVER : WebView.OVER_SCROLL_IF_CONTENT_SCROLLS);
        if (driverSite && (webView.getScrollX() != 0 || webView.getScrollY() != 0)) {
            webView.scrollTo(0, 0);
        }
    }

    static boolean isDriverSite(String rawUrl) {
        if (rawUrl == null || rawUrl.isEmpty()) {
            return false;
        }
        Uri uri = Uri.parse(rawUrl);
        String host = uri.getHost();
        if (host == null) {
            return false;
        }
        host = host.toLowerCase();
        int port = uri.getPort();
        if ("localhost".equals(host) || "127.0.0.1".equals(host)) {
            return port == 3000;
        }
        boolean driverHost = "220-km.com".equals(host)
            || "www.220-km.com".equals(host)
            || "220-km-preprod.com".equals(host)
            || "www.220-km-preprod.com".equals(host);
        if (!driverHost) {
            return false;
        }
        return port == -1 || port == 443;
    }
}
