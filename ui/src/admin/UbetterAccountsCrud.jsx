import { useCallback, useEffect, useState } from "react";
import styles from "../AdminPage.module.css";

function apiBase() {
  return (process.env.REACT_APP_API_BASE_URL || "").replace(/\/$/, "");
}

function emptyDraft() {
  return {
    id: null,
    key: "",
    username: "",
    tenantUsername: "",
    password: "",
    baseUrl: "",
    enabled: true,
    hasPassword: false,
  };
}

function draftFromRow(row) {
  return {
    id: row.id,
    key: row.key || "",
    username: row.username || "",
    tenantUsername: row.tenantUsername || "",
    password: "",
    baseUrl: row.baseUrl || "",
    enabled: row.enabled !== false,
    hasPassword: !!row.hasPassword,
  };
}

export default function UbetterAccountsCrud({ t, token, onLogout }) {
  const [items, setItems] = useState([]);
  const [draft, setDraft] = useState(null);
  const [error, setError] = useState("");
  const [testResult, setTestResult] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [showPassword, setShowPassword] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const response = await fetch(`${apiBase()}/api/admin/ubetter-accounts`, {
        headers: { token },
        cache: "no-store",
      });
      if (response.status === 401) {
        onLogout?.();
        return;
      }
      if (!response.ok) throw new Error("load");
      const data = await response.json();
      setItems(Array.isArray(data.items) ? data.items : []);
    } catch {
      setError(t("adminLoadFailed"));
    } finally {
      setLoading(false);
    }
  }, [t, token, onLogout]);

  useEffect(() => {
    load();
  }, [load]);

  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    setTestResult("");
    const body = {
      key: draft.key.trim(),
      username: draft.username.trim(),
      tenantUsername: draft.tenantUsername.trim(),
      enabled: !!draft.enabled,
      baseUrl: draft.baseUrl.trim() || null,
    };
    if (!draft.id) {
      body.password = draft.password;
    } else if (String(draft.password || "").trim()) {
      body.password = draft.password.trim();
    }
    try {
      const url = draft.id
        ? `${apiBase()}/api/admin/ubetter-accounts/${draft.id}`
        : `${apiBase()}/api/admin/ubetter-accounts`;
      const response = await fetch(url, {
        method: draft.id ? "PUT" : "POST",
        headers: { "Content-Type": "application/json", token },
        body: JSON.stringify(body),
      });
      if (response.status === 401) {
        onLogout?.();
        return;
      }
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || t("adminSaveFailed"));
      }
      setDraft(null);
      await load();
    } catch (err) {
      setError(err.message || t("adminSaveFailed"));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (row) => {
    if (!window.confirm(t("adminUbetterDeleteConfirm", { key: row.key })))
      return;
    setBusy(true);
    setError("");
    try {
      const response = await fetch(
        `${apiBase()}/api/admin/ubetter-accounts/${row.id}`,
        { method: "DELETE", headers: { token } },
      );
      if (response.status === 401) {
        onLogout?.();
        return;
      }
      if (!response.ok) throw new Error(t("adminSaveFailed"));
      await load();
    } catch (err) {
      setError(err.message || t("adminSaveFailed"));
    } finally {
      setBusy(false);
    }
  };

  const testLogin = async (row) => {
    setBusy(true);
    setError("");
    setTestResult("");
    try {
      const response = await fetch(
        `${apiBase()}/api/admin/ubetter-accounts/${row.id}/test`,
        { method: "POST", headers: { token } },
      );
      if (response.status === 401) {
        onLogout?.();
        return;
      }
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok) {
        setTestResult(
          t("adminUbetterTestFailed", {
            detail: data.detail || data.reason || "error",
          }),
        );
        return;
      }
      const sns = (data.devices || [])
        .map((d) => d.sn)
        .filter(Boolean)
        .slice(0, 5)
        .join(", ");
      setTestResult(
        t("adminUbetterTestOk", {
          tenantId: data.tenantId || "—",
          count: data.deviceCount ?? 0,
          sns: sns || "—",
        }),
      );
    } catch (err) {
      setTestResult(err.message || t("adminSaveFailed"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section
      className={styles.panel}
      aria-label={t("adminSectionIntegrations")}
    >
      <div className={styles.panelHeader}>
        <h2 className={styles.panelTitle}>{t("adminUbetterTitle")}</h2>
        <button
          type="button"
          className={styles.submit}
          disabled={busy}
          onClick={() => {
            setDraft(emptyDraft());
            setShowPassword(false);
            setTestResult("");
          }}
        >
          {t("adminUbetterAdd")}
        </button>
      </div>
      <p className={styles.lead}>{t("adminUbetterLead")}</p>
      {error ? <p className={styles.error}>{error}</p> : null}
      {testResult ? <p className={styles.lead}>{testResult}</p> : null}
      {loading ? <p className={styles.lead}>{t("adminLoading")}</p> : null}
      {!loading && items.length === 0 && !draft ? (
        <p className={styles.lead}>{t("adminUbetterEmpty")}</p>
      ) : null}
      {items.length > 0 ? (
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>{t("adminUbetterKey")}</th>
                <th>{t("adminUbetterUsername")}</th>
                <th>{t("adminUbetterTenant")}</th>
                <th>{t("adminUbetterEnabled")}</th>
                <th>{t("adminActions")}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((row) => (
                <tr key={row.id}>
                  <td>{row.key}</td>
                  <td>{row.username}</td>
                  <td>{row.tenantUsername}</td>
                  <td>{row.enabled ? t("adminYes") : t("adminNo")}</td>
                  <td className={styles.rowActions}>
                    <button
                      type="button"
                      className={styles.linkBtn}
                      disabled={busy}
                      onClick={() => {
                        setDraft(draftFromRow(row));
                        setShowPassword(false);
                        setTestResult("");
                      }}
                    >
                      {t("adminEdit")}
                    </button>
                    <button
                      type="button"
                      className={styles.linkBtn}
                      disabled={busy}
                      onClick={() => testLogin(row)}
                    >
                      {t("adminUbetterTest")}
                    </button>
                    <button
                      type="button"
                      className={styles.linkBtn}
                      disabled={busy}
                      onClick={() => remove(row)}
                    >
                      {t("adminDelete")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {draft ? (
        <form className={styles.form} onSubmit={save}>
          <label className={styles.field}>
            <span>{t("adminUbetterKey")}</span>
            <input
              value={draft.key}
              onChange={(e) => setDraft({ ...draft, key: e.target.value })}
              required
              maxLength={64}
            />
          </label>
          <label className={styles.field}>
            <span>{t("adminUbetterUsername")}</span>
            <input
              value={draft.username}
              onChange={(e) => setDraft({ ...draft, username: e.target.value })}
              required
              maxLength={128}
            />
          </label>
          <label className={styles.field}>
            <span>{t("adminUbetterTenant")}</span>
            <input
              value={draft.tenantUsername}
              onChange={(e) =>
                setDraft({ ...draft, tenantUsername: e.target.value })
              }
              required
              maxLength={128}
            />
          </label>
          <label className={styles.field}>
            <span>
              {draft.hasPassword
                ? t("adminUbetterPasswordKeep")
                : t("adminUbetterPassword")}
            </span>
            <div className={styles.passwordField}>
              <input
                type={showPassword ? "text" : "password"}
                value={draft.password}
                onChange={(e) =>
                  setDraft({ ...draft, password: e.target.value })
                }
                required={!draft.id}
                maxLength={256}
                placeholder={draft.hasPassword ? "••••••••" : ""}
                autoComplete="new-password"
              />
              <button
                type="button"
                className={styles.passwordToggle}
                onClick={() => setShowPassword((v) => !v)}
                aria-pressed={showPassword}
                aria-label={
                  showPassword
                    ? t("adminUbetterPasswordHide")
                    : t("adminUbetterPasswordShow")
                }
              >
                {showPassword
                  ? t("adminUbetterPasswordHide")
                  : t("adminUbetterPasswordShow")}
              </button>
            </div>
          </label>
          <label className={styles.field}>
            <span>{t("adminUbetterBaseUrl")}</span>
            <input
              value={draft.baseUrl}
              onChange={(e) => setDraft({ ...draft, baseUrl: e.target.value })}
              maxLength={512}
              placeholder="https://eur.ubetter.com.cn/ems-open-api"
            />
          </label>
          <label className={styles.checkField}>
            <input
              type="checkbox"
              checked={!!draft.enabled}
              onChange={(e) =>
                setDraft({ ...draft, enabled: e.target.checked })
              }
            />
            <span>{t("adminUbetterEnabled")}</span>
          </label>
          <div className={styles.formActions}>
            <button type="submit" className={styles.submit} disabled={busy}>
              {busy ? t("adminSaving") : t("adminSave")}
            </button>
            <button
              type="button"
              className={styles.logout}
              disabled={busy}
              onClick={() => {
                setDraft(null);
                setShowPassword(false);
              }}
            >
              {t("adminCancel")}
            </button>
          </div>
        </form>
      ) : null}
    </section>
  );
}
