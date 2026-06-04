import React from "react";
import ReactDOM from "react-dom/client";
import {
  Bell,
  BookOpen,
  Briefcase,
  Camera,
  ArrowLeft,
  CheckCircle2,
  ChevronDown,
  ClipboardList,
  FileArchive,
  FileText,
  Gavel,
  History,
  House,
  Keyboard,
  LogOut,
  Menu,
  Mic,
  Monitor,
  MoreHorizontal,
  PauseCircle,
  Play,
  Plus,
  Radio,
  Search,
  ShieldCheck,
  Smartphone,
  Square,
  UserCog,
  Users,
  Video
} from "lucide-react";
import "./styles.css";

const API_BASE = import.meta.env.VITE_API_BASE || "http://localhost:8000/api";

type Role =
  | "admin"
  | "supervisor"
  | "case_manager"
  | "text_operator"
  | "voice_video_operator"
  | "observer";

type User = {
  id: string;
  email: string;
  display_name: string;
  role: Role;
  mfa_enabled: boolean;
};

type Persona = {
  id: string;
  alias: string;
  status: string;
  backstory: string;
  approved_talking_points: string;
  writing_style_notes: string;
  voice_video_behavior_notes: string;
  do_not_say_boundaries: string;
  escalation_rules: string;
  case_specific_notes: string;
};

type CaseRecord = {
  id: string;
  case_number: string;
  title: string;
  legal_basis: string;
  status: "draft" | "active" | "paused" | "closed" | "archived";
  persona_id: string | null;
  objective: string;
  retention_policy: string;
  assigned_user_ids: string[];
  active_session_id: string | null;
};

type AndroidSession = {
  id: string;
  provider_session_id: string;
  case_id: string;
  persona_id: string;
  status: string;
  container_name: string;
  screen_url: string;
  recording: boolean;
  started_at: string | null;
  stopped_at: string | null;
  destroyed_at: string | null;
};

type Note = {
  id: string;
  case_id: string;
  author_id: string;
  author_name: string;
  note_type: string;
  body: string;
  created_at: string;
};

type Evidence = {
  id: string;
  case_id: string;
  evidence_type: string;
  title: string;
  storage_key: string;
  sha256: string;
  source: string;
  created_at: string;
};

type Audit = {
  id: string;
  actor_name: string;
  action: string;
  target_type: string;
  target_id: string;
  ip_address: string;
  created_at: string;
};

type Bootstrap = {
  user: User;
  cases: CaseRecord[];
  personas: Persona[];
  users: User[];
  sessions: AndroidSession[];
  notes: Note[];
  evidence: Evidence[];
  audit: Audit[];
  policy: {
    name: string;
    status: string;
    recording_indicator_required: boolean;
    retention_policy: string;
    platform_evasion_prohibited: boolean;
  };
};

function roleLabel(role: Role) {
  return role
    .split("_")
    .map((part) => part[0].toUpperCase() + part.slice(1))
    .join(" ");
}

function timeOnly(value?: string | null) {
  if (!value) return "--";
  return new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" }).format(new Date(value));
}

function statusClass(status: string) {
  if (status === "active" || status === "running") return "status ok";
  if (status === "paused" || status === "draft" || status === "stopped") return "status warn";
  return "status muted";
}

function App() {
  const [token, setToken] = React.useState(() => localStorage.getItem("dsms_token") || "");
  const [data, setData] = React.useState<Bootstrap | null>(null);
  const [selectedCaseId, setSelectedCaseId] = React.useState<string>("");
  const [search, setSearch] = React.useState("");
  const [noteBody, setNoteBody] = React.useState("");
  const [noteType, setNoteType] = React.useState("observation");
  const [formOpen, setFormOpen] = React.useState<"case" | "persona" | null>(null);
  const [error, setError] = React.useState("");
  const [loadingAction, setLoadingAction] = React.useState("");

  const authFetch = React.useCallback(
    async (path: string, init: RequestInit = {}) => {
      const response = await fetch(`${API_BASE}${path}`, {
        ...init,
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
          ...(init.headers || {})
        }
      });
      if (!response.ok) {
        const detail = await response.json().catch(() => ({ detail: response.statusText }));
        throw new Error(detail.detail || "Request failed");
      }
      return response;
    },
    [token]
  );

  const refresh = React.useCallback(async () => {
    if (!token) return;
    const response = await authFetch("/bootstrap");
    const payload = (await response.json()) as Bootstrap;
    setData(payload);
    setSelectedCaseId((current) => current || payload.cases[0]?.id || "");
  }, [authFetch, token]);

  React.useEffect(() => {
    refresh().catch((err) => {
      setError(err.message);
      localStorage.removeItem("dsms_token");
      setToken("");
    });
  }, [refresh]);

  React.useEffect(() => {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => undefined);
    }
  }, []);

  if (!token) {
    return <LoginScreen onLogin={(newToken) => {
      localStorage.setItem("dsms_token", newToken);
      setToken(newToken);
    }} />;
  }

  if (!data) {
    return <div className="boot">Loading secure workspace...</div>;
  }

  const selectedCase = data.cases.find((item) => item.id === selectedCaseId) || data.cases[0];
  const persona = data.personas.find((item) => item.id === selectedCase?.persona_id) || data.personas[0];
  const sessions = data.sessions.filter((item) => item.case_id === selectedCase?.id);
  const activeSession = sessions.find((item) => item.status === "running") || sessions[0];
  const caseNotes = data.notes.filter((item) => item.case_id === selectedCase?.id);
  const caseEvidence = data.evidence.filter((item) => item.case_id === selectedCase?.id);
  const filteredCases = data.cases.filter((item) =>
    `${item.case_number} ${item.title}`.toLowerCase().includes(search.toLowerCase())
  );

  async function runAction(label: string, action: () => Promise<void>) {
    setError("");
    setLoadingAction(label);
    try {
      await action();
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed");
    } finally {
      setLoadingAction("");
    }
  }

  async function addNote() {
    if (!selectedCase || !noteBody.trim()) return;
    await runAction("note", async () => {
      await authFetch("/notes", {
        method: "POST",
        body: JSON.stringify({ case_id: selectedCase.id, note_type: noteType, body: noteBody.trim() })
      });
      setNoteBody("");
    });
  }

  async function exportEvidence() {
    if (!selectedCase) return;
    setLoadingAction("export");
    const response = await fetch(`${API_BASE}/evidence/export/${selectedCase.id}`, {
      headers: { Authorization: `Bearer ${token}` }
    });
    if (!response.ok) {
      setLoadingAction("");
      setError("Evidence export failed");
      return;
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${selectedCase.case_number}-evidence.zip`;
    link.click();
    URL.revokeObjectURL(url);
    setLoadingAction("");
    await refresh();
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><ShieldCheck size={28} /><span>DSMS</span></div>
        <nav>
          {[
            [Monitor, "Dashboard"],
            [Briefcase, "Cases"],
            [Smartphone, "Decoy Sessions"],
            [BookOpen, "Persona Binders"],
            [FileText, "Live Notes"],
            [FileArchive, "Evidence"],
            [History, "Audit Logs"],
            [Users, "Team"]
          ].map(([Icon, label], index) => (
            <button className={index === 0 ? "nav-item active" : "nav-item"} key={String(label)}>
              {React.createElement(Icon as typeof Monitor, { size: 18 })}
              <span>{String(label)}</span>
            </button>
          ))}
        </nav>
        <div className="sidebar-foot">
          <button className="nav-item"><Gavel size={18} /><span>Policy</span></button>
          <button
            className="nav-item"
            onClick={() => {
              localStorage.removeItem("dsms_token");
              setToken("");
            }}
          >
            <LogOut size={18} /><span>Sign Out</span>
          </button>
          <div className="pwa-dot"><span /> PWA ready</div>
        </div>
      </aside>

      <main className="workspace">
        <header className="topbar">
          <div>
            <p className="system-name">Decoy Session Management System</p>
            <h1>Operations Console</h1>
          </div>
          <div className="policy-strip">
            <ShieldCheck size={22} />
            <div>
              <strong>Legal / consent policy</strong>
              <span>Active · recording indicators required</span>
            </div>
            <ChevronDown size={16} />
          </div>
          <div className="recording-flag">
            <span className={activeSession?.recording ? "rec-dot pulse" : "rec-dot"} />
            <div>
              <strong>{activeSession?.recording ? "Recording" : "Ready to record"}</strong>
              <span>{activeSession?.recording ? "Evidence capture active" : "Policy gated"}</span>
            </div>
          </div>
          <div className="user-box">
            <Bell size={18} />
            <div className="avatar">{data.user.display_name.slice(0, 1)}</div>
            <div><strong>{data.user.display_name}</strong><span>{roleLabel(data.user.role)}</span></div>
          </div>
        </header>

        {error && <div className="error">{error}</div>}

        <section className="grid">
          <CaseList
            cases={filteredCases}
            selectedId={selectedCase?.id || ""}
            search={search}
            onSearch={setSearch}
            onSelect={setSelectedCaseId}
            onNewCase={() => setFormOpen("case")}
          />

          <div className="main-column">
            <CaseDetail
              record={selectedCase}
              persona={persona}
              users={data.users}
              onOpenCase={() => setFormOpen("case")}
              onAssign={(ids) =>
                selectedCase &&
                runAction("assign", async () => {
                  await authFetch(`/cases/${selectedCase.id}/assign`, { method: "POST", body: JSON.stringify({ user_ids: ids }) });
                })
              }
            />
            <div className="lower-grid">
              <PersonaPanel persona={persona} onNewPersona={() => setFormOpen("persona")} />
              <NotesPanel
                notes={caseNotes}
                noteBody={noteBody}
                noteType={noteType}
                onBody={setNoteBody}
                onType={setNoteType}
                onAdd={addNote}
                busy={loadingAction === "note"}
              />
            </div>
          </div>

          <aside className="right-column">
            <AndroidPanel
              caseRecord={selectedCase}
              persona={persona}
              session={activeSession}
              busy={loadingAction}
              onStart={() =>
                selectedCase &&
                persona &&
                runAction("start", async () => {
                  await authFetch("/android/sessions", {
                    method: "POST",
                    body: JSON.stringify({ case_id: selectedCase.id, persona_id: persona.id })
                  });
                })
              }
              onStop={() =>
                activeSession &&
                runAction("stop", async () => {
                  await authFetch(`/android/sessions/${activeSession.id}/stop`, { method: "POST" });
                })
              }
              onDestroy={() =>
                activeSession &&
                runAction("destroy", async () => {
                  await authFetch(`/android/sessions/${activeSession.id}/destroy`, { method: "POST" });
                })
              }
              onRecord={() =>
                activeSession &&
                runAction("record", async () => {
                  await authFetch(`/android/sessions/${activeSession.id}/recording/${activeSession.recording ? "stop" : "start"}`, { method: "POST" });
                })
              }
              onScreenshot={() =>
                activeSession &&
                runAction("screenshot", async () => {
                  await authFetch(`/android/sessions/${activeSession.id}/screenshot`, { method: "POST" });
                })
              }
            />
            <EvidencePanel evidence={caseEvidence} audit={data.audit} onExport={exportEvidence} busy={loadingAction === "export"} />
          </aside>
        </section>

        <TeamPresence users={data.users} />
      </main>

      <PhoneMode caseRecord={selectedCase} session={activeSession} notes={caseNotes} onAddNote={addNote} noteBody={noteBody} onBody={setNoteBody} />

      {formOpen === "case" && (
        <CaseModal
          personas={data.personas}
          onClose={() => setFormOpen(null)}
          onSubmit={(payload) => runAction("case", async () => {
            await authFetch("/cases", { method: "POST", body: JSON.stringify(payload) });
            setFormOpen(null);
          })}
        />
      )}
      {formOpen === "persona" && (
        <PersonaModal
          onClose={() => setFormOpen(null)}
          onSubmit={(payload) => runAction("persona", async () => {
            await authFetch("/personas", { method: "POST", body: JSON.stringify(payload) });
            setFormOpen(null);
          })}
        />
      )}
    </div>
  );
}

function LoginScreen({ onLogin }: { onLogin: (token: string) => void }) {
  const [email, setEmail] = React.useState("admin@dsms.local");
  const [password, setPassword] = React.useState("ChangeMe!234");
  const [mfaCode, setMfaCode] = React.useState("");
  const [error, setError] = React.useState("");

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    const response = await fetch(`${API_BASE}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, mfa_code: mfaCode || null })
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({ detail: "Login failed" }));
      setError(payload.detail);
      return;
    }
    const payload = await response.json();
    onLogin(payload.access_token);
  }

  return (
    <main className="login">
      <section className="login-panel">
        <div className="brand dark"><ShieldCheck size={30} /><span>DSMS</span></div>
        <h1>Secure operations login</h1>
        <p>Authorized access only. All sensitive actions are audited with IP and device context.</p>
        <form onSubmit={submit}>
          <label>Email<input value={email} onChange={(event) => setEmail(event.target.value)} /></label>
          <label>Password<input value={password} type="password" onChange={(event) => setPassword(event.target.value)} /></label>
          <label>MFA code<input value={mfaCode} inputMode="numeric" placeholder="Required when enabled" onChange={(event) => setMfaCode(event.target.value)} /></label>
          {error && <div className="error">{error}</div>}
          <button className="primary" type="submit"><ShieldCheck size={17} /> Sign in</button>
        </form>
      </section>
    </main>
  );
}

function CaseList(props: {
  cases: CaseRecord[];
  selectedId: string;
  search: string;
  onSearch: (value: string) => void;
  onSelect: (value: string) => void;
  onNewCase: () => void;
}) {
  return (
    <aside className="panel case-list">
      <div className="panel-head">
        <strong>Case list</strong>
        <button className="icon-button" onClick={props.onNewCase}><Plus size={17} /></button>
      </div>
      <div className="search"><Search size={16} /><input value={props.search} onChange={(event) => props.onSearch(event.target.value)} placeholder="Search cases..." /></div>
      <div className="tab-row"><button className="active">Active</button><button>Paused</button><button>Closed</button></div>
      <div className="case-rows">
        {props.cases.map((item) => (
          <button key={item.id} className={item.id === props.selectedId ? "case-row selected" : "case-row"} onClick={() => props.onSelect(item.id)}>
            <span><strong>{item.case_number}</strong><em className={statusClass(item.status)}>{item.status}</em></span>
            <small>{item.title}</small>
          </button>
        ))}
      </div>
    </aside>
  );
}

function CaseDetail({ record, persona, users, onOpenCase, onAssign }: {
  record?: CaseRecord;
  persona?: Persona;
  users: User[];
  onOpenCase: () => void;
  onAssign: (ids: string[]) => void;
}) {
  const [selectedUsers, setSelectedUsers] = React.useState<string[]>([]);
  React.useEffect(() => setSelectedUsers(record?.assigned_user_ids || []), [record?.id]);
  if (!record) return null;
  return (
    <section className="panel detail-panel">
      <div className="panel-head">
        <div>
          <strong>Case detail</strong>
          <h2>{record.case_number} <span className={statusClass(record.status)}>{record.status}</span></h2>
          <p>{record.title}</p>
        </div>
        <div className="button-row">
          <button className="secondary" onClick={onOpenCase}><Plus size={16} /> New case</button>
          <button className="icon-button"><MoreHorizontal size={18} /></button>
        </div>
      </div>
      <dl className="facts">
        <div><dt>Legal basis</dt><dd>{record.legal_basis}</dd></div>
        <div><dt>Status</dt><dd>{record.status}</dd></div>
        <div><dt>Persona</dt><dd>{persona?.alias || "Unassigned"}</dd></div>
        <div><dt>Retention</dt><dd>{record.retention_policy}</dd></div>
      </dl>
      <p className="objective">{record.objective}</p>
      <div className="assignment">
        <div>
          <strong>Assigned operators</strong>
          <span>{selectedUsers.length} users assigned</span>
        </div>
        <select multiple value={selectedUsers} onChange={(event) => setSelectedUsers(Array.from(event.currentTarget.selectedOptions).map((option) => option.value))}>
          {users.map((user) => <option value={user.id} key={user.id}>{user.display_name} · {roleLabel(user.role)}</option>)}
        </select>
        <button className="secondary" onClick={() => onAssign(selectedUsers)}><Users size={16} /> Assign</button>
      </div>
    </section>
  );
}

function PersonaPanel({ persona, onNewPersona }: { persona?: Persona; onNewPersona: () => void }) {
  if (!persona) return null;
  return (
    <section className="panel">
      <div className="panel-head">
        <strong>Persona binder</strong>
        <button className="icon-button" onClick={onNewPersona}><Plus size={17} /></button>
      </div>
      <div className="persona-title">
        <div className="avatar teal">{persona.alias.slice(0, 1)}</div>
        <div><h3>{persona.alias}</h3><span className={statusClass(persona.status)}>{persona.status}</span></div>
      </div>
      <BinderItem label="Backstory" value={persona.backstory} />
      <BinderItem label="Approved talking points" value={persona.approved_talking_points} />
      <BinderItem label="Do-not-say boundaries" value={persona.do_not_say_boundaries} />
      <BinderItem label="Escalation rules" value={persona.escalation_rules} />
    </section>
  );
}

function BinderItem({ label, value }: { label: string; value: string }) {
  return <div className="binder-item"><strong>{label}</strong><p>{value || "Not specified"}</p></div>;
}

function NotesPanel({ notes, noteBody, noteType, onBody, onType, onAdd, busy }: {
  notes: Note[];
  noteBody: string;
  noteType: string;
  onBody: (value: string) => void;
  onType: (value: string) => void;
  onAdd: () => void;
  busy: boolean;
}) {
  return (
    <section className="panel">
      <div className="panel-head"><strong>Live notes timeline</strong><FileText size={18} /></div>
      <div className="note-compose">
        <select value={noteType} onChange={(event) => onType(event.target.value)}>
          <option value="observation">Observation</option>
          <option value="decision">Decision</option>
          <option value="escalation">Escalation</option>
          <option value="supervisor_instruction">Supervisor instruction</option>
        </select>
        <input value={noteBody} onChange={(event) => onBody(event.target.value)} placeholder="Add immutable note..." />
        <button className="primary" onClick={onAdd} disabled={busy}>Add</button>
      </div>
      <div className="timeline">
        {notes.map((note) => (
          <article key={note.id} className="timeline-item">
            <span className="initials">{note.author_name.split(" ").map((part) => part[0]).join("").slice(0, 2)}</span>
            <div><header><strong>{timeOnly(note.created_at)}</strong><em>{note.note_type.replaceAll("_", " ")}</em></header><p>{note.body}</p><small>{note.author_name}</small></div>
          </article>
        ))}
      </div>
    </section>
  );
}

function AndroidPanel({ caseRecord, persona, session, busy, onStart, onStop, onDestroy, onRecord, onScreenshot }: {
  caseRecord?: CaseRecord;
  persona?: Persona;
  session?: AndroidSession;
  busy: string;
  onStart: () => void;
  onStop: () => void;
  onDestroy: () => void;
  onRecord: () => void;
  onScreenshot: () => void;
}) {
  const running = session?.status === "running";
  return (
    <section className="panel android-panel">
      <div className="panel-head"><strong>Android container session</strong><Smartphone size={18} /></div>
      <div className={running ? "session-card running" : "session-card"}>
        <AndroidScreen session={session} />
        <div>
          <h3>{running ? "Session active" : "No running session"}</h3>
          <p>{session?.provider_session_id || "Start a disposable container linked to the selected case."}</p>
          <dl>
            <div><dt>Case</dt><dd>{caseRecord?.case_number || "--"}</dd></div>
            <div><dt>Persona</dt><dd>{persona?.alias || "--"}</dd></div>
            <div><dt>Recording</dt><dd>{session?.recording ? "on" : "off"}</dd></div>
          </dl>
        </div>
      </div>
      <div className="android-actions">
        <button className="secondary" onClick={onStart} disabled={running || busy === "start"}><Play size={16} /> Start</button>
        <button className="secondary" onClick={onRecord} disabled={!session || busy === "record"}>{session?.recording ? <Square size={16} /> : <Radio size={16} />} {session?.recording ? "Stop rec" : "Record"}</button>
        <button className="secondary" onClick={onScreenshot} disabled={!session || busy === "screenshot"}><Camera size={16} /> Screenshot</button>
        <button className="secondary danger" onClick={onStop} disabled={!running || busy === "stop"}><PauseCircle size={16} /> Stop</button>
        <button className="secondary danger" onClick={onDestroy} disabled={!session || session.status === "destroyed" || busy === "destroy"}><Square size={16} /> Destroy</button>
      </div>
      <div className="webrtc-box">
        <Video size={18} /><span>Phone camera/mic permission is operator-controlled through browser WebRTC; no device fingerprint spoofing or app-check bypassing.</span>
      </div>
    </section>
  );
}

function AndroidScreen({ session }: { session?: AndroidSession }) {
  const [imageUrl, setImageUrl] = React.useState("");
  const [failed, setFailed] = React.useState(false);
  const [text, setText] = React.useState("");
  const pointerStart = React.useRef<{ x: number; y: number; at: number } | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    let objectUrl = "";
    let timer: number | undefined;

    async function load() {
      if (!session || session.status !== "running" || !session.screen_url) {
        setImageUrl("");
        setFailed(false);
        return;
      }
      try {
        const token = localStorage.getItem("dsms_token") || "";
        const path = session.screen_url.startsWith("/api/")
          ? session.screen_url.slice(4)
          : session.screen_url;
        const response = await fetch(`${API_BASE}${path}?t=${Date.now()}`, {
          headers: { Authorization: `Bearer ${token}` }
        });
        if (!response.ok) throw new Error("screen capture failed");
        const blob = await response.blob();
        const nextUrl = URL.createObjectURL(blob);
        if (cancelled) {
          URL.revokeObjectURL(nextUrl);
          return;
        }
        if (objectUrl) URL.revokeObjectURL(objectUrl);
        objectUrl = nextUrl;
        setImageUrl(nextUrl);
        setFailed(false);
      } catch {
        if (!cancelled) setFailed(true);
      }
    }

    load();
    if (session?.status === "running") {
      timer = window.setInterval(load, 2500);
    }
    return () => {
      cancelled = true;
      if (timer) window.clearInterval(timer);
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [session?.id, session?.screen_url, session?.status]);

  async function control(path: string, body: unknown) {
    if (!session) return;
    const token = localStorage.getItem("dsms_token") || "";
    await fetch(`${API_BASE}/android/sessions/${session.id}/${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify(body)
    });
  }

  function pointFromEvent(event: React.PointerEvent<HTMLElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    const x = Math.round(((event.clientX - rect.left) / rect.width) * 720);
    const y = Math.round(((event.clientY - rect.top) / rect.height) * 1280);
    return {
      x: Math.max(0, Math.min(720, x)),
      y: Math.max(0, Math.min(1280, y))
    };
  }

  async function sendText() {
    const value = text.trim();
    if (!value) return;
    await control("text", { text: value });
    setText("");
  }

  return (
    <div className="android-control">
      <div
        className={imageUrl ? "android-screen-frame" : failed ? "android-screen fallback failed" : "android-screen fallback"}
        onPointerDown={(event) => {
          if (!imageUrl) return;
          const point = pointFromEvent(event);
          pointerStart.current = { ...point, at: Date.now() };
        }}
        onPointerUp={(event) => {
          if (!imageUrl || !pointerStart.current) return;
          const end = pointFromEvent(event);
          const start = pointerStart.current;
          pointerStart.current = null;
          const distance = Math.hypot(end.x - start.x, end.y - start.y);
          if (distance > 28) {
            control("swipe", { x1: start.x, y1: start.y, x2: end.x, y2: end.y, duration_ms: Math.max(80, Date.now() - start.at) });
          } else {
            control("tap", { x: end.x, y: end.y });
          }
        }}
      >
        {imageUrl ? (
          <img className="android-screen" src={imageUrl} alt="Live Android homescreen" draggable={false} />
        ) : (
          <>
            <Smartphone size={26} />
            <span>{failed ? "Screen capture unavailable" : "Start Android to view screen"}</span>
          </>
        )}
      </div>
      {session?.status === "running" && (
        <div className="android-control-bar">
          <button className="icon-button" title="Back" onClick={() => control("key", { key: "BACK" })}><ArrowLeft size={16} /></button>
          <button className="icon-button" title="Home" onClick={() => control("key", { key: "HOME" })}><House size={16} /></button>
          <button className="icon-button" title="Recents" onClick={() => control("key", { key: "RECENTS" })}><Square size={16} /></button>
          <div className="android-text-send">
            <Keyboard size={15} />
            <input value={text} onChange={(event) => setText(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") sendText(); }} placeholder="Type into Android..." />
            <button onClick={sendText}>Send</button>
          </div>
        </div>
      )}
    </div>
  );
}

function EvidencePanel({ evidence, audit, onExport, busy }: { evidence: Evidence[]; audit: Audit[]; onExport: () => void; busy: boolean }) {
  const [tab, setTab] = React.useState<"evidence" | "audit">("evidence");
  return (
    <section className="panel evidence-panel">
      <div className="tab-row wide"><button className={tab === "evidence" ? "active" : ""} onClick={() => setTab("evidence")}>Evidence</button><button className={tab === "audit" ? "active" : ""} onClick={() => setTab("audit")}>Audit log</button></div>
      <div className="button-row export-row"><button className="secondary" onClick={onExport} disabled={busy}><FileArchive size={16} /> Export package</button></div>
      {tab === "evidence" ? (
        <table><tbody>{evidence.slice(0, 7).map((item) => <tr key={item.id}><td>{item.evidence_type.replaceAll("_", " ")}</td><td>{item.title}</td><td>{timeOnly(item.created_at)}</td></tr>)}</tbody></table>
      ) : (
        <table><tbody>{audit.slice(0, 7).map((item) => <tr key={item.id}><td>{item.action}</td><td>{item.actor_name}</td><td>{timeOnly(item.created_at)}</td></tr>)}</tbody></table>
      )}
    </section>
  );
}

function TeamPresence({ users }: { users: User[] }) {
  return (
    <section className="presence panel">
      <strong>Team presence</strong>
      <div>{users.map((user) => <span key={user.id}><em>{user.display_name.slice(0, 2).toUpperCase()}</em>{user.display_name}<small>{roleLabel(user.role)}</small></span>)}</div>
    </section>
  );
}

function PhoneMode({ caseRecord, session, notes, noteBody, onBody, onAddNote }: {
  caseRecord?: CaseRecord;
  session?: AndroidSession;
  notes: Note[];
  noteBody: string;
  onBody: (value: string) => void;
  onAddNote: () => void;
}) {
  return (
    <aside className="phone-shell">
      <div className="phone">
        <header><Menu size={17} /><strong>DSMS</strong><span className="online-dot" /></header>
        <section>
          <h3>{caseRecord?.case_number || "No case"} <span className={statusClass(caseRecord?.status || "draft")}>{caseRecord?.status || "draft"}</span></h3>
          <p>{caseRecord?.title}</p>
        </section>
        <div className="mobile-rec"><span className={session?.recording ? "rec-dot pulse" : "rec-dot"} />{session?.recording ? "Recording" : "Not recording"}</div>
        <div className="mobile-session">
          <CheckCircle2 size={18} /><strong>{session?.status === "running" ? "Session active" : "Session standby"}</strong><span>{session?.provider_session_id || "No Android session"}</span>
        </div>
        <div className="mobile-actions"><button><Monitor size={16} /> Console</button><button><Mic size={16} /> Mic</button><button><Camera size={16} /> Camera</button></div>
        <div className="mobile-notes">
          <strong>Live notes</strong>
          <div className="note-compose compact"><input value={noteBody} onChange={(event) => onBody(event.target.value)} placeholder="Add note..." /><button onClick={onAddNote}>Add</button></div>
          {notes.slice(0, 3).map((note) => <p key={note.id}><b>{timeOnly(note.created_at)}</b> {note.body}</p>)}
        </div>
        <footer><Monitor size={16} /><Briefcase size={16} /><ClipboardList size={16} /><MoreHorizontal size={16} /></footer>
      </div>
    </aside>
  );
}

function CaseModal({ personas, onClose, onSubmit }: { personas: Persona[]; onClose: () => void; onSubmit: (payload: unknown) => void }) {
  const [payload, setPayload] = React.useState({ case_number: `OP-${new Date().getFullYear()}-${Math.floor(Math.random() * 9000 + 1000)}`, title: "", legal_basis: "", objective: "", persona_id: personas[0]?.id || "", status: "draft" });
  return <Modal title="Create case" onClose={onClose} onSubmit={() => onSubmit(payload)}>
    <input placeholder="Case title" value={payload.title} onChange={(e) => setPayload({ ...payload, title: e.target.value })} />
    <input placeholder="Case number" value={payload.case_number} onChange={(e) => setPayload({ ...payload, case_number: e.target.value })} />
    <input placeholder="Legal basis" value={payload.legal_basis} onChange={(e) => setPayload({ ...payload, legal_basis: e.target.value })} />
    <textarea placeholder="Objective" value={payload.objective} onChange={(e) => setPayload({ ...payload, objective: e.target.value })} />
    <select value={payload.persona_id} onChange={(e) => setPayload({ ...payload, persona_id: e.target.value })}>{personas.map((persona) => <option value={persona.id} key={persona.id}>{persona.alias}</option>)}</select>
  </Modal>;
}

function PersonaModal({ onClose, onSubmit }: { onClose: () => void; onSubmit: (payload: unknown) => void }) {
  const [payload, setPayload] = React.useState({ alias: "", backstory: "", approved_talking_points: "", writing_style_notes: "", voice_video_behavior_notes: "", do_not_say_boundaries: "", escalation_rules: "", case_specific_notes: "" });
  const field = (key: keyof typeof payload, label: string) => <textarea placeholder={label} value={payload[key]} onChange={(e) => setPayload({ ...payload, [key]: e.target.value })} />;
  return <Modal title="Create persona binder" onClose={onClose} onSubmit={() => onSubmit(payload)}>
    <input placeholder="Alias/name" value={payload.alias} onChange={(e) => setPayload({ ...payload, alias: e.target.value })} />
    {field("backstory", "Backstory")}
    {field("approved_talking_points", "Approved talking points")}
    {field("writing_style_notes", "Writing style notes")}
    {field("voice_video_behavior_notes", "Voice/video behavior notes")}
    {field("do_not_say_boundaries", "Do-not-say boundaries")}
    {field("escalation_rules", "Escalation rules")}
    {field("case_specific_notes", "Case-specific notes")}
  </Modal>;
}

function Modal({ title, children, onClose, onSubmit }: { title: string; children: React.ReactNode; onClose: () => void; onSubmit: () => void }) {
  return (
    <div className="modal-backdrop">
      <section className="modal">
        <div className="panel-head"><strong>{title}</strong><button className="icon-button" onClick={onClose}>×</button></div>
        <div className="modal-body">{children}</div>
        <div className="button-row"><button className="secondary" onClick={onClose}>Cancel</button><button className="primary" onClick={onSubmit}>Save</button></div>
      </section>
    </div>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(<App />);
