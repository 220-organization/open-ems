import { ROI_STEPS } from "./aboutData";

export default function AboutRoiSteps({ t }) {
  return (
    <section id="about-roi" className="about-section about-section--white">
      <div className="about-wrap about-wrap--narrow">
        <h2 className="about-h2">{t("aboutRoiTitle")}</h2>
        <p className="about-callout">{t("aboutRoiCallout")}</p>
        <ol className="about-steps">
          {ROI_STEPS.map((step) => (
            <li key={step.n} className="about-steps__item">
              <span className="about-steps__n" aria-hidden="true">
                {step.n}
              </span>
              <div>
                <h3>{t(step.titleKey)}</h3>
                <p>{t(step.textKey)}</p>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
