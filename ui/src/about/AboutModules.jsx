import { MODULES } from "./aboutData";
import { IconChevron } from "./AboutIcons";

export default function AboutModules({ t }) {
  return (
    <section id="about-modules" className="about-section about-section--light">
      <div className="about-wrap">
        <h2 className="about-h2">{t("aboutModulesTitle")}</h2>
        <p className="about-lead">{t("aboutModulesLead")}</p>
        <div className="about-modules">
          {MODULES.map((mod) => (
            <article key={mod.id} className="about-module">
              <h3>{t(mod.titleKey)}</h3>
              <p>{t(mod.textKey)}</p>
              <a className="about-btn about-btn--link" href="#about-form">
                {t("aboutModuleMore")}
                <IconChevron className="about-btn__chevron" />
              </a>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
