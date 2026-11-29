import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import { createLocalAccount } from "./local-account";

test("tracks applications, reviews a conflicting email, and isolates the notebook", async ({ page, browser }) => {
  await createLocalAccount(page);
  await page.goto("/applications");
  await expect(page.getByRole("heading", { name: "Applications", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Add application", exact: true }).click();
  const editor = page.getByRole("region", { name: "New application" });
  await editor.getByLabel("Role title").fill("Design Engineer");
  await editor.getByLabel("Company").fill("Acme");
  await editor.getByLabel("Source platform").fill("LinkedIn");
  await editor.getByLabel("Application reference").fill("AC-105");
  await editor.getByRole("combobox", { name: "Status", exact: true }).selectOption("interview_scheduled");
  const month = new Date();
  const interview = `${month.getFullYear()}-${String(month.getMonth() + 1).padStart(2, "0")}-15T09:30`;
  await editor.getByLabel("Interview", { exact: true }).fill(interview);
  await editor.getByLabel("Interview prep and notes").fill("Ask how the team measures work in progress.");
  await editor.getByRole("button", { name: "Save application" }).click();

  const saved = page.getByRole("region", { name: "Application details" });
  await expect(saved.getByRole("heading", { name: "Design Engineer" })).toBeVisible();
  await expect(saved.getByLabel("Interview prep and notes")).toHaveValue("Ask how the team measures work in progress.");
  await saved.getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: "List", exact: true }).click();
  await page.getByLabel("Search applications").fill("unrelated");
  await expect(page.getByText("No matching applications")).toBeVisible();
  await page.getByLabel("Search applications").fill("Design Engineer");
  await expect(page.getByRole("region", { name: "Application list" }).getByRole("button", { name: /Design Engineer/ })).toBeVisible();
  await page.getByRole("button", { name: "Calendar", exact: true }).click();
  await expect(page.getByText("Interview · Design Engineer at Acme")).toBeVisible();

  await page.getByRole("button", { name: "Import an email", exact: true }).click();
  const email = page.getByRole("region", { name: "Manual email import" });
  await expect(email).toBeFocused();
  await email.getByLabel("Email text").fill([
    "From: Recruiting <talent@acme.example>", "Subject: Application review", "Message-ID: <e2e-review@acme.example>",
    "", "Company: Acme", "Role: Design Engineer", "Application ID: AC-105", "Your application is under review.",
  ].join("\n"));
  await email.getByLabel("I consent to Folio processing this email").check();
  await email.getByRole("button", { name: "Import email", exact: true }).click();
  await expect(email.getByText("Needs review", { exact: true })).toBeVisible();
  await expect(email.getByText("Your application is under review.", { exact: true })).toBeVisible();
  await email.getByRole("combobox", { name: "How to file this update" }).selectOption("attach");
  await expect(email.getByRole("combobox", { name: "Application", exact: true })).toHaveValue(/.+/);
  await email.getByLabel("Apply the email’s status to this application.").check();
  await email.getByRole("button", { name: "Confirm update" }).click();
  await expect(email.getByText("Applied", { exact: true })).toBeVisible();

  await page.goto("/notifications");
  const inbox = page.getByRole("region", { name: "Notifications" });
  await expect(inbox.getByText("Under review", { exact: true })).toBeVisible();
  await inbox.getByRole("button", { name: "Mark read", exact: true }).click();
  await expect(inbox.getByRole("button", { name: "Mark unread", exact: true })).toBeVisible();
  await inbox.getByRole("button", { name: "Open application", exact: true }).click();
  await expect(page.getByRole("region", { name: "Application history" }).getByText("Under review", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Applications board" }).getByRole("button", { name: /Design Engineer.*Under review/ })).toBeVisible();
  const isolated = await browser.newContext();
  try {
    const anotherUser = await isolated.newPage();
    await createLocalAccount(anotherUser, new URL(page.url()).origin);
    await anotherUser.goto(new URL("/applications", page.url()).href);
    await expect(anotherUser.getByText("A fresh page")).toBeVisible();
  } finally {
    await isolated.close();
  }
});

test("saves a posting and career preferences across navigation", async ({ page }) => {
  const credentials = await createLocalAccount(page);
  await page.goto("/jobs");
  await page.getByRole("button", { name: "Add a job", exact: true }).click();
  await page.getByLabel("Role title").fill("Platform Engineer");
  await page.getByLabel("Company").fill("Example Engineering");
  await page.getByRole("textbox", { name: "Job description", exact: true }).fill("Maintain PostgreSQL data services and write Python integration tests.");
  await page.getByRole("button", { name: "Save job", exact: true }).click();
  const posting = page.getByRole("region", { name: "Posting fit" });
  await expect(posting.getByRole("heading", { name: "Platform Engineer" })).toBeVisible();
  await posting.getByRole("button", { name: "Save to applications" }).click();
  await expect(page.getByRole("region", { name: "Applications board" }).getByRole("button", { name: /Platform Engineer/ })).toBeVisible();

  await page.goto("/settings");
  const profile = page.getByRole("form", { name: "Career profile" });
  await profile.getByLabel("Professional headline").fill("Platform engineer focused on developer tools");
  await profile.getByLabel("Target roles").fill("Platform Engineer, Developer Experience Engineer");
  await profile.getByRole("combobox", { name: "Work arrangement" }).selectOption("remote");
  await profile.getByLabel("I’ve reviewed these details").check();
  await profile.getByRole("button", { name: "Save profile" }).click();
  await expect(profile.getByText("Profile and preferences saved.")).toBeVisible();
  await page.reload();
  await expect(profile.getByRole("combobox", { name: "Work arrangement" })).toHaveValue("remote");
  await expect(profile.getByText("Reviewed by you")).toBeVisible();

  const pendingDownload = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export data", exact: true }).click();
  const exported = await pendingDownload;
  expect(exported.suggestedFilename()).toBe("folio-account-export.json");
  const records = JSON.parse(await readFile(await exported.path(), "utf8"));
  expect(records.profile).toEqual([expect.objectContaining({ work_mode: "remote" })]);
  expect(records.jobs).toEqual([expect.objectContaining({ title: "Platform Engineer" })]);
  expect(records).not.toHaveProperty("integration_secrets");

  await page.getByRole("button", { name: "Delete account", exact: true }).click();
  await page.getByRole("textbox", { name: "Type DELETE to confirm" }).fill("DELETE");
  await page.getByRole("button", { name: "Permanently delete account" }).click();
  await page.waitForURL("/");
  await page.goto("/settings");
  await page.getByLabel("Email address").fill(credentials.email);
  await page.getByLabel("Password", { exact: true }).fill(credentials.password);
  await page.getByRole("main").getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Email or password is incorrect.");
});
