"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Button } from "./button";

type Role = { title: string; skills: string[]; source: "profile" | "resume" };
type Opportunities = { roles: Role[] };
type Profile = { location?: string; locations?: string[]; work_mode?: "" | "remote" | "hybrid" | "onsite" };

export function JobDiscovery({ resumeId }: { resumeId?: string }) {
  const [roles, setRoles] = useState<Role[]>([]);
  const [loaded, setLoaded] = useState(!resumeId);
  const [selected, setSelected] = useState("");
  const [search, setSearch] = useState("");
  const [location, setLocation] = useState("");
  const [workMode, setWorkMode] = useState("");

  useEffect(() => {
    let alive = true;
    void api<Profile>("/profile").then((profile) => {
      if (!alive) return;
      setLocation(profile.locations?.[0] || profile.location || "");
      setWorkMode(profile.work_mode || "");
    }).catch(() => {});
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    if (!resumeId) return;
    const controller = new AbortController();
    const path = `/resumes/${encodeURIComponent(resumeId)}/opportunities`;
    void api<Opportunities>(path, { signal: controller.signal })
      .then((suggestions) => {
        if (!controller.signal.aborted) setRoles(suggestions.roles);
      })
      .catch(() => {})
      .finally(() => { if (!controller.signal.aborted) setLoaded(true); });
    return () => controller.abort();
  }, [resumeId]);

  const role = roles.find((item) => item.title === selected) ?? roles[0];
  const title = role?.title ?? search.trim();
  const keyword = encodeURIComponent(title);
  const query = encodeURIComponent([title, workMode, location].filter(Boolean).join(" "));
  const slug = (value: string) => value.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "");
  const links = [
    { label: "LinkedIn", href: `https://www.linkedin.com/jobs/search/?keywords=${keyword}&location=${encodeURIComponent(location)}${workMode === "remote" ? "&f_WT=2" : ""}` },
    { label: "Indeed", href: `https://www.indeed.com/jobs?q=${query}&l=${encodeURIComponent(location)}` },
    { label: "Google Jobs", href: `https://www.google.com/search?q=${encodeURIComponent(`${title} jobs ${workMode} ${location}`.trim())}&ibp=htl;jobs` },
    ...(location ? [{ label: "Naukri", href: `https://www.naukri.com/${slug(title)}-jobs-in-${slug(location)}` }] : []),
  ];

  return <section className="paper sheet stack job-discovery" aria-labelledby="job-discovery-title">
    <h2 id="job-discovery-title">{resumeId ? "Suggested roles" : "Search job boards"}</h2>
    {!loaded ? <p className="muted" role="status">Reading your resume and career profile…</p> : <>
      {roles.length ? <>
        <div className="row job-roles" role="group" aria-label="Suggested roles">{roles.map((item) =>
          <Button key={item.title} variant="secondary" aria-pressed={role?.title === item.title}
            onClick={() => setSelected(item.title)}>{item.title}</Button>)}</div>
        {role?.skills.length ? <p className="muted job-evidence">{role.source === "profile" ? "Your target role" : "Resume evidence"}: {role.skills.join(", ")}</p> :
          <p className="muted job-evidence">This role came from your career profile. Review the posting requirements before applying.</p>}
      </> : <label className="field">Job title<input value={search} type="search" maxLength={80}
        placeholder="e.g. Data Analyst" onChange={(event) => setSearch(event.target.value)} /></label>}
      <div className="row job-filters">
        <label className="field grow">Preferred location<input value={location} maxLength={180} placeholder="City, region, or country"
          onChange={(event) => setLocation(event.target.value)} /></label>
        <label className="field">Work mode<select value={workMode} onChange={(event) => setWorkMode(event.target.value)}>
          <option value="">Any</option><option value="remote">Remote</option><option value="hybrid">Hybrid</option><option value="onsite">On-site</option>
        </select></label>
      </div>
      {!location && <p className="muted">Add a location to narrow these searches. You can save preferred locations in Profile &amp; preferences.</p>}
      {title && <div className="row job-board-links">{links.map(({ label, href }) =>
        <a className="button secondary" key={label} href={href} target="_blank" rel="noreferrer"
          aria-label={`Search for ${title} on ${label}`}>{label}</a>)}</div>}
    </>}
  </section>;
}
