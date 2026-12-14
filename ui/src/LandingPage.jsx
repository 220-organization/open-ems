import "./about/about.css";
import { useOpenEmsSeo } from "./useOpenEmsSeo";
import AboutLocalNav from "./about/AboutLocalNav";
import AboutHero from "./about/AboutHero";
import AboutHowGallery from "./about/AboutHowGallery";
import AboutRoiSteps from "./about/AboutRoiSteps";
import AboutOfferExample from "./about/AboutOfferExample";
import AboutEvBento from "./about/AboutEvBento";
import AboutSolarCase from "./about/AboutSolarCase";
import AboutModules from "./about/AboutModules";
import AboutFaq from "./about/AboutFaq";
import AboutRoiForm from "./about/AboutRoiForm";

const SITE_220KM = "https://220-km.com";

export default function LandingPage({ t, locale }) {
  useOpenEmsSeo(t("landingPageTitle"), locale, t, {
    variant: "landing",
    canonicalPath: "/about",
  });

  return (
    <div className="about-page">
      <AboutLocalNav t={t} />
      <main>
        <AboutHero t={t} locale={locale} />
        <AboutHowGallery t={t} />
        <AboutRoiSteps t={t} />
        <AboutOfferExample t={t} locale={locale} />
        <AboutEvBento t={t} />
        <AboutSolarCase t={t} />
        <AboutModules t={t} />
        <AboutFaq t={t} />
        <AboutRoiForm t={t} />
      </main>
      <footer className="about-footer">
        <div className="about-footer__links">
          <a href="#about-how">{t("aboutFooterHow")}</a>
          <a href={`mailto:${t("aboutFooterSales")}`}>{t("aboutFooterSales")}</a>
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
