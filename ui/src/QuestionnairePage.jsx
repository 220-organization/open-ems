import "./about/about.css";
import { useOpenEmsSeo } from "./useOpenEmsSeo";
import AboutQuestionnaire from "./about/AboutQuestionnaire";
import { OPEN_EMS_ROUTES } from "./openEmsRoutes";

const SITE_220KM = "https://220-km.com";

export default function QuestionnairePage({ t, locale }) {
  useOpenEmsSeo(t("aboutQPageTitle"), locale, t, {
    variant: "landing",
    canonicalPath: OPEN_EMS_ROUTES.questionnaire,
  });

  return (
    <div className="about-page">
      <main>
        <AboutQuestionnaire t={t} />
      </main>
      <footer className="about-footer">
        <div className="about-footer__links">
          <a href={OPEN_EMS_ROUTES.landing}>{t("landingNavHome")}</a>
          <a href={`mailto:${t("aboutFooterSales")}`}>
            {t("aboutFooterSales")}
          </a>
          <a href={SITE_220KM} target="_blank" rel="noopener noreferrer">
            {t("aboutFooterSite")}
          </a>
          <a href="/">{t("landingNavDemo")}</a>
        </div>
        <p>© {t("aboutFooterSite")}</p>
      </footer>
    </div>
  );
}
