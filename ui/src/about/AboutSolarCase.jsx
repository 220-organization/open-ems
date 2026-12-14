import { CASE_ROWS } from "./aboutData";

export default function AboutSolarCase({ t }) {
  return (
    <section id="about-case" className="about-section about-section--black about-section--tight-top">
      <div className="about-wrap">
        <h2 className="about-h2 about-h2--on-dark">{t("aboutCaseTitle")}</h2>
        <p className="about-lead about-lead--on-dark">
          <a
            className="about-case-lead-link"
            href="https://220-km.com/startMany?ports=634,635"
            target="_blank"
            rel="noopener noreferrer"
          >
            {t("aboutCaseLead")}
          </a>
        </p>

        <div className="about-case-heroes">
          <article>
            <b>{t("aboutCasePriceValue")}</b>
            <span className="about-case-heroes__unit">{t("aboutCasePriceUnit")}</span>
            <span>{t("aboutCasePriceLabel")}</span>
          </article>
          <article>
            <b>{t("aboutCaseVolumeValue")}</b>
            <span>{t("aboutCaseVolumeLabel")}</span>
          </article>
        </div>

        <div className="about-case-split">
          <article className="about-card about-card--on-dark">
            <h3>{t("aboutCaseWasTitle")}</h3>
            <p>{t("aboutCaseWasText")}</p>
          </article>
          <article className="about-card about-card--on-dark">
            <h3>{t("aboutCaseBetterTitle")}</h3>
            <p>{t("aboutCaseBetterText")}</p>
          </article>
        </div>

        <h3 className="about-h3 about-h3--on-dark">{t("aboutCaseTableTitle")}</h3>
        <div className="about-table-wrap">
          <table className="about-table">
            <thead>
              <tr>
                <th>{t("aboutCaseColMonth")}</th>
                <th>{t("aboutCaseColKwh")}</th>
                <th>{t("aboutCaseColPaid")}</th>
              </tr>
            </thead>
            <tbody>
              {CASE_ROWS.map((row) => (
                <tr key={row.monthKey}>
                  <td>{t(row.monthKey)}</td>
                  <td>{row.kwh}</td>
                  <td>{row.paid}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="about-note about-note--on-dark">{t("aboutCaseExtra")}</p>
      </div>
    </section>
  );
}
