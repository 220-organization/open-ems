import { OPEN_EMS_ROUTES } from "../openEmsRoutes";

/** Teaser card on /about that opens the dedicated questionnaire page. */
export default function AboutQuestionnaireLink({ t }) {
  return (
    <section
      id="about-questionnaire"
      className="about-section about-section--white about-section--q-collapse"
    >
      <div className="about-wrap">
        <a
          className="about-q-toggle about-q-link"
          href={OPEN_EMS_ROUTES.questionnaire}
        >
          <span className="about-q-toggle__text">
            <span className="about-q-eyebrow about-q-eyebrow--inline">
              {t("aboutQEyebrow")}
            </span>
            <span className="about-q-toggle__title">{t("aboutQTitle")}</span>
            <span className="about-q-toggle__lead">{t("aboutQLead")}</span>
          </span>
          <span
            className="about-q-toggle__chevron about-q-toggle__chevron--link"
            aria-hidden="true"
          />
        </a>
      </div>
    </section>
  );
}
