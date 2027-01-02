/**
 * What the requisition already says about the job, for a new offer: department, hiring manager, employment type, location
 * and start date. Only empty boxes are filled; what the user typed stays.
 */
const EMPLOYMENT = new Set(["full_time", "part_time", "contract", "internship", "freelance"]);

export function offerFromRequisition(form, req, { today = "", isNew = true } = {}) {
  if (!req || !isNew) return form;
  const start = req.target_start_date ? String(req.target_start_date).slice(0, 10) : "";
  return {
    ...form,
    department_id: form.department_id || (req.department_id ? String(req.department_id) : ""),
    reporting_manager_id: form.reporting_manager_id || (req.hiring_manager_id ? String(req.hiring_manager_id) : ""),
    employment_type: form.employment_type === "full_time" && EMPLOYMENT.has(req.employment_type) ? req.employment_type : form.employment_type,
    ...(form.employment_type === "full_time" && req.employment_type_key ? { employment_type_key: req.employment_type_key } : {}),
    work_location: form.work_location || req.location || "",
    joining_date: form.joining_date || (start && start >= today ? start : ""),
  };
}

const PER_YEAR = { annual: 1, yearly: 1, monthly: 12, weekly: 52 };

/** "Above the approved budget …", or "" when it is within the budget or the two cannot be compared (the requisition's budget is per year). */
export function overBudget(pay, req) {
  const max = Number(req?.budget_max), amount = Number(pay?.amount), times = PER_YEAR[pay?.pay_period];
  if (!max || !amount || !times || pay.remuneration_type !== "salary") return "";
  if (req.currency && pay.currency && req.currency !== pay.currency) return "";
  if (amount * times <= max) return "";
  return `This is above the requisition's approved budget of ${pay.currency || ""} ${max.toLocaleString()} a year.`.replace("  ", " ");
}
