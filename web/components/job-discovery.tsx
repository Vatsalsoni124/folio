"use client";

import { useEffect, useState } from "react";
import { api, json } from "@/lib/api";
import { Button } from "./button";
import type { Target } from "./resume-pages";

type Role = { title: string; skills: string[] };
type Opening = { id: string; title: string; company: string; location: string; url: string; role: string };
type Opportunities = { roles: Role[]; openings: Opening[] };

export function JobDiscovery({ resumeId, onCompare }: { resumeId?: string; onCompare: (target: Target) => void }) {
  const [roles, setRoles] = useState<Role[]>([]);
  const [openings, setOpenings] = useState<Opening[]>([]);
  const [loaded, setLoaded] = useState(!resumeId);
  const [selected, setSelected] = useState("");
  const [search, setSearch] = useState("");
  const [importing, setImporting] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!resumeId) return;
    const controller = new AbortController();
    const path = `/resumes/${encodeURIComponent(resumeId)}/opportunities`;
    const options = { signal: controller.signal };
    void (async () => {
      try {
        const suggestions = await api<Opportunities>(path, options);
        if (controller.signal.aborted) return;
        setRoles(suggestions.roles);
        setLoaded(true);
        if (suggestions.roles.length) {
          const live = await api<Opportunities>(`${path}?openings=true`, options);
          if (!controller.signal.aborted) setOpenings(live.openings);
        }
      } catch {
        if (!controller.signal.aborted) setLoaded(true);
      }
    })();
    return () => controller.abort();
  }, [resumeId]);

  const role = roles.find((item) => item.title === selected) ?? roles[0];
  const title = role?.title ?? search.trim();
  const keyword = encodeURIComponent(title);
  const slug = title.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "");
  const links = [
    { label: "LinkedIn", href: `https://www.linkedin.com/jobs/search/?keywords=${keyword}` },
    { label: "Indeed", href: `https://www.indeed.com/jobs?q=${keyword}` },
    { label: "Naukri", href: slug ? `https://www.naukri.com/${encodeURIComponent(slug)}-jobs` : "https://www.naukri.com/" },
  ];
  const visible = openings.filter((item) => item.role === role?.title);

  async function compare(item: Opening) {
    setImporting(item.id);
    setError("");
    try {
      const target = await api<Target>("/jobs/import", json("POST", { url: item.url }));
      onCompare({ title: target.title, description: target.description, resumeId });
    } catch {
      setError("Couldn’t import this posting. Open it to view the description.");
    } finally {
      setImporting("");
    }
  }

  return <section className="paper sheet stack job-discovery" aria-labelledby="job-discovery-title">
    <h2 id="job-discovery-title">{resumeId ? "Suggested jobs" : "Search job boards"}</h2>
    {!loaded ? <p className="muted" role="status">Finding roles from your resume…</p> : <>
      {roles.length ? <>
        <div className="row job-roles" role="group" aria-label="Suggested roles">{roles.map((item) =>
          <Button key={item.title} variant="secondary" aria-pressed={role?.title === item.title}
            onClick={() => { setSelected(item.title); setError(""); }}>{item.title}</Button>)}</div>
        <p className="muted job-evidence">From your resume: {role?.skills.join(", ")}</p>
      </> : <label className="field">Job title<input value={search} type="search" maxLength={80}
        placeholder="e.g. Data Analyst" onChange={(event) => setSearch(event.target.value)} /></label>}
      {title && <div className="row job-board-links">{links.map(({ label, href }) =>
        <a className="button secondary" key={label} href={href} target="_blank" rel="noreferrer"
          aria-label={`Search for ${title} on ${label}`}>{label}</a>)}</div>}
      {!!visible.length && <div className="stack job-openings">
        <h3>Current openings</h3>
        <ul>{visible.map((item) => <li key={item.id}>
          <a className="job-opening-title" href={item.url} target="_blank" rel="noreferrer">{item.title}</a>
          <p className="muted">{[item.company, item.location].filter(Boolean).join(" · ")}</p>
          <Button variant="text" disabled={!!importing} onClick={() => void compare(item)}>
            {importing === item.id ? "Importing…" : "Compare resume"}
          </Button>
        </li>)}</ul>
      </div>}
      {error && <p className="notice error" role="alert">{error}</p>}
    </>}
  </section>;
}
