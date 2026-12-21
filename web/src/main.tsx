import React, { useEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import { HttpAgent } from "@ag-ui/client";
import "./style.css";
import {
  LanguageContext,
  translate,
  useTranslator,
  type Language,
} from "./i18n";
const Surface = React.lazy(() =>
  import("./Surface").then((m) => ({ default: m.Surface })),
);

const token =
  new URLSearchParams(location.hash.slice(1)).get("token") ||
  sessionStorage.getItem("rd-token") ||
  "";
if (token) {
  sessionStorage.setItem("rd-token", token);
  history.replaceState(null, "", location.pathname);
}
const headers = {
  Authorization: "Bearer " + token,
  "Content-Type": "application/json",
};
async function api(path: string, body?: unknown) {
  const response = await fetch(path, {
    headers,
    method: body === undefined ? "GET" : "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw Error(await response.text());
  return response.json();
}
type Entry = {
  id: string;
  role: string;
  text?: string;
  data?: any;
  image?: string;
};
function BenchChart({ runs }: { runs: any[] }) {
  const t = useTranslator();
  return (
    <div className="bench-chart">
      {[
        ["average_fps", "Average FPS"],
        ["one_percent_low", "1% low"],
        ["battery_watts", "Battery W"],
      ].map(([key, label]) => {
        const max = Math.max(1, ...runs.map((r) => Number(r[key]) || 0));
        return (
          <section key={key}>
            <strong>{t(label)}</strong>
            {runs.map((r, i) => (
              <div key={i} className="bar-row">
                <span>{r.label || t("Run") + " " + (i + 1)}</span>
                <div className="bar-track">
                  <div
                    style={{ width: (100 * (Number(r[key]) || 0)) / max + "%" }}
                  />
                </div>
                <b>
                  {typeof r[key] === "number"
                    ? r[key].toFixed(1)
                    : t("Unavailable")}
                </b>
              </div>
            ))}
          </section>
        );
      })}
    </div>
  );
}
function Data({ value }: { value: any }) {
  const t = useTranslator();
  if (value == null) return null;
  if (
    Array.isArray(value) &&
    value.some((v) => v === null || typeof v !== "object")
  )
    return (
      <ul>
        {value.map((v, i) => (
          <li key={i}>{String(v)}</li>
        ))}
      </ul>
    );
  if (
    Array.isArray(value) &&
    value.length &&
    value.every((v) => "average_fps" in v)
  )
    return (
      <>
        <BenchChart runs={value} />
        <details>
          <summary>{t("Raw measurements")}</summary>
          <pre>{JSON.stringify(value, null, 2)}</pre>
        </details>
      </>
    );
  if (Array.isArray(value))
    return value.length ? (
      <div className="tablewrap">
        <table>
          <thead>
            <tr>
              {Object.keys(value[0] || {}).map((k) => (
                <th key={k}>{t(k.replaceAll("_", " "))}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {value.map((row, i) => (
              <tr key={i}>
                {Object.values(row).map((v, j) => (
                  <td key={j}>
                    {typeof v === "object"
                      ? JSON.stringify(v)
                      : String(v ?? "—")}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    ) : (
      <p>{t("No entries.")}</p>
    );
  if (typeof value === "object")
    return (
      <div className="data">
        {Object.entries(value).map(([key, v]) => (
          <section key={key}>
            <span>{t(key.replaceAll("_", " "))}</span>
            {typeof v === "object" && v !== null ? (
              <Data value={v} />
            ) : (
              <strong>{String(v ?? t("Unavailable"))}</strong>
            )}
          </section>
        ))}
      </div>
    );
  return <p>{String(value)}</p>;
}
function App() {
  const [language, setLanguage] = useState<Language>(() =>
    localStorage.getItem("rd-language") === "ru" ? "ru" : "en",
  );
  const t = (text: string) => translate(language, text);
  useEffect(() => {
    localStorage.setItem("rd-language", language);
    document.documentElement.lang = language;
  }, [language]);
  const [config, setConfig] = useState<any>({ profiles: [], agents: {} }),
    [profile, setProfile] = useState("default"),
    [agent, setAgent] = useState("codex");
  const [model, setModel] = useState("");
  const [customModel, setCustomModel] = useState("");
  const [effort, setEffort] = useState("");
  const [modelOptions, setModelOptions] = useState<any>({
    models: [],
    efforts: [],
    custom: false,
  });
  const [loadingModels, setLoadingModels] = useState(false);
  const selectedModel = model === "__custom" ? customModel.trim() : model;
  const reasoningOptions =
    modelOptions.models.find(
      (item: any) => item.id === model || (!model && item.default),
    )?.efforts ??
    modelOptions.efforts ??
    [];
  useEffect(() => {
    let cancelled = false;
    setModelOptions({ models: [], efforts: [], custom: false });
    setLoadingModels(false);
    if (!config.agents[agent]) return;
    setLoadingModels(true);
    api("/api/models/" + agent)
      .then((options) => {
        if (!cancelled) setModelOptions(options);
      })
      .catch(() => {
        if (!cancelled)
          setModelOptions({ models: [], efforts: [], custom: true });
      })
      .finally(() => {
        if (!cancelled) setLoadingModels(false);
      });
    return () => {
      cancelled = true;
    };
  }, [agent, config.agents]);
  const [threads, setThreads] = useState<any[]>([]);
  const [observation, setObservation] = useState<any>(null);
  const [entries, setEntries] = useState<Entry[]>([]),
    [prompt, setPrompt] = useState(""),
    [busy, setBusy] = useState(false),
    [approval, setApproval] = useState<any>(null),
    [error, setError] = useState(""),
    [screen, setScreen] = useState(""),
    [setup, setSetup] = useState(false),
    [installer, setInstaller] = useState<any>(null),
    [form, setForm] = useState({
      name: "default",
      ip: "",
      lan: "",
      pc: "",
      fingerprint: "",
    });
  const thread = useRef<string>(crypto.randomUUID()),
    messages = useRef<any[]>([]),
    approvalData = useRef<any>(null),
    agentRef = useRef<any>(null),
    output = useRef<HTMLDivElement>(null);
  const refresh = () =>
    api("/api/config")
      .then((c) => {
        setConfig(c);
        if (c.profiles.includes(c.defaultProfile)) setProfile(c.defaultProfile);
        else if (c.profiles.length && !c.profiles.includes(profile))
          setProfile(c.profiles[0]);
      })
      .catch((e) => setError(e.message));
  useEffect(() => {
    refresh();
    api("/api/threads")
      .then(setThreads)
      .catch(() => {});
  }, []);
  useEffect(() => {
    output.current?.scrollTo(0, output.current.scrollHeight);
  }, [entries, approval]);
  function append(entry: Entry) {
    setEntries((p) => [...p, entry]);
  }
  function onEvent(ev: any) {
    switch (ev.type) {
      case "TEXT_MESSAGE_START":
        append({ id: ev.messageId, role: "assistant", text: "" });
        break;
      case "TEXT_MESSAGE_CONTENT":
        setEntries((p) =>
          p.map((e) =>
            e.id === ev.messageId
              ? { ...e, text: (e.text || "") + ev.delta }
              : e,
          ),
        );
        break;
      case "TOOL_CALL_START":
        append({
          id: ev.toolCallId,
          role: "tool",
          text: ev.toolCallName.replaceAll("_", " "),
        });
        break;
      case "TOOL_CALL_RESULT": {
        const parts =
          typeof ev.content === "string"
            ? [{ type: "text", text: ev.content }]
            : ev.content;
        let data: any = null,
          image = "";
        for (const part of parts || []) {
          if (part.type === "text") {
            try {
              data = JSON.parse(part.text);
            } catch {
              data = part.text;
            }
          }
          if (part.type === "image") {
            image =
              part.source.type === "data"
                ? "data:" +
                  part.source.mimeType +
                  ";base64," +
                  part.source.value
                : part.source.value;
            setScreen(image);
          }
        }
        if (image && data?.id) setObservation(data);
        setEntries((p) =>
          p.map((e) => (e.id === ev.toolCallId ? { ...e, data, image } : e)),
        );
        break;
      }
      case "ACTIVITY_SNAPSHOT":
        if (ev.activityType === "remotedeck.presentation")
          append({ id: ev.messageId, role: "presentation", data: ev.content });
        break;
      case "STATE_SNAPSHOT":
        approvalData.current = ev.snapshot.approval;
        if (ev.snapshot.profile) setProfile(ev.snapshot.profile);
        if (ev.snapshot.agent) setAgent(ev.snapshot.agent);
        if (typeof ev.snapshot.model === "string") setModel(ev.snapshot.model);
        if (typeof ev.snapshot.effort === "string")
          setEffort(ev.snapshot.effort);
        break;
      case "RUN_FINISHED":
        if (ev.outcome?.type === "interrupt")
          setApproval({ ...ev.outcome.interrupts[0], ...approvalData.current });
        break;
      case "RUN_ERROR":
        setError(ev.message);
        break;
    }
  }
  async function run(text: string, decision?: boolean) {
    if (busy) return;
    setBusy(true);
    setError("");
    const pending = approval;
    setApproval(null);
    if (text) {
      const id = crypto.randomUUID();
      append({ id, role: "user", text });
      messages.current.push({ id, role: "user", content: text });
    }
    try {
      // Use the SDK transport with standard input and subscribe to its event stream.
      const client = new HttpAgent({
        url: location.origin + "/ag-ui",
        headers,
        threadId: thread.current,
      });
      agentRef.current = client;
      const input: any = {
        threadId: thread.current,
        runId: crypto.randomUUID(),
        messages: messages.current,
        state: {},
        tools: [],
        context: [],
        forwardedProps: {
          profile,
          agent,
          language,
          model: selectedModel,
          effort,
        },
        protocolVersion: "1.0",
      };
      if (pending)
        input.resume = [
          {
            interruptId: pending.id,
            status: "resolved",
            payload: { approved: decision === true },
          },
        ];
      await new Promise<void>((resolve, reject) => {
        const subscription = client
          .run(input)
          .subscribe({ next: onEvent, error: reject, complete: resolve });
        agentRef.current = { abortRun: () => subscription.unsubscribe() };
      });
    } catch (e: any) {
      setError(e.message || String(e));
    } finally {
      setBusy(false);
      api("/api/threads")
        .then(setThreads)
        .catch(() => {});
    }
  }
  function reset() {
    thread.current = crypto.randomUUID();
    messages.current = [];
    setEntries([]);
    setScreen("");
    setApproval(null);
    setError("");
  }
  async function loadThread(id: string) {
    try {
      const events = await api("/api/history/" + id);
      thread.current = id;
      messages.current = [];
      setEntries([]);
      setScreen("");
      setApproval(null);
      for (const ev of events) {
        if (ev.type === "MESSAGES_SNAPSHOT") {
          for (const m of ev.messages || []) {
            if (m.role === "user") {
              messages.current.push(m);
              append({ id: m.id, role: "user", text: m.content });
            }
          }
        } else if (ev.type !== "RUN_FINISHED") onEvent(ev);
      }
    } catch (e: any) {
      setError(e.message);
    }
  }
  async function stop() {
    try {
      await api("/api/cancel/" + thread.current, {});
      setApproval(null);
    } catch (e: any) {
      setError(e.message);
    }
  }
  async function createInstaller() {
    try {
      setInstaller(await api("/api/setup", form));
      await refresh();
    } catch (e: any) {
      setError(e.message);
    }
  }
  async function pair() {
    try {
      await api("/api/pair", {
        profile: form.name,
        fingerprint: form.fingerprint,
      });
      setSetup(false);
      await refresh();
      setProfile(form.name);
    } catch (e: any) {
      setError(e.message);
    }
  }
  return (
    <LanguageContext.Provider value={language}>
      <div className="app">
        <aside>
          <div className="brand">
            <span className="mark">RD</span>
            <div>
              RemoteDeck<small>{t("Agent workspace")}</small>
            </div>
          </div>
          <label>
            {t("Language")}
            <select
              aria-label={t("Language")}
              value={language}
              onChange={(e) => setLanguage(e.target.value as Language)}
            >
              <option value="en">English</option>
              <option value="ru">Русский</option>
            </select>
          </label>
          <label>
            Steam Deck
            <select
              value={profile}
              disabled={busy || entries.length > 0}
              onChange={(e) => setProfile(e.target.value)}
            >
              {config.profiles.length ? (
                config.profiles.map((p: string) => <option key={p}>{p}</option>)
              ) : (
                <option value="default">{t("No paired profile")}</option>
              )}
            </select>
          </label>
          <button className="secondary" onClick={() => setSetup(!setup)}>
            {t("+ Pair device")}
          </button>
          <label>
            {t("AI agent")}
            <select
              value={agent}
              disabled={busy || entries.length > 0}
              onChange={(e) => {
                setAgent(e.target.value);
                setModel("");
                setEffort("");
                setCustomModel("");
              }}
            >
              {Object.entries(config.agents).map(([k, v]) => (
                <option key={k} value={k}>
                  {k} {v ? "" : t("(not installed)")}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("Model")}
            <select
              aria-label={t("Model")}
              value={model}
              disabled={busy || entries.length > 0 || loadingModels}
              onChange={(e) => {
                setModel(e.target.value);
                setEffort("");
              }}
            >
              <option value="">
                {t(loadingModels ? "Loading models…" : "Provider default")}
              </option>
              {modelOptions.models.map((item: any) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
              {modelOptions.custom && (
                <option value="__custom">{t("Custom model ID")}</option>
              )}
              {model &&
                !modelOptions.models.some((m: any) => m.id === model) &&
                model !== "__custom" && <option value={model}>{model}</option>}
            </select>
            {model === "__custom" && (
              <input
                aria-label={t("Custom model ID")}
                value={customModel}
                disabled={busy || entries.length > 0}
                onChange={(e) => setCustomModel(e.target.value)}
              />
            )}
          </label>
          <label>
            {t("Reasoning")}
            <select
              aria-label={t("Reasoning")}
              value={effort}
              disabled={busy || entries.length > 0 || !reasoningOptions.length}
              onChange={(e) => setEffort(e.target.value)}
            >
              <option value="">{t("Provider default")}</option>
              {reasoningOptions.map((level: string) => (
                <option key={level} value={level}>
                  {t(level)}
                </option>
              ))}
            </select>
          </label>
          <button
            className="secondary"
            disabled={busy || !!approval}
            onClick={reset}
          >
            {t("New conversation")}
          </button>
          <div className="divider" />
          <div className="navlabel">{t("Recent conversations")}</div>
          {threads.slice(0, 5).map((t) => (
            <button
              key={t.id}
              className="nav"
              disabled={busy || !!approval}
              onClick={() => loadThread(t.id)}
            >
              {translate(language, "Session")} {t.id.slice(0, 8)}
            </button>
          ))}
          <div className="divider" />
          <div className="navlabel">{t("Quick actions")}</div>
          {[
            "Inspect Steam Deck status",
            "List my installed games",
            "Show the current screen",
            "List recent transactions",
          ].map((p) => (
            <button
              key={p}
              className="nav"
              disabled={busy || !!approval}
              onClick={() => run(t(p))}
            >
              {t(p)}
            </button>
          ))}
          <div className="foot">{t("Local connection · AG-UI")}</div>
        </aside>
        <main>
          <header>
            <div>
              <h1>{t("Deck workspace")}</h1>
              <p>
                {profile} / {agent}
              </p>
            </div>
            {(busy || approval) && (
              <button className="secondary" onClick={stop}>
                {t("Stop")}
              </button>
            )}
          </header>
          {error && <div className="error">{error}</div>}
          {setup && (
            <div className="setup">
              <h2>{t("Pair your Steam Deck")}</h2>
              {["name", "ip", "lan", "pc"].map((k) => (
                <label key={k}>
                  {t(
                    (
                      {
                        name: "Profile name",
                        ip: "Deck IPv4",
                        lan: "LAN CIDR",
                        pc: "Controller IPv4",
                      } as any
                    )[k],
                  )}
                  <input
                    value={(form as any)[k]}
                    onChange={(e) => setForm({ ...form, [k]: e.target.value })}
                  />
                </label>
              ))}
              <button onClick={createInstaller}>
                {t("Generate installer")}
              </button>
              {installer && (
                <>
                  <p>
                    {t(
                      "Transfer the installer to the Deck and verify its checksum before running it in Konsole.",
                    )}
                  </p>
                  <code>{installer.sha256}</code>
                  <a
                    download="deck-install.sh"
                    href={
                      "data:text/x-shellscript;charset=utf-8," +
                      encodeURIComponent(installer.installer)
                    }
                  >
                    {t("Download installer")}
                  </a>
                  <label>
                    {t("Fingerprint shown on the Deck")}
                    <input
                      value={form.fingerprint}
                      onChange={(e) =>
                        setForm({ ...form, fingerprint: e.target.value })
                      }
                    />
                  </label>
                  <button onClick={pair}>{t("Verify and pair")}</button>
                </>
              )}
            </div>
          )}
          <div className="conversation" ref={output}>
            {!entries.length && !setup && (
              <div className="welcome">
                <div className="hero-icon">⌁</div>
                <h2>{t("What would you like to do?")}</h2>
                <p>
                  {t(
                    "Inspect your games, diagnose problems, review mods or check performance on your Steam Deck.",
                  )}
                </p>
              </div>
            )}
            {entries.map((e) => (
              <article key={e.id} className={"entry " + e.role}>
                <div className="entry-label">
                  {e.role === "user"
                    ? t("You")
                    : e.role === "tool"
                      ? t("RemoteDeck tool")
                      : e.role === "presentation"
                        ? t("Agent summary")
                        : agent}
                </div>
                {e.text && <p>{e.role === "tool" ? t(e.text) : e.text}</p>}
                {e.data !== undefined &&
                  (e.role === "presentation" ? (
                    <React.Suspense
                      fallback={<p>{t("Loading visual summary…")}</p>}
                    >
                      <Surface title={e.data.title} rows={e.data.rows} />
                    </React.Suspense>
                  ) : (
                    <Data value={e.data} />
                  ))}
              </article>
            ))}
            {approval && (
              <article className="approval">
                <h3>{t("Review requested change")}</h3>
                <p>
                  {approval.name
                    ? t("Approve operation") +
                      " — " +
                      t(approval.name.replaceAll("_", " "))
                    : approval.message}
                </p>
                <Data value={approval.preview || approval.args} />
                <div className="actions">
                  <button className="secondary" onClick={() => run("", false)}>
                    {t("Decline")}
                  </button>
                  <button onClick={() => run("", true)}>{t("Approve")}</button>
                </div>
              </article>
            )}
            {busy && <p className="working">{t("Agent is working…")}</p>}
          </div>
          <form
            className="composer"
            onSubmit={(e) => {
              e.preventDefault();
              if (prompt.trim()) {
                run(prompt.trim());
                setPrompt("");
              }
            }}
          >
            <textarea
              aria-label={t("Message")}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder={t("Ask your agent about your Steam Deck…")}
              disabled={busy || !!approval}
            />
            <button disabled={busy || !!approval || !prompt.trim()}>
              {t("Send ↑")}
            </button>
          </form>
        </main>
        <aside className="inspector">
          <h2>{t("Deck display")}</h2>
          {screen ? (
            <img
              src={screen}
              alt={t("Latest Deck screenshot")}
              onClick={(e) => {
                if (!observation || busy || approval) return;
                const box = e.currentTarget.getBoundingClientRect();
                const x = Math.floor(
                  ((e.clientX - box.left) * observation.width) / box.width,
                );
                const y = Math.floor(
                  ((e.clientY - box.top) * observation.height) / box.height,
                );
                run(
                  "Send a single click at (" +
                    x +
                    ", " +
                    y +
                    ") for focused AppID " +
                    (observation.appid || "desktop") +
                    " from snapshot " +
                    observation.id +
                    ". Verify the focus and request approval.",
                );
              }}
            />
          ) : (
            <div className="screenempty">{t("No screen captured")}</div>
          )}
          <button
            className="secondary"
            disabled={busy || !!approval}
            onClick={() => run(t("Capture the current screen"))}
          >
            {t("Refresh capture")}
          </button>
          <p>
            {t(
              "Observations are captured on demand. The agent verifies the focused application before sending input.",
            )}
          </p>
        </aside>
      </div>
    </LanguageContext.Provider>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
