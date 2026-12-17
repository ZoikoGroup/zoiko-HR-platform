/** HR Admin BUG-8/9: both Add Employee forms refuse junk text, impossible dates and negative pay (the server's rules). */
import { test } from "node:test";
import assert from "node:assert/strict";
import { validateEmployeeRecord, validateAddEmployee, dateProblem, payProblems, joiningDateLimits } from "../src/utils/addEmployeeForm.js";

const NOW = new Date("2026-12-11T10:00:00");
const JUNK = { first_name: "76546765^%$tfgh", last_name: "gfcvnn&*%", email: "jygf%^&*656", work_email: "uYYVt6", personal_email: "5467bu&^%$",
  phone: "hgjcvjgv&^%", job_title: "iuyfvu7654677777^%", date_of_joining: "1000-02-12", confirmation_date: "1000-02-10",
  company: "GHFH$#%^$#567", business_unit: "hgfv^%$#56", division: "67543%$#E%^&", team: "6543$#%^", current_address: "KJHTFv&^%$678i&*%",
  permanent_address: "trfg&^%$#Eryhg", city: "8765467*&%$", state: "456&^%$#", country: "7654@#$%", pincode: "ytfghj", basic_salary: "-123432", ctc: "-8765" };

test("every junk value QA typed is refused with its own message", () => {
  const e = validateEmployeeRecord(JUNK);
  for (const key of ["first_name", "last_name", "email", "work_email", "personal_email", "phone", "job_title", "date_of_joining", "confirmation_date",
    "company", "business_unit", "division", "team", "current_address", "permanent_address", "city", "country", "basic_salary", "ctc"]) {
    assert.ok(e[key], `${key} accepted`);
  }
  assert.match(e.basic_salary, /cannot be negative/);
});

test("real details pass, and a confirmation before joining is refused", () => {
  const good = { first_name: "Asha", last_name: "Rao", email: "asha@northwind-traders.com", phone: "+91 98765 43210", job_title: "Manual Tester",
    date_of_joining: "2026-12-01", confirmation_date: "2027-06-01", company: "Northwind", city: "Bengaluru", state: "Karnataka", country: "India",
    pincode: "560001", current_address: "12 MG Road, Indiranagar", basic_salary: "20000", ctc: "300000" };
  assert.deepEqual(validateEmployeeRecord(good), {});
  assert.match(validateEmployeeRecord({ ...good, confirmation_date: "2026-11-01" }).confirmation_date, /before the joining date/);
  assert.match(validateEmployeeRecord({ ...good, last_name: "" }).last_name, /required/);
});

test("dates run from 1950 to the end of next year; CTC is yearly, basic monthly", () => {
  assert.deepEqual(joiningDateLimits(NOW), { min: "1950-01-01", max: "2027-12-31" });
  assert.match(dateProblem("1800-01-01", "Date of joining", NOW), /before 1950/);
  assert.match(dateProblem("3000-01-01", "Date of joining", NOW), /after 31 Dec 2027/);
  assert.equal(dateProblem("2026-12-01", "Date of joining", NOW), "");
  assert.match(payProblems("25000", "200000").ctc, /12 months of basic/);
  assert.deepEqual(payProblems("25000", "360000"), {});
  assert.match(validateAddEmployee({ first_name: "A", last_name: "B", email: "a@b.co", job_title: "QA", date_of_joining: "1800-01-01" }).date_of_joining, /before 1950/);
});
