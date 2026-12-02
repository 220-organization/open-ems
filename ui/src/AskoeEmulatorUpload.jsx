import { useCallback, useRef, useState } from "react";
import "./askoe-emulator.css";

function apiUrl(path) {
  const base = (process.env.REACT_APP_API_BASE_URL || "").replace(/\/$/, "");
  if (!base) return path;
  return `${base}${path}`;
}

/**
 * Upload card for the ASKOE perfect-arbitrage emulator.
 * Shows the expected DTEK layout and posts the file to /api/askoe/parse.
 */
export default function AskoeEmulatorUpload({ t, parsed, onParsed, onClear }) {
  const inputRef = useRef(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const uploadFile = useCallback(
    async (file) => {
      if (!file) return;
      setBusy(true);
      setError("");
      try {
        const body = new FormData();
        body.append("file", file);
        const r = await fetch(apiUrl("/api/askoe/parse"), {
          method: "POST",
          body,
          cache: "no-store",
        });
        const data = await r.json().catch(() => ({}));
        if (!r.ok || data?.ok === false) {
          throw new Error(
            String(data?.detail || data?.message || t("askoeUploadError")),
          );
        }
        if (!Array.isArray(data.days) || data.days.length === 0) {
          throw new Error(t("askoeUploadError"));
        }
        onParsed?.({
          fileName: data.fileName || file.name,
          location: data.location || "",
          point: data.point || "",
          serial: data.serial || "",
          firstDate: data.firstDate || data.days[0]?.date || "",
          days: data.days,
        });
      } catch (e) {
        setError(e instanceof Error ? e.message : t("askoeUploadError"));
      } finally {
        setBusy(false);
        if (inputRef.current) inputRef.current.value = "";
      }
    },
    [onParsed, t],
  );

  if (parsed?.days?.length) {
    return (
      <div className="askoe-emulator askoe-emulator--ready">
        <p className="askoe-emulator__ready">
          {t("askoeEmulatorReady", {
            point: parsed.point || parsed.serial || "ASKOE",
            days: String(parsed.days.length),
            fileName: parsed.fileName || "askoe.xlsx",
          })}
        </p>
        <button
          type="button"
          className="askoe-emulator__clear"
          onClick={() => {
            setError("");
            onClear?.();
          }}
        >
          {t("askoeEmulatorClear")}
        </button>
      </div>
    );
  }

  return (
    <div className="askoe-emulator">
      <h2 className="askoe-emulator__title">{t("askoeUploadTitle")}</h2>
      <p className="askoe-emulator__hint">{t("askoeUploadHint")}</p>

      <div className="askoe-emulator__actions">
        <button
          type="button"
          className="askoe-emulator__upload"
          disabled={busy}
          onClick={() => inputRef.current?.click()}
        >
          {busy ? t("askoeUploadBusy") : t("askoeUploadButton")}
        </button>
        <a
          className="askoe-emulator__example"
          href={apiUrl("/api/askoe/example.xlsx")}
          download="askoe-example-dtek.xlsx"
        >
          {t("askoeUploadExample")}
        </a>
        <input
          ref={inputRef}
          type="file"
          accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          hidden
          onChange={(e) => void uploadFile(e.target.files?.[0])}
        />
      </div>

      {error ? (
        <p className="askoe-emulator__error" role="alert">
          {error}
        </p>
      ) : null}

      <div className="askoe-emulator__format">
        <h3 className="askoe-emulator__format-title">{t("askoeFormatTitle")}</h3>
        <p className="askoe-emulator__format-note">{t("askoeFormatNote")}</p>
        <table className="askoe-emulator__table">
          <tbody>
            <tr>
              <th>{t("askoeFormatLocation")}</th>
              <td>ПрАТ "ДТЕК КЕМ"/ТП/…</td>
              <td />
            </tr>
            <tr>
              <th>{t("askoeFormatPoint")}</th>
              <td>ВРП-3-2 … (67378537)</td>
              <td />
            </tr>
            <tr>
              <th>{t("askoeFormatChannel")}</th>
              <td>A+ (Лічильник) Основн.</td>
              <td />
            </tr>
            <tr>
              <th>{t("askoeFormatSerial")}</th>
              <td>67378537</td>
              <td>67378537</td>
            </tr>
            <tr>
              <th>{t("askoeFormatDate")}</th>
              <td>01.11.2025</td>
              <td>02.11.2025</td>
            </tr>
            <tr>
              <th>00:00-01:00</th>
              <td>0.00008</td>
              <td>0</td>
            </tr>
            <tr>
              <th>{t("askoeFormatHour")}</th>
              <td>…</td>
              <td>…</td>
            </tr>
            <tr>
              <th>23:00-24:00</th>
              <td>0.00008</td>
              <td>0</td>
            </tr>
            <tr>
              <th>{t("askoeFormatTotal")}</th>
              <td>0.01</td>
              <td>0.006</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}
