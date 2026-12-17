import { useEffect, useState } from "react";
import { trackPageView } from "./analytics";
import LandingPage from "./LandingPage";
import QuestionnairePage from "./QuestionnairePage";
import EvTvPage from "./EvTvPage";
import EvSoundPage from "./EvSoundPage";
import LocationMarketplacePage from "./LocationMarketplacePage";
import AdminPage from "./AdminPage";
import OrderBessPage from "./OrderBessPage";
import BuyHomeChargerPage from "./BuyHomeChargerPage";
import BuyCommercialChargerPage from "./BuyCommercialChargerPage";
import RdnConsultationPage from "./RdnConsultationPage";
import OpenEmsHeader from "./OpenEmsHeader";
import PowerFlowPage from "./PowerFlowPage";
import ServerMetricsBar from "./ServerMetricsBar";
import AndroidInstallBanner from "./AndroidInstallBanner";
import DeployMaintenanceOverlay from "./DeployMaintenanceOverlay";
import SlowInternetNotice from "./SlowInternetNotice";
import { isOpenEmsKioskUrl } from "./openEmsKiosk";
import {
  redirectLegacyDamChartPath,
  resolveOpenEmsPage,
} from "./openEmsRoutes";
import { useAutoHideChrome } from "./useAutoHideChrome";
import { useI18n } from "./useI18n";
import { useTheme } from "./useTheme";
import { publishEmsModuleRev } from "./emsModuleRev";

function readCurrentPage() {
  redirectLegacyDamChartPath();
  return resolveOpenEmsPage(window.location.pathname);
}

function readKioskMode() {
  try {
    return isOpenEmsKioskUrl(window.location.href);
  } catch {
    return false;
  }
}

export default function App() {
  const i18n = useI18n();
  const { theme, isDark, cycleTheme } = useTheme();
  const [page, setPage] = useState(readCurrentPage);
  const [kioskMode, setKioskMode] = useState(readKioskMode);
  const chromeHidden = useAutoHideChrome();

  useEffect(() => {
    window.__OPEN_EMS_APP_MOUNTED = true;
    publishEmsModuleRev(window);
    document.getElementById("slow-net-notice")?.remove();
    document.documentElement.classList.remove("slow-net-light");
  }, []);

  useEffect(() => {
    document.documentElement.classList.toggle(
      "open-ems-chrome-hidden",
      chromeHidden,
    );
    return () =>
      document.documentElement.classList.remove("open-ems-chrome-hidden");
  }, [chromeHidden]);

  useEffect(() => {
    const syncPage = () => {
      redirectLegacyDamChartPath();
      setPage(readCurrentPage());
      setKioskMode(readKioskMode());
    };
    window.addEventListener("popstate", syncPage);
    return () => window.removeEventListener("popstate", syncPage);
  }, []);

  useEffect(() => {
    trackPageView(page, window.location.pathname);
  }, [page]);

  const showKiosk = kioskMode && page === "power";
  const hideChromeFooter =
    showKiosk ||
    page === "marketplace" ||
    page === "admin" ||
    page === "evSound";

  return (
    <div className="app-root-layout">
      <DeployMaintenanceOverlay t={i18n.t} />
      <SlowInternetNotice t={i18n.t} />
      {showKiosk ? null : <AndroidInstallBanner t={i18n.t} />}
      {showKiosk ? null : (
        <OpenEmsHeader
          {...i18n}
          activePage={page}
          theme={theme}
          cycleTheme={cycleTheme}
          chromeHidden={chromeHidden}
        />
      )}
      <div className="app-root-layout__main">
        {page === "landing" ? (
          <LandingPage {...i18n} />
        ) : page === "questionnaire" ? (
          <QuestionnairePage {...i18n} />
        ) : page === "evTv" ? (
          <EvTvPage {...i18n} />
        ) : page === "evSound" ? (
          <EvSoundPage {...i18n} />
        ) : page === "marketplace" ? (
          <LocationMarketplacePage {...i18n} />
        ) : page === "admin" ? (
          <AdminPage {...i18n} />
        ) : page === "orderBess" ? (
          <OrderBessPage {...i18n} />
        ) : page === "buyHomeCharger" ? (
          <BuyHomeChargerPage {...i18n} />
        ) : page === "buyCommercialCharger" ? (
          <BuyCommercialChargerPage {...i18n} />
        ) : page === "rdnConsultation" ? (
          <RdnConsultationPage {...i18n} />
        ) : (
          <PowerFlowPage {...i18n} isDark={isDark} kioskMode={showKiosk} />
        )}
      </div>
      {hideChromeFooter ? null : (
        <footer className="app-shell-footer">
          <ServerMetricsBar />
        </footer>
      )}
    </div>
  );
}
