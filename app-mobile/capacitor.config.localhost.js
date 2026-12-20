/** @type {import('@capacitor/cli').CapacitorConfig} */
const config = {
  appId: 'com.km220.openems.localhost',
  appName: '220 EMS (localhost)',
  webDir: 'www',
  server: {
    url: 'http://localhost:9220',
    androidScheme: 'http',
    cleartext: true,
    allowNavigation: ['localhost', '127.0.0.1'],
  },
  ios: {
    // EMS pages scroll the document. DriverSiteScrollPolicy turns the WKWebView
    // scroller off while localhost:3000 is open, matching the 220-km iOS app.
    contentInset: 'automatic',
    allowsLinkPreview: false,
    scrollEnabled: true,
  },
};

module.exports = config;
