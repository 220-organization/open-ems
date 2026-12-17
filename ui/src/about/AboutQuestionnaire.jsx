import { useState } from "react";
import { QUESTIONNAIRE_SECTIONS } from "./aboutQuestionnaireFields";

function apiUrl(path) {
  const base = (process.env.REACT_APP_API_BASE_URL || "").replace(/\/$/, "");
  return `${base}${path}`;
}

function emptyAnswers() {
  const out = {};
  for (const section of QUESTIONNAIRE_SECTIONS) {
    for (const field of section.fields) {
      out[field.id] = field.type === "checkbox" ? [] : "";
    }
  }
  return out;
}

function optionLabel(t, options, value) {
  const hit = (options || []).find((o) => o.value === value);
  return hit ? t(hit.labelKey) : value;
}

function buildAnswersPayload(answers, t) {
  const labeled = {};
  for (const section of QUESTIONNAIRE_SECTIONS) {
    for (const field of section.fields) {
      const raw = answers[field.id];
      if (field.type === "checkbox") {
        const values = Array.isArray(raw) ? raw : [];
        if (!values.length) continue;
        labeled[field.id] = {
          label: t(field.labelKey),
          value: values.map((v) => optionLabel(t, field.options, v)),
        };
        continue;
      }
      const text = String(raw ?? "").trim();
      if (!text) continue;
      let display = text;
      if (field.type === "select" || field.type === "radio") {
        display = optionLabel(t, field.options, text);
      }
      labeled[field.id] = { label: t(field.labelKey), value: display };
    }
  }
  return labeled;
}

function isFieldFilled(field, answers) {
  const raw = answers[field.id];
  if (field.type === "checkbox") {
    return Array.isArray(raw) && raw.length > 0;
  }
  const text = String(raw ?? "").trim();
  if (!text) return false;
  if (field.id === "email") return text.includes("@");
  if (field.id === "phone") return text.length >= 5;
  return true;
}

function firstMissingRequiredField(answers) {
  for (const section of QUESTIONNAIRE_SECTIONS) {
    for (const field of section.fields) {
      if (!field.required) continue;
      if (!isFieldFilled(field, answers)) return field;
    }
  }
  return null;
}

function focusQuestionnaireField(fieldId) {
  if (typeof document === "undefined" || !fieldId) return;
  const root =
    document.querySelector(`[data-q-field="${fieldId}"]`) ||
    document.querySelector(`[name="${fieldId}"]`);
  if (!root) return;
  root.scrollIntoView({ behavior: "smooth", block: "center" });
  const focusable = root.matches("input, select, textarea, button")
    ? root
    : root.querySelector("input, select, textarea, button");
  if (focusable && typeof focusable.focus === "function") {
    try {
      focusable.focus({ preventScroll: true });
    } catch {
      focusable.focus();
    }
  }
}

export default function AboutQuestionnaire({ t }) {
  const [answers, setAnswers] = useState(emptyAnswers);
  const [website, setWebsite] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const [invalidFieldId, setInvalidFieldId] = useState("");

  function setField(id, value) {
    setAnswers((prev) => ({ ...prev, [id]: value }));
    if (invalidFieldId === id) setInvalidFieldId("");
  }

  function toggleCheckbox(id, value) {
    setAnswers((prev) => {
      const cur = Array.isArray(prev[id]) ? prev[id] : [];
      const next = cur.includes(value)
        ? cur.filter((v) => v !== value)
        : [...cur, value];
      return { ...prev, [id]: next };
    });
    if (invalidFieldId === id) setInvalidFieldId("");
  }

  async function onSubmit(e) {
    e.preventDefault();
    if (busy) return;
    const missing = firstMissingRequiredField(answers);
    if (missing) {
      setError(t("aboutQFillRequired"));
      setInvalidFieldId(missing.id);
      focusQuestionnaireField(missing.id);
      return;
    }
    setBusy(true);
    setError("");
    setInvalidFieldId("");
    try {
      const labeled = buildAnswersPayload(answers, t);
      const commentLines = Object.values(labeled).map(
        (row) =>
          `${row.label}: ${Array.isArray(row.value) ? row.value.join(", ") : row.value}`,
      );
      const res = await fetch(apiUrl("/api/sales-buy-request"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: String(answers.contactName || "").trim(),
          phone: String(answers.phone || "").trim(),
          company: String(answers.company || "").trim() || undefined,
          comment: commentLines.join("\n").slice(0, 8000) || undefined,
          page_url:
            typeof window !== "undefined" ? window.location.href : undefined,
          website: website.trim() || "",
          source: "about_questionnaire",
          questionnaire: labeled,
        }),
      });
      if (!res.ok) throw new Error("bad status");
      const json = await res.json();
      if (!json?.ok) throw new Error("not ok");
      setDone(true);
    } catch {
      setError(t("aboutQError"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="about-section about-section--white about-section--q-page">
      <div className="about-wrap">
        <header className="about-q-page-head">
          <p className="about-q-eyebrow">{t("aboutQEyebrow")}</p>
          <h1 className="about-q-page-title">{t("aboutQTitle")}</h1>
          <p className="about-q-page-lead">{t("aboutQLead")}</p>
        </header>

        {done ? (
          <div className="about-form-card about-q-success-card" role="status">
            <p className="about-form-success">{t("aboutQSuccess")}</p>
          </div>
        ) : (
          <form className="about-q-form" onSubmit={onSubmit} noValidate>
            {QUESTIONNAIRE_SECTIONS.map((section, sectionIndex) => (
              <article key={section.id} className="about-q-card">
                <header className="about-q-card__head">
                  <span className="about-q-card__num" aria-hidden="true">
                    {sectionIndex + 1}
                  </span>
                  <div>
                    <h2 className="about-q-card__title">
                      {t(section.titleKey)}
                    </h2>
                    <p className="about-q-card__lead">{t(section.leadKey)}</p>
                  </div>
                </header>
                <div className="about-q-card__fields">
                  {section.fields.map((field) => {
                    const invalid = invalidFieldId === field.id;
                    const fieldClass =
                      "about-form__field" +
                      (invalid ? " about-form__field--invalid" : "");
                    const fieldsetClass =
                      "about-q-fieldset" +
                      (invalid ? " about-q-fieldset--invalid" : "");
                    const label = (
                      <span>
                        {t(field.labelKey)}
                        {field.required ? (
                          <span className="about-q-req" aria-hidden="true">
                            {" "}
                            *
                          </span>
                        ) : null}
                      </span>
                    );
                    if (field.type === "radio") {
                      return (
                        <fieldset
                          key={field.id}
                          className={fieldsetClass}
                          data-q-field={field.id}
                        >
                          <legend>{label}</legend>
                          <div className="about-q-options">
                            {(field.options || []).map((opt) => (
                              <label key={opt.value} className="about-q-option">
                                <input
                                  type="radio"
                                  name={field.id}
                                  value={opt.value}
                                  checked={answers[field.id] === opt.value}
                                  onChange={() => setField(field.id, opt.value)}
                                />
                                <span>{t(opt.labelKey)}</span>
                              </label>
                            ))}
                          </div>
                        </fieldset>
                      );
                    }
                    if (field.type === "checkbox") {
                      const selected = Array.isArray(answers[field.id])
                        ? answers[field.id]
                        : [];
                      return (
                        <fieldset
                          key={field.id}
                          className={fieldsetClass}
                          data-q-field={field.id}
                        >
                          <legend>{label}</legend>
                          <div className="about-q-options about-q-options--wrap">
                            {(field.options || []).map((opt) => (
                              <label key={opt.value} className="about-q-option">
                                <input
                                  type="checkbox"
                                  name={`${field.id}[]`}
                                  value={opt.value}
                                  checked={selected.includes(opt.value)}
                                  onChange={() =>
                                    toggleCheckbox(field.id, opt.value)
                                  }
                                />
                                <span>{t(opt.labelKey)}</span>
                              </label>
                            ))}
                          </div>
                        </fieldset>
                      );
                    }
                    if (field.type === "select") {
                      return (
                        <label
                          key={field.id}
                          className={fieldClass}
                          data-q-field={field.id}
                        >
                          {label}
                          <select
                            name={field.id}
                            value={answers[field.id] || ""}
                            onChange={(e) => setField(field.id, e.target.value)}
                            aria-invalid={invalid || undefined}
                          >
                            <option value="">
                              {t("aboutQSelectPlaceholder")}
                            </option>
                            {(field.options || []).map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {t(opt.labelKey)}
                              </option>
                            ))}
                          </select>
                        </label>
                      );
                    }
                    if (field.type === "textarea") {
                      return (
                        <label
                          key={field.id}
                          className={fieldClass}
                          data-q-field={field.id}
                        >
                          {label}
                          {field.hintKey ? (
                            <span className="about-q-hint">
                              {t(field.hintKey)}
                            </span>
                          ) : null}
                          <textarea
                            name={field.id}
                            rows={4}
                            value={answers[field.id] || ""}
                            onChange={(e) => setField(field.id, e.target.value)}
                            placeholder={
                              field.placeholderKey
                                ? t(field.placeholderKey)
                                : undefined
                            }
                            maxLength={4000}
                            aria-invalid={invalid || undefined}
                          />
                        </label>
                      );
                    }
                    return (
                      <label
                        key={field.id}
                        className={fieldClass}
                        data-q-field={field.id}
                      >
                        {label}
                        <span
                          className={
                            field.unitKey
                              ? "about-q-input-wrap about-q-input-wrap--unit"
                              : undefined
                          }
                        >
                          <input
                            type={field.type}
                            name={field.id}
                            value={answers[field.id] || ""}
                            onChange={(e) => setField(field.id, e.target.value)}
                            placeholder={
                              field.placeholderKey
                                ? t(field.placeholderKey)
                                : undefined
                            }
                            maxLength={field.type === "email" ? 200 : 500}
                            inputMode={
                              field.type === "number" ? "decimal" : undefined
                            }
                            aria-invalid={invalid || undefined}
                            autoComplete={
                              field.id === "email"
                                ? "email"
                                : field.id === "phone"
                                  ? "tel"
                                  : field.id === "company"
                                    ? "organization"
                                    : field.id === "contactName"
                                      ? "name"
                                      : "off"
                            }
                          />
                          {field.unitKey ? (
                            <span className="about-q-unit" aria-hidden="true">
                              {t(field.unitKey)}
                            </span>
                          ) : null}
                        </span>
                      </label>
                    );
                  })}
                </div>
              </article>
            ))}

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

            <div className="about-q-submit">
              <button
                className="about-btn about-btn--pill about-btn--block"
                type="submit"
                disabled={busy}
              >
                {busy ? t("aboutQBusy") : t("aboutQSubmit")}
              </button>
              <p className="about-q-submit-note">{t("aboutQSubmitNote")}</p>
            </div>
          </form>
        )}
      </div>
    </section>
  );
}
