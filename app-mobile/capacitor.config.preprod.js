/** @type {import('@capacitor/cli').CapacitorConfig} */
const config = {
  appId: 'com.km220.openems.preprod',
  appName: '220 EMS (preprod)',
  webDir: 'www',
  server: {
    url: 'https://220-km-preprod.com:9220',
    androidScheme: 'https',
    cleartext: false,
    allowNavigation: ['220-km.com', '220-km-preprod.com'],
  },
  ios: {
    // EMS pages scroll the document. DriverSiteScrollPolicy turns the WKWebView
    // scroller off while 220-km-preprod.com is open, matching the 220-km iOS app.
    contentInset: 'automatic',
    allowsLinkPreview: false,
    scrollEnabled: true,
  },
};

module.exports = config;
