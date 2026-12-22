/** Careers page sharing: LinkedIn's share dialog gets the preview page; the LinkedIn job-post link is tagged as LinkedIn. */
import test from "node:test";
import assert from "node:assert/strict";
import { arrivalSource, linkedinApplyLink, linkedinShareUrl } from "../src/service/careersService.js";

test("Share on LinkedIn opens LinkedIn's share dialog for the job's preview page", () => {
  const share = "https://api.example.com/public/careers/acme/jobs/dev-3/share";
  assert.equal(linkedinShareUrl(share),
    "https://www.linkedin.com/sharing/share-offsite/?url=https%3A%2F%2Fapi.example.com%2Fpublic%2Fcareers%2Facme%2Fjobs%2Fdev-3%2Fshare");
});

test("the link for a LinkedIn job post counts applicants as coming from LinkedIn", () => {
  assert.equal(linkedinApplyLink("https://app.example.com/careers/acme/jobs/dev-3"), "https://app.example.com/careers/acme/jobs/dev-3?source=linkedin");
  assert.equal(linkedinApplyLink("https://app.example.com/careers/acme/jobs/dev-3?x=1"), "https://app.example.com/careers/acme/jobs/dev-3?x=1&source=linkedin");
  assert.equal(linkedinApplyLink(""), "");
});

test("the source the visitor arrived with is read from ?source= or ?utm_source=", () => {
  assert.equal(arrivalSource("?source=linkedin"), "linkedin");
  assert.equal(arrivalSource("?utm_source=indeed&utm_medium=cpc"), "indeed");
  assert.equal(arrivalSource(""), "");
});
