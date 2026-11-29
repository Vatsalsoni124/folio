"use client";

import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api, download, json } from "../lib/api";
import { signOut } from "../lib/auth";
import type { Analysis, Resume, Version } from "../lib/resume";
import { JobDiscovery } from "./job-discovery";
import type { Target } from "./resume-pages";
import "../app/career.css";

const STATUSES = {
  saved: "Saved", applied: "Applied", pending_response: "Pending response", under_review: "Under review",
  shortlisted: "Shortlisted", assessment_scheduled: "Assessment scheduled", interview_scheduled: "Interview scheduled",
  interview_completed: "Interview completed", offer_received: "Offer received", rejected: "Rejected", withdrawn: "Withdrawn",
} as const;

type Status = keyof typeof STATUSES;
type Job = { id: string; title: string; company: string; description: string; source?: string; url?: string; updated_at?: string };
type Application = {
  id: string; company: string; title: string; source: string; status: Status; url?: string;
  status_source?: string; status_locked?: boolean; reference?: string; notes?: string; interview_at?: string;
  reminder_at?: string; deadline_at?: string; resume_id?: string; resume_version_id?: string; analysis_id?: string; original_score?: number | null;
  optimized_score?: number | null; updated_at?: string; created_at?: string;
};
type TimelineItem = {
  id: string; status?: Status; source?: string; created_at?: string; occurred_at?: string;
  evidence?: string[]; source_message_reference?: string; previous_status?: Status;
};
type CalendarEntry = { id: string; title: string; start: string; end?: string; source?: string; application_id?: string; status?: Status };
type Notification = { id: string; title: string; message: string; application_id?: string; read: boolean; created_at: string };
type Connection = {
  provider: string; name: string; capability: string; description: string; available: boolean; status: string; connected: boolean;
  external_url?: string; last_sync_at?: string; latest_error?: string; profile_url?: string;
};
type EmailEvent = {
  id: string; source: string; subject?: string; source_message_reference?: string; status?: Status;
  company?: string; title?: string; reference?: string; interview_at?: string; deadline_at?: string; next_steps?: string;
  evidence?: string[]; application_id?: string; candidates?: string[]; review_state: "pending" | "applied" | "dismissed";
  reason?: string; possible_statuses?: Status[]; platform?: string; received_at?: string;
};
type Profile = {
  name?: string; headline?: string; location?: string; target_roles?: string[]; skills?: string[];
  work_mode?: string; links?: string[]; notes?: string; reviewed_at?: string; locations?: string[];
};
type Navigate = (view: string) => void;
type Analyze = (job: Target) => void;

function useData<T>(path: string | null, externalRevision = 0) {
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{path: string; data: T | null; error: string} | null>(null);
  useEffect(() => {
    if (!path) return;
    let open = true;
    api<T>(path).then(
      (data) => { if (open) setResult({path, data, error: ""}); },
      (error: unknown) => { if (open) setResult({path, data: null, error: message(error)}); },
    );
    return () => { open = false; };
  }, [path, revision, externalRevision]);
  const current = result?.path === path ? result : null;
  return { data: current?.data ?? null, error: current?.error ?? "", reload: () => setRevision((n) => n + 1) };
}

function useAction() {
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState<{text: string; error?: boolean} | null>(null);
  async function run(action: () => Promise<void>, success?: string) {
    setPending(true);
    setFeedback(null);
    try {
      await action();
      if (success) setFeedback({text: success});
    } catch (error) {
      setFeedback({text: message(error), error: true});
    } finally {
      setPending(false);
    }
  }
  return { pending, feedback, run };
}

function message(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

function displayDate(value?: string) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short"}).format(date);
}

function localDateInput(value?: string) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return "";
  return new Date(date.valueOf() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

function dateValue(form: FormData, key: string) {
  const value = field(form, key);
  return value ? new Date(value).toISOString() : null;
}

function field(form: FormData, name: string) {
  return String(form.get(name) ?? "").trim();
}

function listField(form: FormData, name: string) {
  return [...new Set(field(form, name).split(/[,\n]+/).map((item) => item.trim()).filter(Boolean))];
}

function safeLink(value?: string) {
  try {
    const url = new URL(value ?? "");
    return (url.protocol === "https:" || url.protocol === "http:") && !url.username && !url.password ? url.href : undefined;
  } catch {
    return undefined;
  }
}

function nameFor(source?: string) {
  return source ? source.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase()) : "Manual";
}

function Header({title, action}: {title: string; action?: ReactNode}) {
  return <header className="career-heading"><h1>{title}</h1>{action && <div className="career-heading-action">{action}</div>}</header>;
}

function Feedback({feedback}: {feedback: ReturnType<typeof useAction>["feedback"]}) {
  return feedback && <p className={`career-feedback ${feedback.error ? "career-error" : ""}`} role={feedback.error ? "alert" : "status"}>{feedback.text}</p>;
}

function Loading({error, reload}: {error: string; reload: () => void}) {
  if (!error) return <p className="career-message muted" role="status">Opening your notebook…</p>;
  return <div className="career-message" role="alert"><p>{error}</p><button className="button secondary" onClick={reload}>Try again</button></div>;
}

function Empty({title, children, action}: {title: string; children: ReactNode; action?: ReactNode}) {
  return <div className="career-empty"><span className="career-empty-mark" aria-hidden="true">✳</span><h2>{title}</h2><p>{children}</p>{action}</div>;
}

function StatusTag({status}: {status: Status}) {
  return <span className={`career-status career-status-${status}`}>{STATUSES[status]}</span>;
}

function StatusOptions() {
  return Object.entries(STATUSES).map(([key, value]) => <option value={key} key={key}>{value}</option>);
}

function JobEditor({onSave}: {onSave: (job: Job) => void}) {
  const titleRef = useRef<HTMLHeadingElement>(null);
  const [draft, setDraft] = useState<Partial<Job>>({});
  const [importUrl, setImportUrl] = useState("");
  const action = useAction();
  const importer = useAction();
  useEffect(() => { titleRef.current?.focus(); }, []);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    void action.run(async () => {
      const job = await api<Job>("/jobs", json("POST", {title: field(data, "title"), company: field(data, "company"), description: field(data, "description"), url: field(data, "url") || undefined, source: draft.source || "manual"}));
      onSave(job);
    }, "Job added to your notebook.");
  }
  return <section className="career-sheet career-editor" aria-labelledby="job-entry-title">
    <h2 id="job-entry-title" tabIndex={-1} ref={titleRef}>Pin a job description</h2>
    <form className="career-inline-form" onSubmit={(event) => {
      event.preventDefault();
      void importer.run(async () => setDraft(await api<Omit<Job, "id">>("/jobs/import", json("POST", {url: importUrl}))), "Details imported. Review them before saving.");
    }}>
      <label className="field"><span>Supported job URL</span><input type="url" required value={importUrl} onChange={(event) => setImportUrl(event.target.value)} placeholder="https://…" /></label>
      <button className="button secondary" disabled={importer.pending}>{importer.pending ? "Importing…" : "Import URL"}</button>
    </form>
    <p className="career-helper">Import a public posting from Greenhouse or Lever, or paste the description below.</p>
    <Feedback feedback={importer.feedback} />
    <form className="career-form" onSubmit={submit} key={`${draft.url ?? "manual"}:${draft.title ?? ""}`}>
      <label className="field"><span>Role title</span><input name="title" required maxLength={180} defaultValue={draft.title} /></label>
      <label className="field"><span>Company</span><input name="company" required maxLength={180} defaultValue={draft.company} /></label>
      <label className="field career-span"><span>Job description</span><textarea name="description" required rows={7} minLength={10} maxLength={35000} defaultValue={draft.description} /></label>
      <label className="field career-span"><span>Posting link <small>Optional</small></span><input name="url" type="url" maxLength={2048} defaultValue={draft.url} /></label>
      <div className="career-actions career-span"><button className="button" disabled={action.pending}>{action.pending ? "Saving…" : "Save job"}</button></div>
    </form>
    <Feedback feedback={action.feedback} />
  </section>;
}

function Jobs({go, onAnalyze, resumeId}: {go: Navigate; onAnalyze: Analyze; resumeId?: string}) {
  const fitHeading = useRef<HTMLHeadingElement>(null);
  const jobs = useData<Job[]>("/jobs");
  const fits = useData<Analysis[]>("/analyses");
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState<Job | null>(null);
  const [showSaved, setShowSaved] = useState(false);
  const [query, setQuery] = useState("");
  const action = useAction();
  const selectedId = selected?.id;
  useEffect(() => { if (selectedId) fitHeading.current?.focus(); }, [selectedId]);
  const fit = (job: Job) => fits.data?.find((record) => record.job_description === job.description);
  const score = (job: Job) => fit(job)?.report.score;
  const visible = jobs.data?.filter((job) => `${job.title} ${job.company} ${job.source ?? ""}`.toLowerCase().includes(query.toLowerCase().trim())).sort((a, b) => (score(b) ?? -1) - (score(a) ?? -1));
  function select(job: Job) {
    setSelected(job);
    setCreating(false);
  }
  const saved = showSaved || creating || selected !== null;
  return <>
    <Header title="Jobs" action={<button className="button" onClick={() => {setCreating(!creating); setSelected(null); setShowSaved(true);}}>{creating ? "Close editor" : "Add a job"}</button>} />
    <div className="row job-tabs">
      <button className="button secondary" aria-pressed={!saved} onClick={() => {setShowSaved(false); setCreating(false); setSelected(null);}}>Discover</button>
      <button className="button secondary" aria-pressed={saved} onClick={() => setShowSaved(true)}>Saved jobs</button>
    </div>
    {!saved && <JobDiscovery key={resumeId ?? "no-resume"} resumeId={resumeId} onCompare={onAnalyze} />}
    {creating && <JobEditor onSave={(job) => { jobs.reload(); select(job); }} />}
    <Feedback feedback={action.feedback} />
    {saved && <div className="career-split">
      <section aria-label="Job matches" className="career-sheet">
        <div className="career-section-head"><h2>Collected postings</h2>{jobs.data && <span className="career-meta">{jobs.data.length} total</span>}</div>
        {jobs.data?.length ? <label className="field"><span>Find a posting</span><input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Role, company, or source" /></label> : null}
        {!jobs.data ? <Loading error={jobs.error} reload={jobs.reload} /> : null}
        {visible?.length === 0 && <Empty title={query ? "Nothing matches that search" : "No postings yet"} action={!query && !creating ? <button className="button secondary" onClick={() => setCreating(true)}>Add a job description</button> : undefined}>
          {query ? "Try a different role or company." : "Paste or import an opening you want to compare with your resume."}
        </Empty>}
        <ul className="career-lines" aria-label="Postings">{visible?.map((job) => <li key={job.id}><button className="career-list-button" aria-pressed={selected?.id === job.id} onClick={() => select(job)}>
          <span><strong>{job.title}</strong><small>{job.company} · {nameFor(job.source)}</small></span><span className="career-meta">{score(job) ?? "View fit"}</span>
        </button></li>)}</ul>
      </section>
      {selected ? <section className="career-sheet career-pinned" aria-label="Posting fit">
        <div className="career-section-head"><div><p className="eyebrow">{selected.company}</p><h2 ref={fitHeading} tabIndex={-1}>{selected.title}</h2></div>{typeof score(selected) === "number" && <span className="career-score" aria-label="Estimated compatibility" title="Estimated compatibility">{score(selected)}</span>}</div>
        <p className="career-helper">{typeof score(selected) === "number" ? "Estimated compatibility from a saved analysis." : "Run an analysis to see how a resume fits this role."}</p>
        <div className="career-actions">
          <button className="button" onClick={() => onAnalyze({title: selected.title, description: selected.description})}>Analyze a resume</button>
          <button className="button secondary" disabled={action.pending} onClick={() => void action.run(async () => {
            const record = fit(selected);
            await api("/applications", json("POST", {title: selected.title, company: selected.company, source: selected.source ?? "manual", url: selected.url || undefined, resume_id: record?.resume_id, analysis_id: record?.id, status: "saved"}));
            go("applications");
          })}>Save to applications</button>
        </div>
        {safeLink(selected.url) && <a className="career-link" href={safeLink(selected.url)} target="_blank" rel="noreferrer">Open original posting</a>}
        {!!fit(selected)?.report.matched_skills.length && <><h3>Skills with evidence</h3><ul className="career-chips">{fit(selected)?.report.matched_skills.map(({skill}) => <li key={skill}>{skill}</li>)}</ul></>}
        {!!fit(selected)?.report.missing_skills.length && <><h3>Skills to review</h3><ul className="career-chips">{fit(selected)?.report.missing_skills.map((skill) => <li key={skill}>{skill}</li>)}</ul></>}
        <h3>Job description</h3><div className="career-copy">{selected.description}</div>
        <details className="career-disclosure"><summary>Manage this posting</summary><button className="button secondary" disabled={action.pending} onClick={() => void action.run(async () => {
          await api(`/jobs/${encodeURIComponent(selected.id)}`, {method: "DELETE"});
          setSelected(null);
          jobs.reload();
        }, "Posting removed.")}>Remove posting</button></details>
      </section> : null}
    </div>}
  </>;
}

const BOARD: {title: string; statuses: Status[]}[] = [
  {title: "Saved", statuses: ["saved"]},
  {title: "Submitted", statuses: ["applied", "pending_response", "under_review"]},
  {title: "In progress", statuses: ["shortlisted", "assessment_scheduled", "interview_scheduled", "interview_completed"]},
  {title: "Offers", statuses: ["offer_received"]},
  {title: "Closed", statuses: ["rejected", "withdrawn"]},
];

function ApplicationEditor({current, onSave, onClose}: {current?: Application; onSave: (application?: Application) => void; onClose: () => void}) {
  const titleRef = useRef<HTMLHeadingElement>(null);
  const [resumeId, setResumeId] = useState(current?.resume_id ?? "");
  const [versionId, setVersionId] = useState(current?.resume_version_id ?? "");
  const [analysisId, setAnalysisId] = useState(current?.analysis_id ?? "");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const resumes = useData<Resume[]>("/resumes");
  const versions = useData<Version[]>(resumeId ? `/resumes/${encodeURIComponent(resumeId)}/versions` : null);
  const analyses = useData<Analysis[]>(resumeId && !versionId ? "/analyses" : null);
  const timeline = useData<TimelineItem[]>(current ? `/applications/${encodeURIComponent(current.id)}/timeline` : null);
  const action = useAction();
  useEffect(() => { titleRef.current?.focus(); }, []);
  const version = versions.data?.find((item) => item.id === versionId);
  const resumeChanged = (current?.resume_id ?? "") !== resumeId || (current?.resume_version_id ?? "") !== versionId || (current?.analysis_id ?? "") !== analysisId;
  const originalScore = version?.original_score ?? analyses.data?.find((item) => item.id === analysisId)?.report.score ?? (!resumeChanged ? current?.original_score : undefined);
  const optimizedScore = version?.analysis?.score ?? (!resumeChanged ? current?.optimized_score : undefined);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const status = field(form, "status") as Status;
    const locked = form.get("status_locked") === "on";
    const data = {
      title: field(form, "title"), company: field(form, "company"), source: field(form, "source") || "manual",
      status, url: field(form, "url") || null, notes: field(form, "notes"), reference: field(form, "reference") || null,
      interview_at: dateValue(form, "interview_at"), deadline_at: dateValue(form, "deadline_at"), reminder_at: dateValue(form, "reminder_at"),
      resume_id: resumeId || null, resume_version_id: versionId || null, analysis_id: analysisId || null,
      status_locked: current?.status !== status && locked === Boolean(current?.status_locked) ? undefined : locked,
    };
    void action.run(async () => {
      const path = current ? `/applications/${encodeURIComponent(current.id)}` : "/applications";
      const saved = await api<Application>(path, json(current ? "PATCH" : "POST", data));
      onSave(saved);
      timeline.reload();
    }, "Application saved.");
  }

  return <section className="career-sheet career-editor" aria-label={current ? "Application details" : "New application"}>
    <div className="career-section-head"><div>{current && <p className="eyebrow">{current.company}</p>}<h2 ref={titleRef} tabIndex={-1}>{current?.title ?? "Add an application"}</h2></div><button className="button text" onClick={onClose}>Close</button></div>
    {current && <div className="career-actions"><StatusTag status={current.status} /><span className="career-meta">Source · {nameFor(current.status_source)}</span>{safeLink(current.url) && <a className="career-link" href={safeLink(current.url)} target="_blank" rel="noreferrer">Open posting</a>}</div>}
    <form className="career-form" onSubmit={submit}>
      <label className="field"><span>Role title</span><input required name="title" maxLength={180} defaultValue={current?.title} /></label>
      <label className="field"><span>Company</span><input required name="company" maxLength={180} defaultValue={current?.company} /></label>
      <label className="field"><span>Source platform</span><input name="source" maxLength={100} defaultValue={current?.source ?? ""} placeholder="e.g. LinkedIn" /></label>
      <label className="field"><span>Status</span><select name="status" defaultValue={current?.status ?? "saved"}><StatusOptions /></select></label>
      <label className="field"><span>Posting link <small>Optional</small></span><input name="url" type="url" maxLength={2000} defaultValue={current?.url ?? ""} /></label>
      <label className="field"><span>Application reference <small>Optional</small></span><input name="reference" maxLength={150} defaultValue={current?.reference ?? ""} /></label>
      <label className="field"><span>Interview</span><input name="interview_at" type="datetime-local" defaultValue={localDateInput(current?.interview_at)} /></label>
      <label className="field"><span>Deadline</span><input name="deadline_at" type="datetime-local" defaultValue={localDateInput(current?.deadline_at)} /></label>
      <label className="field"><span>Follow-up reminder</span><input name="reminder_at" type="datetime-local" defaultValue={localDateInput(current?.reminder_at)} /></label>
      <label className="career-check"><input type="checkbox" name="status_locked" defaultChecked={current?.status_locked} /><span>Keep this status until I change it manually.</span></label>
      <label className="field"><span>Linked resume</span><select value={resumeId} onChange={(event) => {setResumeId(event.target.value); setVersionId(""); setAnalysisId("");}}>
        <option value="">No linked resume</option>{resumeId && !resumes.data && <option value={resumeId}>Current resume</option>}{resumes.data?.map((resume) => <option value={resume.id} key={resume.id}>{resume.filename}</option>)}
      </select></label>
      <label className="field"><span>Linked version</span><select value={versionId} disabled={!resumeId || !versions.data} onChange={(event) => {setVersionId(event.target.value); setAnalysisId("");}}>
        <option value="">Original upload</option>{versionId && !versions.data && <option value={versionId}>Current version</option>}{versions.data?.map((item) => <option value={item.id} key={item.id}>{item.label}</option>)}
      </select></label>
      {resumeId && !versionId && <label className="field"><span>Linked analysis <small>Optional</small></span><select value={analysisId} onChange={(event) => setAnalysisId(event.target.value)} disabled={!analyses.data}>
        <option value="">No linked analysis</option>{analysisId && !analyses.data && <option value={analysisId}>Current analysis</option>}{analyses.data?.filter((item) => item.resume_id === resumeId).map((item) => <option value={item.id} key={item.id}>{item.title} ({item.report.score})</option>)}
      </select></label>}
      {(resumes.error || versions.error || analyses.error) && <p className="career-error career-span" role="alert">{resumes.error || versions.error || analyses.error}</p>}
      {(originalScore != null || optimizedScore != null) && <p className="career-meta career-span">Estimated compatibility · Original {originalScore ?? "—"} · Optimized {optimizedScore ?? "—"}</p>}
      <label className="field career-span"><span>Interview prep and notes</span><textarea name="notes" maxLength={12000} rows={4} defaultValue={current?.notes ?? ""} placeholder="Questions to ask, details to remember…" /></label>
      <div className="career-actions career-span"><button className="button" disabled={action.pending}>{action.pending ? "Saving…" : "Save application"}</button>{current && <button type="button" className="button text" disabled={action.pending} onClick={() => setConfirmDelete(!confirmDelete)}>Remove application</button>}</div>
    </form>
    <Feedback feedback={action.feedback} />
    {current && confirmDelete && <div className="career-alert"><p>Remove this application from your notebook?</p><div className="career-actions"><button className="button" disabled={action.pending} onClick={() => void action.run(async () => {
      await api(`/applications/${encodeURIComponent(current.id)}`, {method: "DELETE"});
      onSave();
    })}>Remove application</button><button className="button secondary" onClick={() => setConfirmDelete(false)}>Keep it</button></div></div>}
    {current && <section className="career-subsection" aria-label="Application history"><h3>Application history</h3>
      {!timeline.data && <Loading error={timeline.error} reload={timeline.reload} />}
      {timeline.data?.length === 0 && <p className="muted">Changes to your application will appear here.</p>}
      <ol className="career-timeline">{timeline.data?.map((item) => <li key={item.id}>
        <div className="career-section-head"><strong>{item.status ? STATUSES[item.status] : "Application updated"}</strong><small className="career-meta">{displayDate(item.occurred_at ?? item.created_at)}</small></div>
        <p className="career-helper">{nameFor(item.source)}{item.source_message_reference && ` · ${item.source_message_reference}`}</p>
        {!!item.evidence?.length && <p className="career-copy">{item.evidence.join("\n")}</p>}
      </li>)}</ol>
    </section>}
  </section>;
}

function ApplicationCard({item, onOpen}: {item: Application; onOpen: () => void}) {
  return <button className="career-application" onClick={onOpen}>
    <span className="career-meta">{item.company}</span><strong>{item.title}</strong><StatusTag status={item.status} />
    {item.original_score != null && <span className="career-meta">Fit {item.original_score}{item.optimized_score != null && ` → ${item.optimized_score}`}</span>}
  </button>;
}

function calendarKey(date: Date) {
  return `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;
}

function Calendar({onApplication}: {onApplication: (id: string) => void}) {
  const entries = useData<CalendarEntry[]>("/calendar");
  const [month, setMonth] = useState(() => { const today = new Date(); return new Date(today.getFullYear(), today.getMonth(), 1); });
  const [selectedDay, setSelectedDay] = useState<string | null>(null);
  const days = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
  const offset = (month.getDay() + 6) % 7;
  const monthTitle = new Intl.DateTimeFormat(undefined, {month: "long", year: "numeric"}).format(month);
  const ordered = [...(entries.data ?? [])].sort((a, b) => a.start.localeCompare(b.start));
  const visible = ordered.filter((item) => {
    const start = new Date(item.start);
    return selectedDay ? calendarKey(start) === selectedDay : start.getMonth() === month.getMonth() && start.getFullYear() === month.getFullYear();
  });
  function move(distance: number) {
    setMonth(new Date(month.getFullYear(), month.getMonth() + distance, 1));
    setSelectedDay(null);
  }
  return <div className="career-split career-calendar-layout">
    <section className="career-sheet" aria-label="Interview calendar"><div className="career-section-head"><h2>{monthTitle}</h2><div className="career-actions"><button aria-label="Previous month" className="button secondary career-icon" onClick={() => move(-1)}>‹</button><button aria-label="Next month" className="button secondary career-icon" onClick={() => move(1)}>›</button></div></div>
      <div className="career-calendar">
        {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((weekday) => <span key={weekday} className="career-meta career-weekday">{weekday}</span>)}
        {Array.from({length: offset}, (_, index) => <span key={`blank-${index}`} aria-hidden="true" />)}
        {Array.from({length: days}, (_, index) => {
          const date = new Date(month.getFullYear(), month.getMonth(), index + 1);
          const key = calendarKey(date);
          const count = ordered.filter((item) => calendarKey(new Date(item.start)) === key).length;
          return <button key={key} aria-pressed={selectedDay === key} aria-current={key === calendarKey(new Date()) ? "date" : undefined} aria-label={`${index + 1} ${monthTitle}, ${count} ${count === 1 ? "event" : "events"}`} onClick={() => setSelectedDay(selectedDay === key ? null : key)}>{index + 1}{count > 0 && <span aria-hidden="true" />}</button>;
        })}
      </div>
    </section>
    <section className="career-sheet" aria-label="Calendar events"><div className="career-section-head"><h2>{selectedDay ? "Selected day" : "This month"}</h2>{selectedDay && <button className="button text" onClick={() => setSelectedDay(null)}>Show month</button>}</div>
      {!entries.data && <Loading error={entries.error} reload={entries.reload} />}
      {entries.data && visible.length === 0 && <p className="muted">No interviews, deadlines, or reminders on these dates.</p>}
      <ul className="career-lines">{visible.map((item) => <li key={item.id}><div className="career-line"><div><strong>{item.title}</strong><small>{displayDate(item.start)} · {nameFor(item.source)}</small></div>{item.application_id && <button className="button text" onClick={() => onApplication(item.application_id!)}>Open</button>}</div></li>)}</ul>
    </section>
  </div>;
}

function Applications({go}: {go: Navigate}) {
  const apps = useData<Application[]>("/applications");
  const [layout, setLayout] = useState<"board" | "list" | "calendar">("board");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [source, setSource] = useState("");
  const [editor, setEditor] = useState(() => typeof window === "undefined" ? "" : new URLSearchParams(window.location.search).get("open") ?? "");
  const selected = apps.data?.find((item) => item.id === editor);
  const filtered = apps.data?.filter((item) => (!status || status === item.status) && (!source || source === item.source?.toLowerCase()) && `${item.title} ${item.company} ${item.reference ?? ""}`.toLowerCase().includes(query.trim().toLowerCase())) ?? [];
  const sources = new Map(apps.data?.filter((item) => item.source).map((item) => [item.source.toLowerCase(), nameFor(item.source)]));
  function update(saved?: Application) {
    setEditor(saved?.id ?? "");
    apps.reload();
  }
  function closeEditor() {
    setEditor("");
    const url = new URL(window.location.href);
    if (!url.searchParams.has("open")) return;
    url.searchParams.delete("open");
    window.history.replaceState(window.history.state, "", url);
  }
  return <>
    <Header title="Applications" action={<button className="button" onClick={() => setEditor("new")}>Add application</button>} />
    {editor === "new" || selected ? <ApplicationEditor key={editor} current={selected} onSave={update} onClose={closeEditor} /> : null}
    <div className="career-toolbar">
      <div className="career-switch" role="group" aria-label="Notebook view">{(["board", "list", "calendar"] as const).map((view) => <button key={view} aria-pressed={layout === view} onClick={() => setLayout(view)}>{nameFor(view)}</button>)}</div>
      <button className="button text" onClick={() => {
        go("connections");
        window.history.replaceState(window.history.state, "", "#email-import");
      }}>Import an email</button>
    </div>
    {layout === "calendar" ? <Calendar onApplication={(id) => {setEditor(id); setLayout("list");}} /> : <>
      {!apps.data && <Loading error={apps.error} reload={apps.reload} />}
      {!!apps.data?.length && <div className="career-filters">
        <label className="field"><span>Search applications</span><input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Role, company, or reference" /></label>
        <label className="field"><span>Status</span><select value={status} onChange={(event) => setStatus(event.target.value)}><option value="">All statuses</option><StatusOptions /></select></label>
        <label className="field"><span>Source</span><select value={source} onChange={(event) => setSource(event.target.value)}><option value="">All sources</option>{[...sources].map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      </div>}
      {apps.data && !filtered.length && <Empty title={apps.data.length ? "No matching applications" : "A fresh page"} action={!apps.data.length ? <button className="button secondary" onClick={() => setEditor("new")}>Add your first application</button> : undefined}>
        {apps.data.length ? "Change the filters or try another search." : "Save a promising job or add an application you’ve already sent."}
      </Empty>}
      {!!filtered.length && (layout === "board" ? <section className="career-board" tabIndex={0} aria-label="Applications board">
        {BOARD.map((lane) => {
          const items = filtered.filter((item) => lane.statuses.includes(item.status));
          return <section key={lane.title} className="career-lane"><div className="career-section-head"><h2>{lane.title}</h2><span className="career-meta">{items.length}</span></div>
            {items.map((item) => <ApplicationCard key={item.id} item={item} onOpen={() => setEditor(item.id)} />)}{!items.length && <p className="career-helper">No applications</p>}
          </section>;
        })}
      </section> : <section className="career-sheet" aria-label="Application list"><ul className="career-lines">{filtered.map((item) => <li key={item.id}>
        <button className="career-list-button" aria-pressed={editor === item.id} onClick={() => setEditor(item.id)}><span><strong>{item.title}</strong><small>{item.company} · {nameFor(item.source)}</small></span><StatusTag status={item.status} /></button>
      </li>)}</ul></section>)}
    </>}
  </>;
}

function EmailReview({item, apps, onChange}: {item: EmailEvent; apps: Application[]; onChange: () => void}) {
  const action = useAction();
  const [decision, setDecision] = useState(item.candidates?.length ? "attach" : "create");
  const candidates = new Set(item.candidates ?? []);
  const ordered = [...apps].sort((a, b) => Number(candidates.has(b.id)) - Number(candidates.has(a.id)));
  const possibleStatuses = item.possible_statuses ?? (item.status ? [item.status] : []);
  const chosenStatus = (form: FormData) => field(form, "status") || (form.get("apply_status") === "on" ? item.status : undefined);
  return <details className="career-event" open={item.review_state === "pending" ? true : undefined}>
    <summary><span>{item.subject ?? "Imported application email"}</span><span className="career-status">{item.review_state === "pending" ? "Needs review" : nameFor(item.review_state)}</span></summary>
    <div className="career-event-content">
      <div className="career-actions">{item.status && <StatusTag status={item.status} />}<span className="career-meta">{nameFor(item.source)}{item.platform && ` · ${item.platform}`}{item.source_message_reference && ` · ${item.source_message_reference}`}</span></div>
      {item.received_at && <p className="career-helper">Received {displayDate(item.received_at)}</p>}
      {(item.company || item.title) && <p><strong>{[item.title, item.company].filter(Boolean).join(" · ")}</strong></p>}
      {item.reference && <p>Reference {item.reference}</p>}
      {item.interview_at && <p>Interview {displayDate(item.interview_at)}</p>}
      {item.deadline_at && <p>Deadline {displayDate(item.deadline_at)}</p>}
      {item.next_steps && <p className="career-copy">{item.next_steps}</p>}
      {!!item.evidence?.length && <blockquote>{item.evidence.join("\n")}</blockquote>}
      {item.reason && <p className="career-helper">{item.reason}</p>}
      {item.review_state === "pending" && <form className="career-form" onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        void action.run(async () => {
          const status = chosenStatus(form);
          await api(`/email-events/${encodeURIComponent(item.id)}/resolve`, json("POST", {
            action: decision, application_id: field(form, "application_id") || undefined,
            company: field(form, "company") || undefined, title: field(form, "title") || undefined,
            status, apply_status: Boolean(status),
          }));
          onChange();
        }, "Review saved.");
      }}>
        <label className="field"><span>How to file this update</span><select value={decision} onChange={(event) => setDecision(event.target.value)}>
          <option value="create">Create application</option><option value="attach" disabled={!ordered.length}>Attach to an application</option><option value="dismiss">Dismiss</option>
        </select></label>
        {decision === "attach" && <><label className="field"><span>Application</span><select required name="application_id" defaultValue={item.candidates?.length === 1 ? item.candidates[0] : ""}>
          <option value="">Select application</option>{ordered.map((app) => <option key={app.id} value={app.id}>{app.title} · {app.company}{candidates.has(app.id) ? " (possible match)" : ""}</option>)}
        </select></label></>}
        {decision === "create" && <><label className="field"><span>Company</span><input name="company" defaultValue={item.company} required maxLength={180} /></label><label className="field"><span>Role title</span><input name="title" defaultValue={item.title} required maxLength={180} /></label></>}
        {decision !== "dismiss" && possibleStatuses.length > 1 && <label className="field career-span"><span>Status decision</span><select name="status"><option value="">File without a status change</option>{possibleStatuses.map((value) => <option key={value} value={value}>{STATUSES[value]}</option>)}</select></label>}
        {decision !== "dismiss" && possibleStatuses.length === 1 && item.status && <label className="career-check career-span"><input key={decision} type="checkbox" name="apply_status" defaultChecked={decision === "create"} /><span>Apply the email’s status to this application.</span></label>}
        <div className="career-actions career-span"><button className="button" disabled={action.pending}>{action.pending ? "Filing…" : "Confirm update"}</button></div>
      </form>}
      <Feedback feedback={action.feedback} />
    </div>
  </details>;
}

function EmailImport({revision}: {revision: number}) {
  const section = useRef<HTMLElement>(null);
  const apiRevision = useData<EmailEvent[]>("/email-events", revision);
  const apps = useData<Application[]>("/applications");
  const [content, setContent] = useState("");
  const action = useAction();
  useEffect(() => {
    if (window.location.hash === "#email-import") section.current?.focus();
  }, []);
  function reload() { apiRevision.reload(); apps.reload(); }
  return <section id="email-import" ref={section} tabIndex={-1} className="career-sheet" aria-label="Manual email import">
    <div className="career-section-head"><div><p className="eyebrow">Manual import</p><h2>File a recruitment email</h2></div><span className="hand">Keep the paper trail.</span></div>
    <form onSubmit={(event) => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      void action.run(async () => {
        await api<EmailEvent>("/email-events", json("POST", {content, consent: form.get("consent") === "on", timezone: Intl.DateTimeFormat().resolvedOptions().timeZone}));
        setContent("");
        reload();
      }, "Email filed. Check the review queue for any decisions.");
    }} className="career-form">
      <label className="field career-span"><span>Email text</span><textarea required value={content} onChange={(event) => setContent(event.target.value)} rows={6} minLength={12} maxLength={150000} placeholder="Paste the subject and message here." /></label>
      <label className="field career-span"><span>Load an .eml file <small>Optional</small></span><input type="file" accept=".eml,message/rfc822" onChange={(event) => {
        const file = event.currentTarget.files?.[0];
        if (!file) return;
        void action.run(async () => {
          if (file.size > 150000) throw new Error("This file is too large. Paste the relevant text directly.");
          setContent(await file.text());
        });
      }} /></label>
      <label className="career-check career-span"><input type="checkbox" name="consent" required /><span>I consent to Folio processing this email to identify application updates.</span></label>
      <div className="career-actions career-span"><button className="button" disabled={action.pending}>{action.pending ? "Processing…" : "Import email"}</button></div>
    </form>
    <Feedback feedback={action.feedback} />
    <section className="career-subsection" aria-label="Imported updates"><h3>Review queue and history</h3>
      {!apiRevision.data && <Loading error={apiRevision.error} reload={apiRevision.reload} />}
      {apiRevision.data?.length === 0 && <p className="muted">Imported emails and their review status will appear here.</p>}
      {apiRevision.data?.map((item) => <EmailReview key={item.id} item={item} apps={apps.data ?? []} onChange={reload} />)}
    </section>
  </section>;
}

function ConnectionCard({item, onChange}: {item: Connection; onChange: (synced?: boolean) => void}) {
  const [consent, setConsent] = useState(false);
  const action = useAction();
  const path = `/connections/${encodeURIComponent(item.provider)}`;
  const reconnect = item.status === "reconnect";
  const profileLink = safeLink(item.profile_url);
  const portal = item.provider === "employer_portals";
  const statusLabel = {available: "Available", unconfigured: "Setup required", external: "Link available", connected: "Connected", reconnect: "Reconnect needed", error: "Sync error", linked: "Link saved"}[item.status] ?? nameFor(item.status);
  return <li className="career-connection">
    <div className="career-section-head"><div><h3>{item.name}</h3><p className="career-meta">{item.capability === "external" ? "Profile or portal link" : `${nameFor(item.capability)} sync`}</p></div><span className="career-status">{statusLabel}</span></div>
    <p>{item.description}</p>
    {item.last_sync_at && <p className="career-helper">Last synced {displayDate(item.last_sync_at)}</p>}
    {item.latest_error && <p className="career-error">{item.latest_error}</p>}
    {item.connected && <div className="career-actions">
      {item.available && !reconnect && <button className="button secondary" disabled={action.pending} onClick={() => void action.run(async () => {
        try { await api(`${path}/sync`, json("POST", {})); }
        finally { onChange(true); }
      }, "Sync completed.")}>Sync now</button>}
      <button className="button text" disabled={action.pending} onClick={() => void action.run(async () => {await api(path, {method: "DELETE"}); onChange();}, "Disconnected.")}>Disconnect</button>
    </div>}
    {(!item.connected || reconnect) && item.available && <form onSubmit={(event) => {
      event.preventDefault();
      void action.run(async () => {
        const result = await api<{authorization_url: string}>(`${path}/start`, json("POST", {consent}));
        const url = safeLink(result.authorization_url);
        if (!url || !url.startsWith("https://")) throw new Error("The provider returned an invalid consent URL.");
        window.location.assign(url);
      });
    }}>
      <label className="career-check"><input type="checkbox" required checked={consent} onChange={(event) => setConsent(event.target.checked)} /><span>I agree to grant Folio the {item.name} access described above.</span></label>
      <button className="button secondary" disabled={action.pending}>{reconnect ? "Reconnect" : "Connect"} {item.name}</button>
    </form>}
    {item.capability === "external" && <form key={profileLink || "empty"} onSubmit={(event) => {
      event.preventDefault();
      const url = field(new FormData(event.currentTarget), "url");
      void action.run(async () => {await api(`${path}/link`, json("PATCH", {url})); onChange();}, "Link saved.");
    }}>
      <label className="field career-profile-link"><span>{portal ? "Employer portal URL" : `${item.name} profile URL`}</span><input type="url" name="url" required defaultValue={profileLink} maxLength={2000} /></label>
      <div className="career-actions"><button className="button secondary" disabled={action.pending}>Save link</button>{profileLink && <><a className="career-link" href={profileLink} target="_blank" rel="noreferrer">Open saved link</a><button type="button" className="button text" disabled={action.pending} onClick={() => void action.run(async () => {await api(path, {method: "DELETE"}); onChange();}, "Link removed.")}>Remove link</button></>}</div>
    </form>}
    {safeLink(item.external_url) && <a className="career-link" href={safeLink(item.external_url)} target="_blank" rel="noreferrer">{item.capability === "external" ? `Open ${item.name}` : "Manage provider consent"}</a>}
    <Feedback feedback={action.feedback} />
  </li>;
}

const OAUTH_PROVIDERS = new Set(["gmail", "outlook", "google_calendar", "microsoft_calendar"]);

function Connections() {
  const [syncRevision, setSyncRevision] = useState(0);
  const [callback, setCallback] = useState<{text: string; error?: boolean} | null>(null);
  const [callbackVersion, refreshConnections] = useState(0);
  const data = useData<Connection[]>("/connections", callbackVersion);
  useEffect(() => {
    const url = new URL(window.location.href);
    const state = url.searchParams.get("state") ?? "";
    const code = url.searchParams.get("code") ?? "";
    const provider = state.split(".")[0];
    const denied = url.searchParams.has("error");
    if ((!code && !denied) || !OAUTH_PROVIDERS.has(provider)) return;
    for (const param of ["state", "code", "error", "error_description", "scope", "authuser", "prompt", "session_state"]) url.searchParams.delete(param);
    window.history.replaceState(window.history.state, "", url);
    const result = denied ? Promise.reject(new Error("Connection consent was declined.")) : api(`/connections/${provider}/complete`, json("POST", {code, state}));
    result.then(() => {
      setCallback({text: `${nameFor(provider)} connected.`});
      refreshConnections((value) => value + 1);
    }, (error: unknown) => setCallback({text: message(error), error: true}));
  }, []);
  return <>
    <Header title="Connected accounts" action={<a className="button secondary" href="#email-import">Import an email</a>} />
    <Feedback feedback={callback} />
    <div className="career-split career-connections-layout">
      <section className="career-sheet" aria-label="Available connections">
        <h2>Services</h2>
        <p className="career-helper">Mail and calendar access require their own consent. Profile links open the original service.</p>
        {!data.data && <Loading error={data.error} reload={data.reload} />}
        <ul className="career-lines">{data.data?.map((item) => <ConnectionCard key={item.provider} item={item} onChange={(synced) => {
          data.reload();
          if (synced) setSyncRevision((revision) => revision + 1);
        }} />)}</ul>
      </section>
      <EmailImport revision={syncRevision} />
    </div>
  </>;
}

function ProfileEditor({profile, onSaved}: {profile: Profile; onSaved: () => void}) {
  const action = useAction();
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const links = listField(form, "links");
    void action.run(async () => {
      if (links.some((url) => !safeLink(url))) throw new Error("Enter a full web address for each profile link.");
      await api("/profile", json("PUT", {
        ...profile, name: field(form, "name"), headline: field(form, "headline"), location: field(form, "location"),
        target_roles: listField(form, "target_roles"), skills: listField(form, "skills"), work_mode: field(form, "work_mode"),
        locations: listField(form, "locations"), links, notes: field(form, "notes"),
        reviewed_at: form.get("reviewed") === "on" ? new Date().toISOString() : null,
      }));
      onSaved();
    }, "Profile and preferences saved.");
  }
  return <form className="career-sheet career-form" onSubmit={submit} aria-label="Career profile">
    <div className="career-section-head career-span"><div><p className="eyebrow">Your details</p><h2>Career profile</h2></div>{profile.reviewed_at && <span className="career-status">Reviewed by you</span>}</div>
    <label className="field"><span>Name</span><input name="name" autoComplete="name" maxLength={160} defaultValue={profile.name} /></label>
    <label className="field"><span>Professional headline</span><input name="headline" maxLength={180} defaultValue={profile.headline} /></label>
    <label className="field"><span>Current location</span><input name="location" autoComplete="address-level2" maxLength={180} defaultValue={profile.location} /></label>
    <label className="field"><span>Skills <small>Comma separated</small></span><input name="skills" maxLength={2000} defaultValue={profile.skills?.join(", ")} /></label>
    <label className="field career-span"><span>Profile and portfolio links <small>One per line</small></span><textarea name="links" rows={3} maxLength={4000} defaultValue={profile.links?.join("\n")} /></label>
    <label className="career-check career-span"><input type="checkbox" name="reviewed" defaultChecked={Boolean(profile.reviewed_at)} /><span>I’ve reviewed these details and can verify they describe my experience.</span></label>
    <div className="career-span career-subsection"><h2>Job preferences</h2></div>
    <label className="field"><span>Target roles <small>Comma separated</small></span><input name="target_roles" maxLength={1200} defaultValue={profile.target_roles?.join(", ")} /></label>
    <label className="field"><span>Preferred locations <small>Comma separated</small></span><input name="locations" maxLength={1200} defaultValue={profile.locations?.join(", ")} /></label>
    <label className="field"><span>Work arrangement</span><select name="work_mode" defaultValue={profile.work_mode ?? ""}><option value="">Any arrangement</option><option value="remote">Remote</option><option value="hybrid">Hybrid</option><option value="onsite">On-site</option></select></label>
    <label className="field career-span"><span>Private career notes</span><textarea name="notes" rows={5} maxLength={12000} defaultValue={profile.notes} placeholder="What matters in your next role?" /></label>
    <div className="career-actions career-span"><button className="button" disabled={action.pending}>{action.pending ? "Saving…" : "Save profile"}</button></div>
    <div className="career-span"><Feedback feedback={action.feedback} /></div>
  </form>;
}

function Settings({go}: {go: Navigate}) {
  const profile = useData<Profile>("/profile");
  const [deleting, setDeleting] = useState(false);
  const action = useAction();
  return <>
    <Header title="Profile & preferences" />
    <div className="career-split career-settings-layout">
      {profile.data ? <ProfileEditor profile={profile.data} onSaved={profile.reload} /> : <Loading error={profile.error} reload={profile.reload} />}
      <aside className="career-stack">
        <section className="career-sheet"><h2>Connected accounts</h2><p>Manage mailbox consent, calendar sync, and job platform links.</p><button className="button secondary" onClick={() => go("connections")}>Manage connections</button></section>
        <section className="career-sheet"><h2>Account data</h2><p>Download your account records as a JSON file.</p>
          <button className="button secondary" disabled={action.pending} onClick={() => void action.run(() => download("/account/export", "folio-account-export.json"), "Account data downloaded.")}>Export data</button>
          <div className="career-subsection"><button className="button text" onClick={() => setDeleting(!deleting)}>Delete account</button></div>
          {deleting && <form className="career-delete" onSubmit={(event) => {
            event.preventDefault();
            const value = field(new FormData(event.currentTarget), "confirm");
            void action.run(async () => {
              if (value !== "DELETE") throw new Error("Type DELETE to confirm permanent deletion.");
              await api("/account?confirm=delete", {method: "DELETE"});
              await signOut();
            });
          }}><p>This permanently deletes your account and its stored records.</p><label className="field"><span>Type DELETE to confirm</span><input name="confirm" required autoComplete="off" /></label><div className="career-actions"><button className="button" disabled={action.pending}>Permanently delete account</button><button type="button" className="button secondary" onClick={() => setDeleting(false)}>Cancel</button></div></form>}
          <Feedback feedback={action.feedback} />
        </section>
      </aside>
    </div>
  </>;
}

function Notifications({onApplication}: {onApplication: (id: string) => void}) {
  const items = useData<Notification[]>("/notifications");
  const action = useAction();
  return <>
    <Header title="Notifications" />
    <section className="career-sheet" aria-label="Notifications">
      <div className="career-section-head"><h2>Inbox</h2><span className="career-meta">{items.data?.filter((item) => !item.read).length ?? "—"} unread</span></div>
      <Feedback feedback={action.feedback} />
      {!items.data && <Loading error={items.error} reload={items.reload} />}
      {items.data?.length === 0 && <Empty title="All caught up">Updates will appear here as you track applications and schedule reminders.</Empty>}
      <ul className="career-lines">{items.data?.map((item) => <li className="career-line career-inbox-line" key={item.id}>
        <div><strong>{item.title}</strong>{!item.read && <span className="career-unread" aria-label="Unread" />}<p>{item.message}</p><small>{displayDate(item.created_at)}</small></div>
        <div className="career-actions">{item.application_id && <button className="button text" onClick={() => onApplication(item.application_id!)}>Open application</button>}
          <button className="button secondary" disabled={action.pending} onClick={() => void action.run(async () => {
            await api(`/notifications/${encodeURIComponent(item.id)}`, json("PATCH", {read: !item.read}));
            items.reload();
          })}>{item.read ? "Mark unread" : "Mark read"}</button>
        </div>
      </li>)}</ul>
    </section>
  </>;
}

function Tools({go}: {go: Navigate}) {
  const reports = useData<Analysis[]>("/analyses");
  const profile = useData<Profile>("/profile");
  const applications = useData<Application[]>("/applications");
  const [reportId, setReportId] = useState("");
  const [questions, setQuestions] = useState<string[]>([]);
  const report = reports.data?.find((item) => item.id === reportId) ?? reports.data?.[0];
  const gaps = [...new Set(report?.report.missing_skills ?? [])];
  const roles = profile.data?.target_roles ?? [];
  const total = applications.data?.length ?? null;
  const today = calendarKey(new Date());
  const updated = applications.data?.filter((item) => item.updated_at && calendarKey(new Date(item.updated_at)) === today).length;
  const interviews = applications.data?.filter((item) => item.interview_at && new Date(item.interview_at) >= new Date()).length;
  const offers = applications.data?.filter((item) => item.status === "offer_received").length;
  function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const target = field(form, "target");
    const skill = field(form, "skill");
    const prompts = [
      `Which past project best shows how you would approach the ${target} role? What did you own, and what outcome can you substantiate?`,
      `How would you prioritize your first week as a ${target}? What would you ask the team before making a decision?`,
      "Walk me through a meaningful setback. What feedback did you receive, and what changed in your next attempt?",
    ];
    if (skill) prompts.push(`Tell me about a situation where you used ${skill}. What alternatives did you consider, and what would you do differently?`);
    if (gaps[0]) prompts.push(`If a task required ${gaps[0]}, how would you get up to speed and show what you had learned?`);
    setQuestions(prompts);
  }
  return <>
    <Header title="Career tools" />
    <section aria-label="Application activity" className="career-stats">{[["Tracked applications", total], ["Updated today", updated], ["Upcoming interviews", interviews], ["Offers received", offers]].map(([label, value]) => <div key={label}><span>{value ?? "—"}</span><p>{label}</p></div>)}</section>
    {applications.error && <Loading error={applications.error} reload={applications.reload} />}
    <div className="career-split">
      <section className="career-sheet"><h2>Skill development roadmap</h2><p>Turn gaps from a saved resume analysis into evidence you can build.</p>
        {!reports.data && <Loading error={reports.error} reload={reports.reload} />}
        {reports.data?.length === 0 && <button className="button secondary" onClick={() => go("upload")}>Analyze a resume</button>}
        {!!reports.data?.length && <label className="field"><span>Target analysis</span><select value={report?.id ?? ""} onChange={(event) => setReportId(event.target.value)}>{reports.data.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}</select></label>}
        {report && gaps.length === 0 && <p className="career-helper">This report found no specific skill gaps to turn into a roadmap.</p>}
        <ol className="career-roadmap">{gaps.map((skill) => <li key={skill}><h3>{skill}</h3><p>Find an introductory resource, complete a small task using {skill}, and record what you made and how you evaluated it.</p></li>)}</ol>
      </section>
      <section className="career-sheet career-pinned"><h2>Interview question generator</h2><p>Practice with questions grounded in your target role and real experience.</p>
        {profile.error && <p className="career-helper">Profile suggestions are unavailable. You can enter your own.</p>}
        <form className="career-form" onSubmit={generate}>
          <label className="field career-span"><span>Target role</span><input name="target" list="career-roles" defaultValue={report?.title ?? roles[0]} key={report?.id ?? roles[0] ?? "role"} required maxLength={160} /><datalist id="career-roles">{roles.map((role) => <option key={role} value={role} />)}</datalist></label>
          <label className="field career-span"><span>Skill to discuss <small>Optional</small></span><input name="skill" list="career-skills" maxLength={160} /><datalist id="career-skills">{(profile.data?.skills ?? []).map((skill) => <option key={skill} value={skill} />)}</datalist></label>
          <div className="career-actions career-span"><button className="button">Generate questions</button></div>
        </form>
        {questions.length > 0 && <ol className="career-roadmap" aria-label="Practice questions">{questions.map((question) => <li key={question}>{question}</li>)}</ol>}
      </section>
    </div>
  </>;
}

export function Career({view, go, onAnalyze, resumeId}: {view: string; go: Navigate; onAnalyze: Analyze; resumeId?: string}) {
  function openApplication(id: string) {
    go("applications");
    const url = new URL(window.location.href);
    url.searchParams.set("open", id);
    window.history.replaceState(window.history.state, "", url);
  }
  const content: Record<string, ReactNode> = {
    jobs: <Jobs go={go} onAnalyze={onAnalyze} resumeId={resumeId} />,
    applications: <Applications go={go} />,
    settings: <Settings go={go} />,
    connections: <Connections />,
    notifications: <Notifications onApplication={openApplication} />,
    tools: <Tools go={go} />,
  };
  return <div className="career">{content[view]}</div>;
}
