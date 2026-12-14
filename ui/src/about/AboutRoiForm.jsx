import { useState } from "react";

function apiUrl(path) {
  const base = (process.env.REACT_APP_API_BASE_URL || "").replace(/\/$/, "");
  return `${base}${path}`;
}

export default function AboutRoiForm({ t }) {
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [company, setCompany] = useState("");
  const [comment, setComment] = useState("");
  const [website, setWebsite] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);

  const canSubmit = name.trim().length >= 1 && phone.trim().length >= 5 && !busy;

  async function onSubmit(e) {
    e.preventDefault();
    if (!canSubmit) return;
    setBusy(true);
    setError("");
    try {
      const res = await fetch(apiUrl("/api/sales-buy-request"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name.trim(),
          phone: phone.trim(),
          company: company.trim() || undefined,
          comment: comment.trim() || undefined,
          page_url: typeof window !== "undefined" ? window.location.href : undefined,
          website: website.trim() || "",
        }),
      });
      if (!res.ok) throw new Error("bad status");
      const json = await res.json();
      if (!json?.ok) throw new Error("not ok");
      setDone(true);
    } catch {
      setError(t("aboutFormError"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section id="about-form" className="about-section about-section--light">
      <div className="about-wrap about-wrap--narrow">
        <h2 className="about-h2">{t("aboutFormTitle")}</h2>
        <div className="about-form-card">
          {done ? (
            <p className="about-form-success" role="status">
              {t("aboutFormSuccess")}
            </p>
          ) : (
            <form className="about-form" onSubmit={onSubmit} noValidate>
              <label className="about-form__field">
                <span>{t("aboutFormName")}</span>
                <input
                  type="text"
                  name="name"
                  autoComplete="name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  required
                  maxLength={200}
                />
              </label>
              <label className="about-form__field">
                <span>{t("aboutFormPhone")}</span>
                <input
                  type="tel"
                  name="phone"
                  autoComplete="tel"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  required
                  maxLength={40}
                />
              </label>
              <label className="about-form__field">
                <span>{t("aboutFormCompany")}</span>
                <input
                  type="text"
                  name="company"
                  autoComplete="organization"
                  value={company}
                  onChange={(e) => setCompany(e.target.value)}
                  maxLength={200}
                />
              </label>
              <label className="about-form__field">
                <span>{t("aboutFormComment")}</span>
                <textarea
                  name="comment"
                  rows={4}
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  maxLength={2000}
                />
              </label>
              <label className="about-form__hp" aria-hidden="true">
                <span>Website</span>
                <input
                  type="text"
                  name="website"
                  tabIndex={-1}
                  autoComplete="off"
                  value={website}
                  onChange={(e) => setWebsite(e.target.value)}
                />
              </label>
              {error ? (
                <p className="about-form-error" role="alert">
                  {error}
                </p>
              ) : null}
              <button className="about-btn about-btn--pill about-btn--block" type="submit" disabled={!canSubmit}>
                {busy ? t("aboutFormBusy") : t("aboutFormSubmit")}
              </button>
            </form>
          )}
        </div>
      </div>
    </section>
  );
}
