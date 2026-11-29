"use client";

import Image from "next/image";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { motion, MotionConfig } from "motion/react";
import { Bell, BookOpen, BriefcaseBusiness, ClipboardList, FileText, FileUp, Menu, NotebookPen, Search, UserRound, X } from "lucide-react";
import type { Session } from "@supabase/supabase-js";
import { api } from "@/lib/api";
import { localMode, signOut, supabase, type LocalAccount } from "@/lib/auth";
import type { Analysis, Resume } from "@/lib/resume";
import { AuthScreen } from "./auth-screen";
import { Button } from "./button";
import { Career } from "./career";
import { Builder, Library, ReportPage, Studio, UploadPage, type Target } from "./resume-pages";

const nav = [
  { id: "home", label: "Home" },
  { id: "upload", label: "Resume" },
  { id: "jobs", label: "Jobs" },
  { id: "applications", label: "Applications" },
];
const career = new Set(["jobs", "applications", "settings", "connections", "notifications", "tools"]);
const resumeViews = new Set(["upload", "library", "builder", "overview", "report", "studio"]);
const authViews = new Set(["signin", "auth", "reset"]);
const allowed = new Set(["home", ...career, ...resumeViews, ...authViews]);
const workspaceKey = "folio.selected-analysis";

function detectView() {
  const path = window.location.pathname.split("/").filter(Boolean)[0] || "home";
  return allowed.has(path) ? path : "home";
}

function FrontPage({ go, resumes, analyses, openReport }: {
  go: (view: string) => void; resumes: Resume[]; analyses: Analysis[]; openReport: (id: string) => void;
}) {
  const chapters = [
    { title: "Find jobs", icon: Search, view: "jobs", tone: "warm" },
    { title: "Track applications", icon: BriefcaseBusiness, view: "applications", tone: "sage" },
    { title: "Resume library", icon: BookOpen, view: "library", tone: "plain" },
  ];
  return <>
    <section className="home-hero">
      <div className="hero-copy">
        <h1>Make your<br className="desktop-break" /> <em>next move.</em></h1>
        <p className="hero-lede">Improve your resume and find roles that fit.</p>
        <div className="row hero-actions">
          <Button onClick={() => go("upload")}><FileUp size={18} strokeWidth={1.65} /> Analyze my resume</Button>
        </div>
      </div>
      <div className="hero-art">
        <Image src="/sketchbook.svg" alt="" width={580} height={463} priority unoptimized />
      </div>
    </section>
    <section className="home-sections" aria-labelledby="workspace-sections">
      <div className="section-heading">
        <h2 id="workspace-sections">Your workspace</h2>
        <Button variant="text" onClick={() => go("tools")}><NotebookPen size={17} strokeWidth={1.5} /> Career tools</Button>
      </div>
      <div className="chapter-grid">{chapters.map((chapter) => <Button className={`chapter ${chapter.tone}`} variant="secondary"
        onClick={() => go(chapter.view)} key={chapter.view}>
        <chapter.icon size={21} strokeWidth={1.6} className="chapter-icon" />
        {chapter.title}
      </Button>)}</div>
    </section>
    {!!(resumes.length || analyses.length) && <section className="home-recent" aria-labelledby="recent-heading">
      <div className="section-heading"><h2 id="recent-heading">Recent work</h2></div>
      <div className="paper">
        {analyses.slice(0, 4).map((item) => <div className="recent-item" key={item.id}>
          <FileText size={18} strokeWidth={1.5} />
          <div className="grow"><strong>{item.title || item.report.label}</strong><p className="muted">{resumes.find((resume) => resume.id === item.resume_id)?.filename}</p></div>
          <strong className="mono">{item.report.score}/100</strong>
          <Button variant="text" onClick={() => openReport(item.id)}>Open report</Button>
        </div>)}
        {!analyses.length && <div className="recent-item"><p>{resumes.length} {resumes.length === 1 ? "resume" : "resumes"} in your library</p><Button variant="text" onClick={() => go("library")}>View library</Button></div>}
      </div>
    </section>}
  </>;
}

export function Sketchbook({ view: initialView }: { view: string }) {
  const [view, setView] = useState(allowed.has(initialView) ? initialView : "home");
  const [session, setSession] = useState<Session | null | undefined>(supabase ? undefined : null);
  const [account, setAccount] = useState<LocalAccount | null | undefined>(localMode ? undefined : null);
  const [workspace, setWorkspace] = useState<{ owner: string; resumes: Resume[]; analyses: Analysis[] }>();
  const refreshVersion = useRef(0);
  const [selection, setSelection] = useState("");
  const [target, setTarget] = useState<Target>();
  const [loadError, setLoadError] = useState("");
  const [loading, setLoading] = useState(true);
  const [menu, setMenu] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const owner = session?.user.id ?? account?.id;
  const signed = Boolean(owner);
  const resumes = workspace?.owner === owner ? workspace?.resumes ?? [] : [];
  const analyses = workspace?.owner === owner ? workspace?.analyses ?? [] : [];
  const checkingSession = session === undefined || account === undefined;
  const user = session?.user;

  const go = useCallback((next: string) => {
    const clean = allowed.has(next) ? next : "home";
    const url = clean === "home" ? "/" : `/${clean}`;
    if (window.location.pathname !== url || window.location.search) window.history.pushState(null, "", url);
    setView(clean);
    setMenu(false);
    setAccountOpen(false);
    window.scrollTo(0, 0);
  }, []);

  const finishAuth = useCallback((next: string, local?: LocalAccount) => {
    if (local) setAccount(local);
    go(next);
  }, [go]);

  useEffect(() => {
    const onBack = () => { setView(detectView()); setMenu(false); };
    window.addEventListener("popstate", onBack);
    return () => window.removeEventListener("popstate", onBack);
  }, []);

  useEffect(() => {
    const client = supabase;
    if (!client) return;
    let alive = true;
    void client.auth.getSession().then(({ data }) => { if (alive) setSession(data.session); });
    const { data } = client.auth.onAuthStateChange((_event, value) => { if (alive) setSession(value); });
    return () => { alive = false; data.subscription.unsubscribe(); };
  }, []);

  useEffect(() => {
    if (!localMode) return;
    let alive = true;
    void api<{ account: LocalAccount | null }>("/auth/session")
      .then((result) => { if (alive) setAccount(result.account); })
      .catch(() => { if (alive) setAccount(null); });
    return () => { alive = false; };
  }, []);

  const refresh = useCallback(() => {
    if (!owner) return;
    const requestVersion = ++refreshVersion.current;
    void Promise.all([api<Resume[]>("/resumes"), api<Analysis[]>("/analyses")])
      .then(([files, reports]) => {
        if (requestVersion !== refreshVersion.current) return;
        setLoadError("");
        setWorkspace({ owner, resumes: files, analyses: reports });
        const last = sessionStorage.getItem(workspaceKey);
        if (last) setSelection(last);
      })
      .catch((problem) => {
        if (requestVersion === refreshVersion.current) setLoadError(problem instanceof Error ? problem.message : "The workspace could not be loaded.");
      })
      .finally(() => { if (requestVersion === refreshVersion.current) setLoading(false); });
  }, [owner]);

  useEffect(() => { if (signed) refresh(); }, [refresh, signed]);

  function choose(id: string) {
    sessionStorage.setItem(workspaceKey, id);
    setSelection(id);
  }

  const openReport = (id: string) => { choose(id); go("overview"); };
  const startComparison = (job: Target) => { setTarget(job); go("upload"); };
  const userName = typeof user?.user_metadata.full_name === "string" ? user.user_metadata.full_name.split(" ")[0] : "";
  const activeTab = resumeViews.has(view) ? "upload" : view;
  const analysis = analyses.find((item) => item.id === selection) ?? analyses[0];
  const resume = resumes.find((item) => item.id === analysis?.resume_id);
  const showAuth = authViews.has(view) || (!signed && view !== "home");
  const controlledView = showAuth && !authViews.has(view) ? "signin" : view;
  const nextAfterAuth = showAuth && !authViews.has(view) ? view : "home";
  const connectIdentity = async () => {
    if (!supabase) return;
    const result = await supabase.auth.linkIdentity({
      provider: "google", options: { redirectTo: `${window.location.origin}/auth/callback` },
    });
    if (result.error) setLoadError(result.error.message);
  };

  return <MotionConfig reducedMotion="user">
    <a href="#content" className="skip-link">Skip to content</a>
    <header className="site-header">
      <div className="header-inner">
        <Link className="brand" href="/" onNavigate={(event) => { event.preventDefault(); go("home"); }}>
          <span className="wordmark">folio<span>.</span></span>
          <span className="brand-name">The Career Sketchbook</span>
        </Link>
        <nav className={menu ? "site-nav open" : "site-nav"} aria-label="Main navigation">
          {nav.map((item) => <Link href={item.id === "home" ? "/" : `/${item.id}`} key={item.id}
            aria-current={activeTab === item.id ? "page" : undefined} onNavigate={(event) => { event.preventDefault(); go(item.id); }}>{item.label}</Link>)}
        </nav>
        <div className="header-actions">
          {signed && <Button variant="icon" aria-label="Notifications" onClick={() => go("notifications")}><Bell size={19} strokeWidth={1.5} /></Button>}
          {signed ? <div className="account-wrap"><Button variant="icon" className="account-button" aria-label="Account" aria-expanded={accountOpen}
            onClick={() => setAccountOpen((old) => !old)}>{userName ? userName.slice(0, 1).toUpperCase() : <UserRound size={17} strokeWidth={1.5} />}</Button>
            {accountOpen && <div className="account-popover paper">
              {(user?.email || account?.email) && <p className="account-email">{user?.email || account?.email}</p>}
              <Button variant="text" onClick={() => go("settings")}>Profile & preferences</Button>
              <Button variant="text" onClick={() => go("connections")}>Connected accounts</Button>
              {supabase && <Button variant="text" onClick={() => void connectIdentity()}>Link Google sign-in</Button>}
              <Button variant="text" onClick={() => void signOut().catch((error: Error) => setLoadError(error.message))}>Sign out</Button>
            </div>}
          </div> : <Button variant="secondary" className="sign-in-button" onClick={() => go("signin")}>Sign in</Button>}
          <Button variant="icon" className="menu-toggle" aria-label={menu ? "Close navigation" : "Open navigation"}
            aria-expanded={menu} onClick={() => setMenu((old) => !old)}>{menu ? <X size={22} /> : <Menu size={22} />}</Button>
        </div>
      </div>
    </header>
    <main id="content" className={`desk ${view === "home" ? "home-desk" : "inner-desk"}`} tabIndex={-1}>
      {view !== "home" && <div className="binding" aria-hidden="true">{Array.from({ length: 6 }, (_, index) =>
        <Image key={index} src="/figma/NotebookBindingHole.svg" alt="" width={9} height={9} unoptimized />)}</div>}
      {loadError && <div className="notice error row justify-between" role="alert"><span>{loadError}</span>
        <Button variant="text" onClick={refresh}>Retry</Button></div>}
      {checkingSession && view !== "home" && !authViews.has(view) ? <p className="notice" role="status">Opening your workspace…</p> :
        <motion.div key={controlledView} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.18 }} className="page-content">
          {showAuth ? <AuthScreen key={nextAfterAuth} view={controlledView} next={nextAfterAuth} onDone={finishAuth} /> :
            view === "home" ? <FrontPage go={go} resumes={resumes} analyses={analyses} openReport={openReport} /> :
            career.has(view) ? <Career view={view} go={go} resumeId={resume?.id ?? resumes[0]?.id} onAnalyze={startComparison} /> :
            view === "upload" ? <UploadPage resumes={resumes} target={target} go={go} onResults={(reports) => {
              setTarget(undefined);
              if (owner) setWorkspace({ owner, resumes, analyses: [...reports, ...analyses] });
              if (reports[0]) openReport(reports[0].id);
              refresh();
            }} /> : view === "library" ? <Library resumes={resumes} analyses={analyses} go={go} choose={choose} refresh={refresh} /> :
            view === "builder" ? <Builder saved={() => { refresh(); go("library"); }} /> :
            loading && !analysis ? <p className="notice" role="status">Opening your resume notes…</p> :
            view === "studio" ? <Studio key={`${resume?.id}-${analysis?.id}`} resume={resume} analysis={analysis} go={go} /> :
            <ReportPage active={analysis} resume={resume} analyses={analyses} detailed={view === "report"} choose={choose} go={go} onCompare={startComparison} />}
        </motion.div>}
    </main>
    <footer className="site-footer">
      <span className="footer-wordmark">folio<span>.</span></span>
      <div className="row footer-links">
        <Button variant="text" onClick={() => go("library")}><BookOpen size={15} /> Library</Button>
        <Button variant="text" onClick={() => go("applications")}><ClipboardList size={15} /> Applications</Button>
        <Button variant="text" onClick={() => go("settings")}>Settings</Button>
      </div>
    </footer>
  </MotionConfig>;
}
