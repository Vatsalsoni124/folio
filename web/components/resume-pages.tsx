"use client";

import Image from "next/image";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { BookOpen, Download, FileText, FileUp, LayoutList, Plus, ScanLine, Undo2, Redo2, X } from "lucide-react";
import { api, documentPreview, download, json } from "@/lib/api";
import { targetSchema, validateFile, type Analysis, type Change, type Report, type Resume, type Revision, type Version } from "@/lib/resume";
import { Button } from "./button";
import { JobDiscovery } from "./job-discovery";

export type Target = { title: string; description: string; resumeId?: string };
type Format = "docx" | "pdf";

function errorText(problem: unknown) {
  return problem instanceof Error ? problem.message : "Something went wrong. Try again.";
}

export function PageHeading({ title, description }: {
  title: string; description?: string;
}) {
  return <header className="page-heading">
    <div><h1>{title}</h1>
      {description && <p className="lede">{description}</p>}</div>
  </header>;
}

export function UploadPage({ resumes, target, onResults, go }: {
  resumes: Resume[]; target?: Target; onResults: (items: Analysis[]) => void; go: (view: string) => void;
}) {
  const picker = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [saved, setSaved] = useState(target?.resumeId ?? "");
  const [targetOpen, setTargetOpen] = useState(Boolean(target));
  const [targets, setTargets] = useState<Target[]>([target ?? { title: "", description: "" }]);
  const [url, setUrl] = useState("");
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState<"resume" | "target" | null>(null);
  const [working, setWorking] = useState("");
  const [error, setError] = useState<{ area: "resume" | "target"; message: string } | null>(null);
  const [validate, setValidate] = useState<string | null>(null);

  function choose(selected?: File) {
    if (!selected) return;
    const issue = validateFile(selected);
    setValidate(issue);
    setError(null);
    setFile(issue ? null : selected);
    if (!issue) setSaved("");
  }

  function edit(index: number, patch: Partial<Target>) {
    setTargets((current) => current.map((item, position) => position === index ? { ...item, ...patch } : item));
  }

  async function importPosting() {
    setError(null);
    setWorking("Importing");
    try {
      const imported = await api<Target>("/jobs/import", json("POST", { url }));
      edit(0, { title: imported.title, description: imported.description });
    } catch (problem) { setError({ area: "target", message: errorText(problem) }); }
    finally { setWorking(""); }
  }

  async function analyze(area: "resume" | "target") {
    setError(null);
    if (!saved && !file) { setError({ area, message: "Choose a resume first." }); return; }
    const input = area === "target"
      ? targets.filter((item) => item.description.trim())
      : [{ title: "", description: "" }];
    if (!input.length) {
      setError({ area, message: "Add a job description to compare." });
      return;
    }
    const checked = input.map((item) => targetSchema.safeParse({ title: item.title, job_description: item.description }));
    const invalid = checked.find((item) => !item.success);
    if (invalid && !invalid.success) { setError({ area, message: invalid.error.issues[0].message }); return; }
    setBusy(area);
    const results: Analysis[] = [];
    try {
      let resumeId = saved;
      if (file) {
        const form = new FormData();
        form.append("file", file);
        const uploaded = await api<Resume>("/resumes", { method: "POST", body: form });
        resumeId = uploaded.id;
        setSaved(resumeId);
        setFile(null);
      }
      const valid = checked.flatMap((item) => item.success ? [item.data] : []);
      for (const item of valid) {
        const result = await api<Analysis>("/analyses", json("POST", { resume_id: resumeId, ...item }));
        results.push(result);
      }
      onResults(results);
    } catch (problem) { setError({ area, message: errorText(problem) }); }
    finally { setBusy(null); }
  }

  return <>
    <PageHeading title="Analyze your resume" />
    <div className="upload-spread">
      <section className="paper sheet stack">
        <h2>Your resume</h2>
        <div className={dragging ? "dropzone dragging" : "dropzone"} onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }} onDragLeave={() => setDragging(false)} onDrop={(event) => {
          event.preventDefault(); setDragging(false); choose(event.dataTransfer.files[0]);
        }}>
          <FileUp size={32} strokeWidth={1.3} aria-hidden />
          <strong>{file ? file.name : "Drop your resume here"}</strong>
          <span className="muted">PDF or DOCX, up to 8 MB</span>
          <input ref={picker} type="file" accept=".pdf,.docx" aria-label="Resume file" className="sr-only"
            onChange={(event) => { choose(event.target.files?.[0]); event.target.value = ""; }} tabIndex={-1} />
          <Button variant="secondary" onClick={() => picker.current?.click()}>{file ? "Choose a different file" : "Browse files"}</Button>
        </div>
        {validate && <p className="notice error" role="alert">{validate}</p>}
        {resumes.length > 0 && <label className="field">Choose from your library
          <select disabled={!!busy} value={saved} onChange={(event) => { setSaved(event.target.value); setFile(null); setValidate(null); setError(null); }}>
            <option value="">Select a resume</option>
            {resumes.map((resume) => <option key={resume.id} value={resume.id}>{resume.filename}</option>)}
          </select>
        </label>}
        {error?.area === "resume" && <p className="notice error" role="alert">{error.message}</p>}
        <div className="row upload-actions">
          <Button disabled={!!busy} onClick={() => void analyze("resume")}>{busy === "resume" ? "Analyzing…" : "Analyze resume"}</Button>
          <Button variant="text" disabled={!!busy} onClick={() => go("builder")}>Build a resume</Button>
        </div>
      </section>
      <section className="paper sheet stack target-sheet">
        <div className="row"><h2>Target role</h2><span className="inline-note">Optional</span></div>
        {!targetOpen && <Button variant="secondary" onClick={() => setTargetOpen(true)}>Add a job description</Button>}
        {targetOpen && <form className="stack" onSubmit={(event) => { event.preventDefault(); void analyze("target"); }}>
        <label className="field">Greenhouse or Lever URL
          <div className="inline-field"><input value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://…" />
            <Button variant="secondary" disabled={!url.trim() || !!working || !!busy} onClick={() => void importPosting()}>{working || "Import"}</Button></div>
        </label>
        {targets.map((item, index) => <fieldset key={index} className="stack target-fields">
          {index > 0 && <legend>Target role {index + 1}</legend>}
          <label className="field">Role title<input value={item.title} maxLength={180} onChange={(event) => edit(index, { title: event.target.value })} placeholder="e.g. Product Designer" /></label>
          <label className="field">Job description<textarea value={item.description} maxLength={35000} onChange={(event) => edit(index, { description: event.target.value })} rows={index ? 4 : 7} placeholder="Paste the responsibilities and requirements…" /></label>
          {index > 0 && <Button variant="text" onClick={() => setTargets((old) => old.filter((_, position) => position !== index))}><X size={14} /> Remove role</Button>}
        </fieldset>)}
        {targets.length < 3 && <Button variant="text" onClick={() => setTargets((old) => [...old, { title: "", description: "" }])}><Plus size={16} /> Compare another role</Button>}
        {error?.area === "target" && <p className="notice error" role="alert">{error.message}</p>}
        <Button type="submit" disabled={!!busy || !!working}>{busy === "target" ? "Comparing…" : "Compare with target role"}</Button>
        </form>}
      </section>
    </div>
  </>;
}

function Score({ report }: { report: Report }) {
  return <section className="paper score-paper">
    <h2>{report.label}</h2>
    <div className="score-figure">
      <div className="score-ring">
        <Image src="/figma/ReadinessScoreRing.svg" alt="" width={160} height={160} unoptimized />
        <div className="score-number">{report.score}<small>/ 100</small></div>
      </div>
    </div>
  </section>;
}

function Factors({ report, detailed = false }: { report: Report; detailed?: boolean }) {
  return <section className="paper sheet factors">
    <h2>Score breakdown</h2>
    <div>{report.categories.filter((category) => detailed || category.score !== null).map((category) => <div className="factor" key={category.id}>
      <div className="factor-row">
        <span>{category.label}</span>
        <span className="meter" aria-hidden="true"><i className={(category.score ?? 0) >= 75 ? "strong" : ""} style={{ width: `${category.score ?? 0}%` }} /></span>
        <strong>{category.score ?? "N/A"}</strong>
      </div>
      {detailed && <div className="factor-evidence"><span className="mono">{category.weight}% base weight</span>
        {category.evidence.length > 0 && <ul>{category.evidence.map((item, index) => <li key={index}>{item}</li>)}</ul>}</div>}
    </div>)}</div>
  </section>;
}

function ReportMascot() {
  const layers = [
    ["sheet", "ResumeSheet"], ["face", "HappyFace"], ["glass", "MagnifyingGlass"],
    ["left", "LeftStar"], ["right", "RightStar"], ["pen", "PenFlourishes"],
  ];
  return <div className="report-mascot" aria-hidden="true">
    {layers.map(([position, asset]) =>
      // eslint-disable-next-line @next/next/no-img-element -- SVG layers use their fractional intrinsic dimensions.
      <img key={asset} className={`mascot-${position}`} src={`/figma/${asset}.svg`} alt="" />)}
  </div>;
}

export function ReportPage({ active, resume, analyses, detailed, choose, go }: {
  active?: Analysis; resume?: Resume; analyses: Analysis[]; detailed: boolean; choose: (id: string) => void; go: (view: string) => void;
}) {
  const [xray, setXray] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(detailed);
  const showDetailed = detailed || detailsOpen;
  if (!active) return <div className="stack">
    <PageHeading title="Resume analyses" />
    <Button onClick={() => go("upload")}>Analyze a resume</Button>
  </div>;
  const { report } = active;
  const sameResume = analyses.filter((item) => item.resume_id === active.resume_id);
  const targets = sameResume.filter((item) => item.job_description).slice(0, 3);
  return <>
    <PageHeading title="Resume analysis"
      description={[resume?.filename, active.title].filter(Boolean).join(" · ")} />
    {sameResume.length > 1 && <label className="field report-select">Compare saved results
      <select value={active.id} onChange={(event) => choose(event.target.value)}>
        {sameResume.map((item) => <option key={item.id} value={item.id}>{item.title || "Resume analysis"} · {item.report.score}/100 · {new Date(item.created_at).toLocaleDateString()}</option>)}
      </select>
    </label>}
    <div className="score-spread">
      <div className="report-columns">
        <Score report={report} />
        <Factors report={report} detailed={showDetailed} />
        <section className="paper next-edit stack">
          <div className="row justify-between"><h2>Next steps</h2>{!detailed && <ReportMascot />}</div>
          {(report.feedback.length ? report.feedback : ["Your resume has a clear structure."]).slice(0, showDetailed ? 10 : 2)
            .map((item) => <p key={item}>{item}</p>)}
          <div className="row">
            {active.job_description && <Button onClick={() => go("studio")}>Open revision studio</Button>}
            {!showDetailed && <Button variant="secondary" onClick={() => setDetailsOpen(true)}>Show more analysis</Button>}
            {showDetailed && !detailed && <Button variant="secondary" onClick={() => { setDetailsOpen(false); setXray(false); }}>Hide detailed analysis</Button>}
            {showDetailed && <Button variant="secondary" onClick={() => setXray((old) => !old)}><ScanLine size={16} /> {xray ? "Hide ATS X-Ray" : "Open ATS X-Ray"}</Button>}
          </div>
        </section>
      </div>
      {!active.job_description ? <JobDiscovery key={active.resume_id} resumeId={active.resume_id} /> : <aside className="paper sheet sage stack">
        <h2>Skills and keywords</h2>
        {report.matched_skills.length > 0 && <div>
          <h3>Verified in the draft</h3>
          <ul className="evidence-list">{report.matched_skills.map((item) => <li key={item.skill}><strong>{item.skill}</strong> <small>{item.method}</small>
            {showDetailed && <p>{item.evidence}</p>}</li>)}</ul>
        </div>}
        {report.missing_skills.length > 0 && <div><h3>Skills to verify</h3><p>{report.missing_skills.join(", ")}</p></div>}
        {showDetailed && report.preferred_skills.length > 0 && <div><h3>Preferred skills</h3><p>{report.preferred_skills.join(", ")}</p></div>}
        {showDetailed && report.keywords.matched.length > 0 && <div><h3>Covered keywords</h3><p>{report.keywords.matched.join(", ")}</p></div>}
        {showDetailed && report.keywords.missing.length > 0 && <div><h3>Missing keywords</h3><p>{report.keywords.missing.join(", ")}</p></div>}
        {showDetailed && report.uncertainty.map((item) => <p key={item} className="muted">{item}</p>)}
      </aside>}
    </div>
    {targets.length > 1 && <section className="paper sheet stack role-comparison">
      <h2>Compare target roles</h2>
      <p className="muted">The three most recent target analyses for this resume.</p>
      <div className="compare-scroll" tabIndex={0} role="region" aria-label="Target role estimates">
        <table>
          <thead><tr><th scope="col">Scoring category</th>{targets.map((item) =>
            <th scope="col" key={item.id}><Button variant="text" onClick={() => choose(item.id)}>{item.title || "Target role"}</Button></th>)}</tr></thead>
          <tbody>
            <tr><th scope="row">Overall estimate</th>{targets.map((item) => <td key={item.id}><strong>{item.report.score}/100</strong></td>)}</tr>
            {report.categories.map((category) => <tr key={category.id}><th scope="row">{category.label}</th>
              {targets.map((item) => <td key={item.id}>{item.report.categories.find((factor) => factor.id === category.id)?.score ?? "N/A"}</td>)}</tr>)}
          </tbody>
        </table>
      </div>
    </section>}
    {showDetailed && xray && <section className="paper sheet stack xray">
      <h2>ATS X-Ray</h2><p className="muted">Machine-readable text in the extracted reading order.</p>
      {report.warnings.map((warning) => <p className="notice" key={warning}>{warning}</p>)}
      {resume?.parsed.ocr && <p className="mono">Includes OCR output</p>}
      <pre>{resume?.parsed.text || "The original extraction is unavailable."}</pre>
    </section>}
  </>;
}

const modes = [
  { id: "light", label: "Light optimization" }, { id: "tailored", label: "Job-specific tailoring" },
  { id: "reposition", label: "Career repositioning" }, { id: "custom", label: "Section by section" },
] as const;
type Mode = typeof modes[number]["id"];
type Snapshot = { text: string; rejected: string[] };

function DownloadButtons({ label, path, onError }: { label: string; path: string; onError: (value: string) => void }) {
  return <div className="row download-buttons">
    {(["docx", "pdf"] as const).map((format) => <Button key={format} variant="secondary" onClick={() => {
      onError("");
      void download(`${path}/export?format=${format}`, `${label.replace(/\.(pdf|docx)$/i, "")}.${format}`)
        .catch((problem) => onError(errorText(problem)));
    }}><Download size={15} /> {format.toUpperCase()}</Button>)}
  </div>;
}

export function Studio({ resume, analysis, go }: { resume?: Resume; analysis?: Analysis; go: (view: string) => void }) {
  const [mode, setMode] = useState<Mode>("tailored");
  const [sections, setSections] = useState<string[]>([]);
  const [history, setHistory] = useState<Snapshot[]>([{ text: resume?.parsed.text || "", rejected: [] }]);
  const [cursor, setCursor] = useState(0);
  const [revision, setRevision] = useState<Revision | null>(null);
  const [comparison, setComparison] = useState<Version | null>(null);
  const [versions, setVersions] = useState<Version[]>([]);
  const [format, setFormat] = useState<Format>("docx");
  const [label, setLabel] = useState("Tailored draft");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [originalUrl, setOriginalUrl] = useState("");
  const [draftUrl, setDraftUrl] = useState("");
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewStale, setPreviewStale] = useState(false);
  const originalRevoke = useRef<() => void>(() => {});
  const draftRevoke = useRef<() => void>(() => {});
  const initialText = useRef(resume?.parsed.text || "");
  const snapshot = history[cursor];
  const id = resume?.id;

  useEffect(() => {
    if (!id || !resume?.filename.toLowerCase().endsWith(".pdf")) return;
    let alive = true;
    void documentPreview(`/resumes/${id}/export?format=pdf`).then((preview) => {
      if (!alive) return preview.revoke();
      originalRevoke.current();
      originalRevoke.current = preview.revoke;
      setOriginalUrl(preview.url);
    }).catch((problem) => { if (alive) setError(errorText(problem)); });
    return () => { alive = false; originalRevoke.current(); originalRevoke.current = () => {}; };
  }, [id, resume?.filename]);

  useEffect(() => () => {
    originalRevoke.current();
    draftRevoke.current();
  }, []);

  useEffect(() => {
    if (!id) return;
    let alive = true;
    void documentPreview(`/resumes/${id}/preview`, json("POST", { title: "Draft preview", text: initialText.current }))
      .then((preview) => {
        if (!alive) return preview.revoke();
        draftRevoke.current();
        draftRevoke.current = preview.revoke;
        setDraftUrl(preview.url);
      }).catch((problem) => { if (alive) setError(errorText(problem)); });
    return () => { alive = false; };
  }, [id]);

  useEffect(() => {
    if (!id) return;
    let alive = true;
    api<Version[]>(`/resumes/${id}/versions`).then((items) => { if (alive) setVersions(items); })
      .catch((problem) => { if (alive) setError(errorText(problem)); });
    return () => { alive = false; };
  }, [id]);

  function push(next: Snapshot) {
    const items = [...history.slice(Math.max(0, cursor - 39), cursor + 1), next];
    setHistory(items);
    setCursor(items.length - 1);
    setComparison(null);
    setStatus("");
    setPreviewStale(true);
  }

  async function updateDraftPreview() {
    if (!id) return;
    setPreviewBusy(true);
    setError("");
    try {
      const preview = await documentPreview(`/resumes/${id}/preview`, json("POST", { title: label || "Draft preview", text: snapshot.text }));
      draftRevoke.current();
      draftRevoke.current = preview.revoke;
      setDraftUrl(preview.url);
      setPreviewStale(false);
    } catch (problem) { setError(errorText(problem)); }
    finally { setPreviewBusy(false); }
  }

  async function generate() {
    setBusy("Generating");
    setError("");
    try {
      const result = await api<Revision>(`/resumes/${id}/revise`, json("POST", { analysis_id: analysis?.id, mode, sections: mode === "custom" ? sections : [] }));
      setRevision(result);
      push({ text: result.text, rejected: [] });
      setStatus(result.changes.length
        ? result.provider === "gemini" ? "Gemini prepared source-backed edits. Review every claim before saving." : "Local suggestions prioritize existing resume evidence. Review each change before saving."
        : "No supported changes were found for this resume and role. Add a specific target description or edit the draft yourself.");
    } catch (problem) { setError(errorText(problem)); }
    finally { setBusy(""); }
  }

  function toggle(change: Change) {
    setError("");
    const removing = !snapshot.rejected.includes(change.id);
    const [from, to] = removing ? [change.after, change.before] : [change.before, change.after];
    if (!from || snapshot.text.indexOf(from) < 0 || snapshot.text.indexOf(from) !== snapshot.text.lastIndexOf(from)) {
      setError("This part of the draft has changed. Review or edit it directly.");
      return;
    }
    push({ text: snapshot.text.replace(from, () => to),
      rejected: removing ? [...snapshot.rejected, change.id] : snapshot.rejected.filter((item) => item !== change.id) });
  }

  async function evaluate(save: boolean) {
    setBusy(save ? "Saving" : "Comparing");
    setError("");
    try {
      const item = await api<Version>(`/resumes/${id}/${save ? "versions" : "compare"}`,
        json("POST", { analysis_id: analysis?.id, title: label, text: snapshot.text, format }));
      setComparison(item);
      setStatus(save ? "Saved to your resume library." : "Compared the original with the exported draft.");
      if (save) setVersions((old) => [item, ...old]);
    } catch (problem) { setError(errorText(problem)); }
    finally { setBusy(""); }
  }

  if (!resume || !analysis?.job_description) return <div className="stack">
    <PageHeading title="Revision studio" description="Add a job description to tailor your resume." />
    <Button onClick={() => go("upload")}>Choose a target role</Button>
  </div>;

  const originalIsPdf = resume.filename.toLowerCase().endsWith(".pdf");

  return <>
    <PageHeading title="Revision studio" description={`${resume.filename} · ${analysis.title || "Target role"}`} />
    <section className="paper sheet studio-controls stack">
      <div className="row">
        <label className="field grow">Optimization mode<select value={mode} onChange={(event) => setMode(event.target.value as Mode)}>
          {modes.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
        <Button disabled={!!busy || (mode === "custom" && !sections.length)} onClick={() => void generate()}>{busy === "Generating" ? "Generating…" : revision ? "Regenerate suggestions" : "Generate suggestions"}</Button>
      </div>
      {mode === "custom" && <fieldset><legend>Sections to revise</legend><div className="row">
        {resume.parsed.sections.filter((item) => ["summary", "experience", "skills", "projects", "education", "certifications", "additional"].includes(item.name))
          .map((item) => <label className="check" key={item.name}><input type="checkbox" checked={sections.includes(item.name)} onChange={(event) => {
            setSections((old) => event.target.checked ? [...old, item.name] : old.filter((section) => section !== item.name));
          }} /> {item.name}</label>)}
      </div></fieldset>}
      <p className="muted">Local suggestions only reorder existing content. When Gemini is configured, your resume and job description are sent to Google for source-backed rewrite suggestions. Review every edit before saving.</p>
      {error && <p className="notice error" role="alert">{error}</p>}
      {status && <p className="notice" role="status">{status}</p>}
    </section>
    <div className="studio-grid">
      <section className="paper sheet stack"><h2>{originalIsPdf ? "Original PDF" : "Original text"}</h2>
        {originalUrl ? <iframe className="resume-frame" title="Exact uploaded resume PDF" src={originalUrl} /> :
          <pre className="resume-text document-text">{originalIsPdf ? "Loading the uploaded PDF…" : resume.parsed.text}</pre>}
        {originalIsPdf && <p className="muted">This is the original uploaded file with its layout preserved.</p>}
        <DownloadButtons label={resume.filename} path={`/resumes/${resume.id}`} onError={setError} />
      </section>
      <section className="paper sheet stack"><div className="row justify-between">
        <h2>Draft PDF preview</h2><Button variant="secondary" disabled={previewBusy} onClick={() => void updateDraftPreview()}>
          {previewBusy ? "Updating preview…" : previewStale ? "Update PDF preview" : "Refresh PDF preview"}</Button></div>
        {draftUrl ? <iframe className="resume-frame" title="Tailored resume PDF preview" src={draftUrl} /> :
          <p className="muted" role="status">Preparing the draft preview…</p>}
        <p className="muted">The draft uses Folio’s clean PDF layout. Only the original PDF can retain the exact uploaded design.</p>
      </section>
    </div>
    <details className="paper sheet stack studio-details" open={!!revision}>
      <summary>Review suggestions</summary>
      {!revision && <p className="muted">Generate suggestions to see role-specific changes.</p>}
      {revision && <>
      {revision.changes.length === 0 && <p>The revision engine found no supported edits with this mode.</p>}
      {revision.changes.map((change) => <article key={change.id} className="studio-change stack">
        <div className="row justify-between"><h3>{change.section}</h3>
          <Button variant="secondary" onClick={() => toggle(change)}>{snapshot.rejected.includes(change.id) ? "Accept change" : "Reject change"}</Button></div>
        <p>{change.explanation}</p><div className="diff"><del>{change.before}</del><ins>{change.after}</ins></div>
      </article>)}
      {revision.questions.length > 0 && <aside className="stack sage question-note"><h3>Questions to check</h3>
        <ul className="evidence-list">{revision.questions.map((question) => <li key={question}>{question}</li>)}</ul></aside>}
      </>}
    </details>
    <details className="paper sheet stack studio-details">
      <summary>Edit resume text</summary>
      <div className="row justify-between"><span>Undo or redo your edits</span><div className="row">
        <Button variant="icon" aria-label="Undo" disabled={!cursor} onClick={() => { setCursor(cursor - 1); setComparison(null); setPreviewStale(true); }}><Undo2 size={17} /></Button>
        <Button variant="icon" aria-label="Redo" disabled={cursor >= history.length - 1} onClick={() => { setCursor(cursor + 1); setComparison(null); setPreviewStale(true); }}><Redo2 size={17} /></Button>
      </div></div>
      <textarea className="resume-editor editor" aria-label="Editable resume text" value={snapshot.text} maxLength={100000}
        onChange={(event) => push({ ...snapshot, text: event.target.value })} />
    </details>
    <details className="paper sheet stack studio-details">
      <summary>Compare and save</summary>
      <p className="muted">Folio exports and reparses the selected format before calculating the draft’s estimate.</p>
      <div className="row">
        <label className="field grow">Version title<input value={label} maxLength={180} onChange={(event) => setLabel(event.target.value)} /></label>
        <label className="field">Export format<select value={format} onChange={(event) => { setFormat(event.target.value as Format); setComparison(null); }}><option value="docx">DOCX</option><option value="pdf">PDF</option></select></label>
      </div>
      <div className="row"><Button variant="secondary" disabled={!!busy || !label.trim() || snapshot.text.trim().length < 15} onClick={() => void evaluate(false)}>
        {busy === "Comparing" ? "Comparing…" : "Compare scores"}</Button>
        <Button disabled={!!busy || !label.trim() || snapshot.text.trim().length < 15} onClick={() => void evaluate(true)}>
          {busy === "Saving" ? "Saving…" : "Save version"}</Button></div>
      {comparison && <div className="stack comparison">
        <div className="comparison-totals"><div><span>Original</span><strong>{comparison.original_score}</strong></div>
          <div><span>Exported draft ({comparison.format.toUpperCase()})</span><strong>{comparison.analysis.score}</strong></div>
          <div><span>Point difference</span><strong>{comparison.delta > 0 ? "+" : ""}{comparison.delta}</strong></div></div>
        <table><thead><tr><th>Category</th><th>Original</th><th>Draft</th></tr></thead><tbody>
          {comparison.analysis.categories.map((category) => <tr key={category.id}><th scope="row">{category.label}</th>
            <td>{comparison.original_analysis.categories.find((item) => item.id === category.id)?.score ?? "N/A"}</td><td>{category.score ?? "N/A"}</td></tr>)}</tbody></table>
        {comparison.analysis.missing_skills.length > 0 && <p><strong>Skills to verify</strong> · {comparison.analysis.missing_skills.join(", ")}</p>}
        {comparison.analysis.warnings.map((warning) => <p className="notice" key={warning}>{warning}</p>)}
        {comparison.analysis.feedback.map((item) => <p className="muted" key={item}>{item}</p>)}
        {comparison.id && <DownloadButtons label={comparison.label} path={`/versions/${comparison.id}`} onError={setError} />}
      </div>}
      <details className="stack studio-history"><summary>Version history</summary>
      {versions.length === 0 && <p className="muted">Saved drafts will appear here.</p>}
      {versions.map((item) => <div className="row version-row" key={item.id}><div className="grow"><strong>{item.label}</strong>
        <p className="muted">{new Date(item.created_at).toLocaleString()} · {item.analysis.score}/100</p></div>
        <Button variant="secondary" onClick={() => { push({ text: item.text, rejected: [] }); setComparison(item); }}>Load draft</Button>
        <DownloadButtons label={item.label} path={`/versions/${item.id}`} onError={setError} />
      </div>)}
      </details>
    </details>
  </>;
}

export function Library({ resumes, analyses, go, choose, refresh }: {
  resumes: Resume[]; analyses: Analysis[]; go: (view: string) => void; choose: (id: string) => void; refresh: () => void;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  const [versions, setVersions] = useState<Version[]>([]);
  const [pair, setPair] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  async function expand(id: string) {
    setError("");
    setPair([]);
    if (selected === id) { setSelected(null); return; }
    setSelected(id);
    setVersions([]);
    try { setVersions(await api<Version[]>(`/resumes/${id}/versions`)); }
    catch (problem) { setError(errorText(problem)); }
  }

  return <>
    <PageHeading title="Resume library" />
    <div className="row library-actions"><Button onClick={() => go("upload")}><FileUp size={17} /> Add a resume</Button>
      <Button variant="secondary" onClick={() => go("builder")}><Plus size={17} /> Build a resume</Button></div>
    {error && <p className="notice error" role="alert">{error}</p>}
    {status && <p className="notice" role="status">{status}</p>}
    {!resumes.length && <section className="empty-paper"><BookOpen size={29} strokeWidth={1.3} /><h2>Your shelf is empty.</h2>
      <p className="muted">Add a resume to begin your library.</p></section>}
    <div className="stack">{resumes.map((resume) => <article className="paper sheet stack" key={resume.id}>
      <div className="row"><FileText size={22} strokeWidth={1.4} /><div className="grow">
        <h2>{resume.filename}</h2><p className="muted">Added {new Date(resume.created_at).toLocaleDateString()}</p></div>
        <DownloadButtons label={resume.filename} path={`/resumes/${resume.id}`} onError={setError} />
        <Button variant="secondary" onClick={() => void expand(resume.id)}><LayoutList size={16} /> {selected === resume.id ? "Hide versions" : "View versions"}</Button>
      </div>
      <div className="row">
        {analyses.filter((item) => item.resume_id === resume.id).map((item) => <Button key={item.id} variant="text" onClick={() => { choose(item.id); go("overview"); }}>
          {item.title || item.report.label} · {item.report.score}</Button>)}
        <Button variant="text" className="accent" onClick={() => {
          if (!window.confirm("Permanently remove this resume and its saved analyses and versions?")) return;
          void api(`/resumes/${resume.id}`, { method: "DELETE" }).then(() => { setStatus("Resume removed."); setSelected(null); refresh(); })
            .catch((problem) => setError(errorText(problem)));
        }}>Remove resume</Button>
      </div>
      {selected === resume.id && <div className="stack">
        {versions.length === 0 && <p className="muted">There are no saved revisions for this resume.</p>}
        {versions.map((item) => <div className="row version-row" key={item.id}><label className="check grow">
          <input type="checkbox" aria-label={`Compare ${item.label}`} checked={pair.includes(item.id)} onChange={(event) => {
            setPair((old) => event.target.checked ? [...old, item.id].slice(-2) : old.filter((id) => id !== item.id));
          }} /> <strong>{item.label}</strong> · {item.analysis.score}/100</label>
          <DownloadButtons label={item.label} path={`/versions/${item.id}`} onError={setError} />
        </div>)}
        {pair.length === 2 && <div className="diff">{pair.map((id) => {
          const item = versions.find((version) => version.id === id);
          return <section key={id}><h3>{item?.label} · {item?.analysis.score}/100</h3><pre className="resume-text">{item?.text}</pre></section>;
        })}</div>}
      </div>}
    </article>)}</div>
  </>;
}

export function Builder({ saved }: { saved: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (key: string) => String(form.get(key) || "").trim();
    const heading = [value("name"), value("contact")].filter(Boolean).join("\n");
    const text = [heading, ...["Summary", "Experience", "Education", "Skills", "Projects", "Certifications"]
      .filter((section) => value(section)).map((section) => `${section.toUpperCase()}\n${value(section)}`)].join("\n\n");
    setBusy(true);
    setError("");
    try { await api<Resume>("/resumes/build", json("POST", { title: value("title"), text })); saved(); }
    catch (problem) { setError(errorText(problem)); }
    finally { setBusy(false); }
  }
  return <>
    <PageHeading title="Resume builder" />
    <form className="paper sheet stack builder" onSubmit={(event) => void submit(event)}>
      <div className="builder-pair"><label className="field">Document title<input name="title" maxLength={180} required /></label>
        <label className="field">Full name<input name="name" autoComplete="name" maxLength={180} required /></label></div>
      <label className="field">Contact details<input name="contact" placeholder="Email, phone, or portfolio link" maxLength={300} required /></label>
      {["Summary", "Experience", "Education", "Skills", "Projects", "Certifications"].map((section) =>
        <label key={section} className="field">{section}<textarea name={section} rows={section === "Experience" ? 6 : 3} maxLength={14000} /></label>)}
      <label className="check"><input type="checkbox" required /> I confirm these details accurately describe my experience.</label>
      {error && <p className="notice error" role="alert">{error}</p>}
      <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save to resume library"}</Button>
    </form>
  </>;
}
