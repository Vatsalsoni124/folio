import { randomUUID } from "node:crypto";
import { expect, type Page } from "@playwright/test";

export function localCredentials() {
  return { email: `folio-${randomUUID()}@example.com`, password: "A separate test passphrase 34." };
}

export async function createLocalAccount(page: Page, origin?: string) {
  const credentials = localCredentials();
  const path = "/api/auth/signup";
  const response = await page.request.post(origin ? new URL(path, origin).href : path, { data: credentials });
  expect(response.status()).toBe(201);
  return credentials;
}
