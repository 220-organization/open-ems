import { useCallback, useEffect, useMemo, useState } from "react";
import styles from "../AdminPage.module.css";

function apiBase() {
  return (process.env.REACT_APP_API_BASE_URL || "").replace(/\/$/, "");
}

function emptyDraft() {
  return {
    id: null,
    name: "",
    enabled: true,
    sortOrder: "0",
    members: [],
  };
}

function draftFromRow(row) {
  return {
    id: row.id,
    name: row.name || "",
    enabled: row.enabled !== false,
    sortOrder: String(row.sortOrder ?? 0),
    members: (row.members || []).map((m) => ({
      provider: m.provider,
      sourceId: m.sourceId,
      label: m.label || m.sourceId,
      capacityKwh: m.capacityKwh == null ? "" : String(m.capacityKwh),
    })),
  };
}

function memberKey(m) {
  return `${m.provider}:${m.sourceId}`;
}

function providerLabel(t, provider) {
  if (provider === "deye") return t("essDeyeCloud");
  if (provider === "huawei") return t("essHuaweiFusionSolar");
  if (provider === "ubetter") return t("essUbetter");
  if (provider === "gridlab") return t("essGridLab");
  return provider;
}

export default function PlantsCrud({ t, token, onLogout }) {
  const [items, setItems] = useState([]);
  const [sources, setSources] = useState([]);
  const [draft, setDraft] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [plantsRes, sourcesRes] = await Promise.all([
        fetch(`${apiBase()}/api/admin/plants`, {
          headers: { token },
          cache: "no-store",
        }),
        fetch(`${apiBase()}/api/admin/plant-sources`, {
          headers: { token },
          cache: "no-store",
        }),
      ]);
      if (plantsRes.status === 401 || sourcesRes.status === 401) {
        onLogout?.();
        return;
      }
      if (!plantsRes.ok) throw new Error("load");
      const plantsData = await plantsRes.json();
      setItems(Array.isArray(plantsData.items) ? plantsData.items : []);
      if (sourcesRes.ok) {
        const sourcesData = await sourcesRes.json();
        setSources(Array.isArray(sourcesData.items) ? sourcesData.items : []);
      }
    } catch {
      setError(t("adminLoadFailed"));
    } finally {
      setLoading(false);
    }
  }, [t, token, onLogout]);

  useEffect(() => {
    load();
  }, [load]);

  const sourcesByProvider = useMemo(() => {
    const map = new Map();
    for (const src of sources) {
      const list = map.get(src.provider) || [];
      list.push(src);
      map.set(src.provider, list);
    }
    return map;
  }, [sources]);

  const selectedKeys = useMemo(() => {
    if (!draft) return new Set();
    return new Set((draft.members || []).map(memberKey));
  }, [draft]);

  const toggleSource = (src) => {
    if (!draft) return;
    const key = memberKey(src);
    const exists = draft.members.find((m) => memberKey(m) === key);
    if (exists) {
      setDraft({
        ...draft,
        members: draft.members.filter((m) => memberKey(m) !== key),
      });
      return;
    }
    setDraft({
      ...draft,
      members: [
        ...draft.members,
        {
          provider: src.provider,
          sourceId: src.sourceId,
          label: src.label || src.sourceId,
          capacityKwh: "",
        },
      ],
    });
  };

  const setMemberCapacity = (key, value) => {
    if (!draft) return;
    setDraft({
      ...draft,
      members: draft.members.map((m) =>
        memberKey(m) === key ? { ...m, capacityKwh: value } : m,
      ),
    });
  };

  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    const body = {
      name: draft.name.trim(),
      enabled: !!draft.enabled,
      sortOrder: Number.parseInt(String(draft.sortOrder || "0"), 10) || 0,
      members: (draft.members || []).map((m) => ({
        provider: m.provider,
        sourceId: m.sourceId,
        label: m.label || m.sourceId,
        capacityKwh:
          String(m.capacityKwh || "").trim() === ""
            ? null
            : Number.parseFloat(String(m.capacityKwh)),
      })),
    };
    try {
      const url = draft.id
        ? `${apiBase()}/api/admin/plants/${draft.id}`
        : `${apiBase()}/api/admin/plants`;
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
    if (!window.confirm(t("adminPlantDeleteConfirm", { name: row.name })))
      return;
    setBusy(true);
    setError("");
    try {
      const response = await fetch(`${apiBase()}/api/admin/plants/${row.id}`, {
        method: "DELETE",
        headers: { token },
      });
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

  return (
    <section className={styles.panel} aria-label={t("adminSectionPlants")}>
      <div className={styles.panelHeader}>
        <h2 className={styles.panelTitle}>{t("adminPlantsTitle")}</h2>
        <button
          type="button"
          className={styles.submit}
          disabled={busy}
          onClick={() => setDraft(emptyDraft())}
        >
          {t("adminPlantAdd")}
        </button>
      </div>
      <p className={styles.lead}>{t("adminPlantsLead")}</p>
      {error ? <p className={styles.error}>{error}</p> : null}
      {loading ? <p className={styles.lead}>{t("adminLoading")}</p> : null}
      {!loading && items.length === 0 && !draft ? (
        <p className={styles.lead}>{t("adminPlantsEmpty")}</p>
      ) : null}
      {items.length > 0 ? (
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>{t("adminPlantName")}</th>
                <th>{t("adminPlantMembers")}</th>
                <th>{t("adminUbetterEnabled")}</th>
                <th>{t("adminActions")}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((row) => (
                <tr key={row.id}>
                  <td>{row.name}</td>
                  <td>{(row.members || []).length}</td>
                  <td>{row.enabled ? t("adminYes") : t("adminNo")}</td>
                  <td className={styles.rowActions}>
                    <button
                      type="button"
                      className={styles.linkBtn}
                      disabled={busy}
                      onClick={() => setDraft(draftFromRow(row))}
                    >
                      {t("adminEdit")}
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
            <span>{t("adminPlantName")}</span>
            <input
              value={draft.name}
              onChange={(e) => setDraft({ ...draft, name: e.target.value })}
              required
              maxLength={200}
            />
          </label>
          <label className={styles.field}>
            <span>{t("adminPlantSortOrder")}</span>
            <input
              value={draft.sortOrder}
              onChange={(e) =>
                setDraft({ ...draft, sortOrder: e.target.value })
              }
              inputMode="numeric"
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
          <fieldset className={styles.fieldset}>
            <legend>{t("adminPlantPickSources")}</legend>
            {sources.length === 0 ? (
              <p className={styles.lead}>{t("adminPlantSourcesEmpty")}</p>
            ) : (
              [...sourcesByProvider.entries()].map(([provider, list]) => (
                <div key={provider} className={styles.sourceGroup}>
                  <h3 className={styles.sourceGroupTitle}>
                    {providerLabel(t, provider)}
                  </h3>
                  {list.map((src) => {
                    const key = memberKey(src);
                    const checked = selectedKeys.has(key);
                    return (
                      <label key={key} className={styles.checkField}>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleSource(src)}
                        />
                        <span>
                          {src.label || src.sourceId}
                          <span className={styles.muted}>
                            {" "}
                            · {src.sourceId}
                          </span>
                        </span>
                      </label>
                    );
                  })}
                </div>
              ))
            )}
          </fieldset>
          {draft.members.length > 0 ? (
            <fieldset className={styles.fieldset}>
              <legend>{t("adminPlantCapacityLegend")}</legend>
              {draft.members.map((m) => (
                <label key={memberKey(m)} className={styles.field}>
                  <span>
                    {providerLabel(t, m.provider)} · {m.label || m.sourceId}
                  </span>
                  <input
                    value={m.capacityKwh}
                    onChange={(e) =>
                      setMemberCapacity(memberKey(m), e.target.value)
                    }
                    inputMode="decimal"
                    placeholder={t("adminPlantCapacityPlaceholder")}
                  />
                </label>
              ))}
            </fieldset>
          ) : null}
          <div className={styles.formActions}>
            <button type="submit" className={styles.submit} disabled={busy}>
              {busy ? t("adminSaving") : t("adminSave")}
            </button>
            <button
              type="button"
              className={styles.logout}
              disabled={busy}
              onClick={() => setDraft(null)}
            >
              {t("adminCancel")}
            </button>
          </div>
        </form>
      ) : null}
    </section>
  );
}
