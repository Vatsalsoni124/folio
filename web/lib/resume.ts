import { z } from "zod";

export type Parsed = {
  text: string;
  sections: { name: string; lines: string[] }[];
  warnings: string[];
  page_count: number;
  source: string;
  ocr: boolean;
};
export type Resume = { id: string; filename: string; created_at: string; parsed: Parsed };
export type Category = { id: string; label: string; score: number | null; weight: number; evidence: string[] };
export type Report = {
  score: number;
  label: string;
  categories: Category[];
  matched_skills: { skill: string; method: string; evidence: string }[];
  missing_skills: string[];
  preferred_skills: string[];
  keywords: { matched: string[]; missing: string[] };
  warnings: string[];
  feedback: string[];
  uncertainty: string[];
};
export type Analysis = { id: string; resume_id: string; title: string; job_description: string; report: Report; created_at: string };
export type Change = { id: string; section: string; before: string; after: string; explanation: string };
export type Revision = { text: string; changes: Change[]; questions: string[]; provider: string };
export type Version = {
  id: string; resume_id: string; text: string; label: string; format: "pdf" | "docx"; created_at: string;
  analysis_id: string | null; analysis: Report; original_analysis: Report; original_score: number; delta: number;
};

export const targetSchema = z.object({
  title: z.string().trim().max(180, "Keep the role title under 180 characters."),
  job_description: z.string().trim().max(35_000, "Keep the description under 35,000 characters."),
});

export function validateFile(file: File) {
  if (!/\.(pdf|docx)$/i.test(file.name)) return "Choose a PDF or DOCX document.";
  if (file.size > 8 * 1024 * 1024) return "Choose a document under 8 MB.";
  if (!file.size) return "This file is empty. Choose another document.";
  return null;
}
