import { validateEmployeeRecord, joiningDateLimits, serverAddEmployeeErrors } from "../../../../utils/addEmployeeForm";
import { RefreshBar, TableSkeleton } from "../../../../components/LoadingSkeletons";
import { useState, useEffect, useMemo } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { keys } from "../../../../service/queryKeys";
import { useNavigate } from "react-router-dom";
import HRPage from "../../../../components/HRPage";
import EmployeeBulkActions from "../../../../components/EmployeeBulkActions";
import useDebouncedValue from "../../../../hooks/useDebouncedValue";
import { getEmployees, getDepartments, createEmployee, updateEmployee, deleteEmployee, getEmployeeById, importEmployees, downloadImportTemplate } from "../../../../service/employee";
import { resetPassword } from "../../../../service/userService";
import { User, Edit, Trash2, Plus, Search, Filter, X, CheckCircle, AlertCircle, RefreshCw, ChevronDown, ChevronUp, Eye, UserCheck, UserX, FileText, Unlock, Upload, Download } from "lucide-react";
import { formatDate } from "../../../../utils/dateTime";
import SubNav from "./EmployeeManagementTabs";
import StructureInput from "../../../../components/StructureInput";
import useOwnEmploymentTypes from "../../../../hooks/useOwnEmploymentTypes";
import { typeChoice, typeChoices } from "../../../../utils/employmentTypes";




const STATUS_COLORS = {
  active: "bg-green-100 text-green-800",
  inactive: "bg-red-100 text-red-800",
  on_leave: "bg-yellow-100 text-yellow-800",
  terminated: "bg-gray-100 text-gray-800",
  resigned: "bg-orange-100 text-orange-800",
};

const STATUS_OPTIONS = [
  { value: "active", label: "Active" },
  { value: "inactive", label: "Inactive" },
  { value: "on_leave", label: "On Leave" },
  { value: "terminated", label: "Terminated" },
  { value: "resigned", label: "Resigned" },
];

// HR Admin BUG-9: the Add / Edit Employee form's layout pieces. Module level, so a field never remounts while typing.
export const empInputClass = (bad) =>
  `w-full rounded-xl border px-3 py-2 text-sm text-slate-800 transition-colors focus:outline-none focus:ring-2 ${bad ? "border-rose-300 bg-rose-50/40 focus:ring-rose-200" : "border-slate-200 bg-white focus:border-blue-400 focus:ring-blue-100"}`;
function EmpSection({ title, children }) {
  return (
    <fieldset className="rounded-2xl border border-slate-200 p-4">
      <legend className="px-1 text-xs font-bold uppercase tracking-wide text-slate-500">{title}</legend>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">{children}</div>
    </fieldset>
  );
}
function EmpField({ label, required, name, error, hint, children }) {
  return (
    <div>
      <label htmlFor={`emp-${name}`} className="mb-1 block text-sm font-medium text-slate-700">
        {label}{required && <span className="text-rose-600"> *</span>}
      </label>
      {children}
      {error ? <p id={`emp-${name}-error`} className="mt-1 text-xs text-rose-600">{error}</p>
        : hint ? <p className="mt-1 text-xs text-slate-400">{hint}</p> : null}
    </div>
  );
}

const ROW_ACTION = "inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-transparent transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400";

const EMPLOYMENT_TYPE_OPTIONS = [
  { value: "full_time", label: "Full Time" },
  { value: "part_time", label: "Part Time" },
  { value: "contract", label: "Contract" },
  { value: "intern", label: "Intern" },
  { value: "probation", label: "Probation" },
];

const DEPARTMENT_COLORS = [
  "bg-blue-500", "bg-green-500", "bg-blue-500", "bg-orange-500",
  "bg-red-500", "bg-teal-500", "bg-cyan-500", "bg-blue-500",
];

const ITEMS_PER_PAGE = 10;

const initialForm = {
  first_name: "",
  last_name: "",
  email: "",
  password: "",
  phone: "",
  job_title: "",
  employment_type: "full_time",
  employment_type_key: "",
  status: "active",
  department_id: "",
  reporting_manager_id: "",
  basic_salary: "",
  ctc: "",
  date_of_joining: "",
  confirmation_date: "",
  work_email: "",
  personal_email: "",
  company: "",
  business_unit: "",
  division: "",
  team: "",
  current_address: "",
  permanent_address: "",
  city: "",
  state: "",
  country: "",
  pincode: "",
  address: "",
};

export default function Employees() {
  const navigate = useNavigate();
  const [actionError, setError] = useState(null);       // errors from actions (delete, import, export...)
  const [hiddenListError, setHiddenListError] = useState(0);
  const [search, setSearch] = useState("");
  // HR Admin BUG-5: My Organization's "Active employees" card opens this list already filtered (?status=active)
  const [statusFilter, setStatusFilter] = useState(() => {
    const wanted = new URLSearchParams(typeof window !== "undefined" ? window.location.search : "").get("status") || "";
    return STATUS_OPTIONS.some((o) => o.value === wanted) ? wanted : "";
  });
  const [departmentFilter, setDepartmentFilter] = useState("");
  const [employmentTypeFilter, setEmploymentTypeFilter] = useState("");
  const [currentPage, setCurrentPage] = useState(1);
  const [showModal, setShowModal] = useState(false);
  const [editId, setEditId] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [formData, setFormData] = useState({ ...initialForm });
  const [formErrors, setFormErrors] = useState({});
  const [expandedId, setExpandedId] = useState(null);
  const [exporting, setExporting] = useState(false);
  const [resetPwdResult, setResetPwdResult] = useState(null);
  const [newLogin, setNewLogin] = useState(null);      // the one-time login of the person just added
  const [showResetPwd, setShowResetPwd] = useState(false);
  const [showImportModal, setShowImportModal] = useState(false);
  const [importFile, setImportFile] = useState(null);
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState(null);

  // The directory page is a cached query keyed by its filters: going back to a page already seen is instant, and while
  // the next page or filter loads the current rows stay on screen. The lookup lists are cached on their own.
  const qc = useQueryClient();
  // the list asks the server once typing pauses, not on every key
  const searchTerm = useDebouncedValue(search.trim(), 300);
  const listParams = { page: currentPage, per_page: ITEMS_PER_PAGE, search: searchTerm, status: statusFilter, department_id: departmentFilter, employment_type: employmentTypeFilter };
  const listQuery = useQuery({
    queryKey: keys.hr.employees.list(listParams),
    queryFn: ({ signal }) => getEmployees(listParams, { signal }),
    placeholderData: keepPreviousData,
  });
  const asList = (v) => (Array.isArray(v) ? v : v?.items || v?.data || []);
  const deptList = asList(useQuery({ queryKey: keys.hr.departments(), queryFn: ({ signal }) => getDepartments({ signal }), staleTime: 5 * 60_000 }).data);
  const ownTypes = useOwnEmploymentTypes(showModal);          // the organization's own employment types (Company Profile)
  // the reporting-manager picker: offboarded people (left, or exit approved) are never offered
  // only fetched once the add / edit form is opened — the list page itself never needs 200 people
  const managerList = useQuery({ queryKey: keys.hr.employees.list({ per_page: 200, selectable: true }), queryFn: ({ signal }) => getEmployees({ per_page: 200, selectable: true }, { signal }), enabled: showModal, staleTime: 2 * 60_000 }).data?.items || [];
  const employees = listQuery.data?.items || [];
  const total = listQuery.data?.total || 0;
  const loading = listQuery.isPending;
  const listError = listQuery.isError && listQuery.errorUpdatedAt !== hiddenListError ? (listQuery.error?.message || "Failed to load employees") : null;
  const error = actionError || listError;
  const dismissError = () => { setError(null); setHiddenListError(listQuery.errorUpdatedAt); };
  // any change to the directory also changes the HR dashboard figures, so refresh the whole HR family
  const fetchEmployees = () => qc.invalidateQueries({ queryKey: keys.hr.all });

  const departments = useMemo(() => {
    return deptList.map((d) => ({ id: d.id, name: d.name }));
  }, [deptList]);

  const totalPages = Math.max(1, Math.ceil(total / ITEMS_PER_PAGE));
  const safePage = Math.min(currentPage, totalPages);

  useEffect(() => {
    if (currentPage > totalPages) setCurrentPage(totalPages);
  }, [totalPages, currentPage]);

  const resetForm = () => {
    setFormData({ ...initialForm });
    setFormErrors({});
    setEditId(null);
  };

  const formatVal = (val) => (val !== null && val !== undefined && val !== "") ? val : "N/A";
  const fmtDate = (d) => {
    if (!d) return "N/A";
    const dt = new Date(d);
    if (isNaN(dt.getTime())) return d;
    return dt.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
  };

  const openCreate = () => {
    resetForm();
    setShowModal(true);
  };

  const openView = (id) => {
    navigate(`/zoiko-hr/employee-management/employees/${id}`);
  };

  const openEdit = async (employee) => {
    setEditId(employee.id);
    try {
      const fullEmployee = await getEmployeeById(employee.id);
      const fe = fullEmployee;
      setFormData({
        first_name: fe.firstName || fe.first_name || "",
        last_name: fe.lastName || fe.last_name || "",
        email: fe.email || "",
        password: "",
        phone: fe.phone || "",
        job_title: fe.jobTitle || fe.job_title || "",
        employment_type: fe.employmentType || fe.employment_type || "full_time",
        status: fe.status || "active",
        department_id: fe.departmentId || fe.department_id ? String(fe.departmentId || fe.department_id) : "",
        employment_type_key: fe.employmentTypeKey || fe.employment_type_key || "",
        reporting_manager_id: fe.reportingManagerId || fe.reporting_manager_id ? String(fe.reportingManagerId || fe.reporting_manager_id) : "",
        basic_salary: fe.basicSalary || fe.basic_salary ? String(fe.basicSalary || fe.basic_salary) : "",
        ctc: fe.ctc ? String(fe.ctc) : "",
        date_of_joining: fe.dateOfJoining || fe.date_of_joining || "",
        confirmation_date: fe.confirmationDate || fe.confirmation_date || "",
        work_email: fe.workEmail || fe.work_email || "",
        personal_email: fe.personalEmail || fe.personal_email || "",
        company: fe.company || "",
        business_unit: fe.businessUnit || fe.business_unit || "",
        division: fe.division || "",
        team: fe.team || "",
        current_address: fe.currentAddress || fe.current_address || "",
        permanent_address: fe.permanentAddress || fe.permanent_address || "",
        city: fe.city || "",
        state: fe.state || "",
        country: fe.country || "",
        pincode: fe.pincode || "",
        address: fullEmployee.address || "",
      });
    } catch (err) {
      setFormErrors({ submit: err.message || "Failed to load employee details" });
    }
    setFormErrors({});
    setShowModal(true);
  };

  // HR Admin BUG-9: every field is checked with the server's rules, when you leave it and again on save
  const validate = () => {
    const errors = validateEmployeeRecord(formData, { editing: !!editId });
    setFormErrors(errors);
    if (Object.keys(errors).length) {
      setTimeout(() => document.querySelector("#employee-record-form [aria-invalid='true']")?.focus(), 0);
    }
    return Object.keys(errors).length === 0;
  };
  // what to re-check when a field is left: the field itself, plus the fields whose rule depends on it
  const RELATED = { date_of_joining: ["confirmation_date"], confirmation_date: ["date_of_joining"], basic_salary: ["ctc"], ctc: ["basic_salary"],
    country: ["state", "pincode", "phone"] };
  const checkField = (name) => () => {
    const all = validateEmployeeRecord(formData, { editing: !!editId });
    setFormErrors((prev) => {
      const next = { ...prev };
      for (const key of [name, ...(RELATED[name] || [])]) {
        // a related field is only re-judged once something has been typed into it
        if (key !== name && !String(formData[key] ?? "").trim() && !prev[key]) continue;
        next[key] = all[key];
      }
      return next;
    });
  };
  const setField = (name) => (e) => {
    const value = e.target.value;
    setFormData((prev) => ({ ...prev, [name]: value }));
    setFormErrors((prev) => (prev[name] ? { ...prev, [name]: undefined } : prev));
  };
  const setText = (name) => (value) => setField(name)({ target: { value } });
  const fieldProps = (name, extra = {}) => ({
    id: `emp-${name}`, name, value: formData[name] ?? "", onChange: setField(name), onBlur: checkField(name),
    "aria-invalid": formErrors[name] ? "true" : "false", "aria-describedby": formErrors[name] ? `emp-${name}-error` : undefined,
    className: empInputClass(!!formErrors[name]), ...extra,
  });

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!validate()) return;
    setSubmitting(true);
    try {
      const payload = {
        first_name: formData.first_name.trim(),
        last_name: formData.last_name.trim(),
        email: formData.email.trim(),
        phone: formData.phone.trim() || null,
        job_title: formData.job_title.trim(),
        employment_type: formData.employment_type,
        ...(ownTypes.length ? { employment_type_key: formData.employment_type_key || null } : {}),
        status: formData.status,
        department_id: formData.department_id ? Number(formData.department_id) : null,
        reporting_manager_id: formData.reporting_manager_id ? Number(formData.reporting_manager_id) : null,
        basic_salary: formData.basic_salary ? Number(formData.basic_salary) : null,
        ctc: formData.ctc ? Number(formData.ctc) : null,
        date_of_joining: formData.date_of_joining || null,
        confirmation_date: formData.confirmation_date || null,
        work_email: formData.work_email.trim() || null,
        personal_email: formData.personal_email.trim() || null,
        company: formData.company.trim() || null,
        business_unit: formData.business_unit.trim() || null,
        division: formData.division.trim() || null,
        team: formData.team.trim() || null,
        current_address: formData.current_address.trim() || null,
        permanent_address: formData.permanent_address.trim() || null,
        city: formData.city.trim() || null,
        state: formData.state.trim() || null,
        country: formData.country.trim() || null,
        pincode: formData.pincode.trim() || null,
        address: formData.address.trim() || null,
      };
      if (editId) {
        await updateEmployee(editId, payload);
      } else {
        const created = await createEmployee(payload);
        const temp = created?.temporaryPassword || created?.temporary_password;
        if (temp) setNewLogin({ name: `${payload.first_name} ${payload.last_name}`.trim(), email: created?.email || payload.email, password: temp });
      }
      setShowModal(false);
      resetForm();
      await fetchEmployees();
    } catch (err) {
      const { fieldErrors, message } = serverAddEmployeeErrors(err);
      setFormErrors({ ...fieldErrors, ...(message ? { submit: message || "Failed to save employee" } : {}) });
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id, status) => {
    const isActive = status === "active";
    if (!window.confirm(isActive ? "Deactivate this employee? They will be marked as terminated." : "Delete this employee? This action cannot be undone.")) return;
    try {
      await deleteEmployee(id);
      setError(null);
      await fetchEmployees();
    } catch (err) {
      setError(err.message || "Failed to delete employee");
    }
  };

  const handleResetPassword = async (id) => {
    if (!window.confirm("Reset password for this employee? A new temporary password will be generated.")) return;
    try {
      const res = await resetPassword(id);
      setResetPwdResult(res.temporary_password || null);
      setShowResetPwd(true);
    } catch (err) {
      setError(err.response?.data?.detail || err.message || "Failed to reset password");
    }
  };

  const handleExport = () => {
    setExporting(true);
    try {
      const headers = ["Employee ID", "Employee Code", "First Name", "Last Name", "Email", "Phone", "Job Title", "Department", "Employment Type", "Status", "Joining Date", "Basic Salary"];
      const rows = employees.map((e) => [
        e.employeeId || e.employee_id || "",
        e.employeeCode || e.employee_code || "",
        e.firstName || e.first_name || "",
        e.lastName || e.last_name || "",
        e.email || "",
        e.phone || "",
        e.jobTitle || e.job_title || "",
        e.departmentName || e.department?.name || "",
        EMPLOYMENT_TYPE_OPTIONS.find((opt) => opt.value === (e.employmentType || e.employment_type))?.label || e.employmentType || e.employment_type || "",
        STATUS_OPTIONS.find((opt) => opt.value === e.status)?.label || e.status || "",
        e.dateOfJoining || e.date_of_joining || "",
        e.basicSalary || e.basic_salary || "",
      ]);
      const csv = [headers.join(","), ...rows.map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(","))].join("\n");
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `employees-export-${new Date().toISOString().split("T")[0]}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message || "Failed to export employees");
    } finally {
      setExporting(false);
    }
  };

  const handleImport = async () => {
    if (!importFile) return;
    setImporting(true);
    setImportResult(null);
    try {
      const result = await importEmployees(importFile);
      setImportResult(result);
      await fetchEmployees();
    } catch (err) {
      setError(err.message || "Import failed");
      setShowImportModal(false);
    } finally {
      setImporting(false);
      setImportFile(null);
    }
  };

  const handleDownloadTemplate = async () => {
    try {
      await downloadImportTemplate();
    } catch (err) {
      setError(err.message || "Failed to download template");
    }
  };

  const handleDownloadErrorReport = () => {
    if (!importResult?.errors?.length) return;
    const headers = ["Row", "Employee ID", "Email", "Field", "Error"];
    const rows = importResult.errors.map((e) => [e.row, e.employee_id || "", e.email || "", e.field || "", e.error]);
    const csv = [headers.join(","), ...rows.map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(","))].join("\n");
    const blob = new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `import-errors-${new Date().toISOString().split("T")[0]}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleBulkImport = async () => {
    await fetchEmployees();
  };

  const stats = useMemo(() => {
    const total = employees.length;
    const active = employees.filter((e) => e.status === "active").length;
    const onLeave = employees.filter((e) => e.status === "on_leave").length;
    const resigned = employees.filter((e) => e.status === "resigned").length;
    const terminated = employees.filter((e) => e.status === "terminated").length;
    const inactive = employees.filter((e) => e.status === "inactive").length;
    return { total, active, onLeave, resigned, terminated, inactive };
  }, [employees]);

  if (loading && employees.length === 0) {
    return (
      <HRPage title="Employees" subtitle="Manage employee directory and records.">
        <SubNav />
        <div className="rounded-2xl border border-slate-200"><TableSkeleton rows={8} label="Loading employees" /></div>
      </HRPage>
    );
  }

  return (
    <HRPage title="Employees" subtitle="Manage employee directory and records.">
      <SubNav />
      <RefreshBar active={listQuery.isFetching && !loading} />

      {error && (
        <div className="mb-4 px-4 py-3 bg-red-50 border border-red-200 text-red-700 rounded-lg flex justify-between items-center">
          <span>{error}</span>
          <button onClick={dismissError} className="text-red-500 hover:text-red-700 font-bold">&times;</button>
        </div>
      )}

      <div className="space-y-6">
        <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-3">
          <div className="bg-white rounded-xl border border-gray-100 shadow-sm px-3 py-2">
            <p className="text-xs text-gray-400">Total</p>
            <p className="text-lg font-bold text-gray-800">{stats.total}</p>
          </div>
          <div className="bg-white rounded-xl border border-gray-100 shadow-sm px-3 py-2">
            <p className="text-xs text-gray-400">Active</p>
            <p className="text-lg font-bold text-green-600">{stats.active}</p>
          </div>
          <div className="bg-white rounded-xl border border-gray-100 shadow-sm px-3 py-2">
            <p className="text-xs text-gray-400">On Leave</p>
            <p className="text-lg font-bold text-yellow-600">{stats.onLeave}</p>
          </div>
          <div className="bg-white rounded-xl border border-gray-100 shadow-sm px-3 py-2">
            <p className="text-xs text-gray-400">Inactive</p>
            <p className="text-lg font-bold text-red-600">{stats.inactive}</p>
          </div>
          <div className="bg-white rounded-xl border border-gray-100 shadow-sm px-3 py-2">
            <p className="text-xs text-gray-400">Resigned</p>
            <p className="text-lg font-bold text-orange-600">{stats.resigned || 0}</p>
          </div>
          <div className="bg-white rounded-xl border border-gray-100 shadow-sm px-3 py-2">
            <p className="text-xs text-gray-400">Terminated</p>
            <p className="text-lg font-bold text-gray-600">{stats.terminated || 0}</p>
          </div>
        </div>

        <div className="flex flex-wrap justify-between items-center gap-4">
          <div className="flex flex-wrap gap-3">
            <div className="relative">
              <input
                type="text"
                placeholder="Search by name, email, Employee ID, code..."
                value={search}
                onChange={(e) => { setSearch(e.target.value); setCurrentPage(1); }}
                className="border border-gray-200 rounded-lg px-3 py-2 text-sm w-56 focus:outline-none focus:ring-2 focus:ring-blue-500 pl-8"
              />
              <Search className="absolute left-2 top-2.5 w-4 h-4 text-gray-400" />
            </div>
            <div className="relative">
              <select
                value={statusFilter}
                onChange={(e) => { setStatusFilter(e.target.value); setCurrentPage(1); }}
                className="border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 appearance-none pr-8"
              >
                <option value="">All Statuses</option>
                {STATUS_OPTIONS.map((s) => (
                  <option key={s.value} value={s.value}>{s.label}</option>
                ))}
              </select>
              <ChevronDown className="absolute right-2 top-2.5 w-4 h-4 text-gray-400" />
            </div>
            <div className="relative">
              <select
                value={departmentFilter}
                onChange={(e) => { setDepartmentFilter(e.target.value); setCurrentPage(1); }}
                className="border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 appearance-none pr-8"
              >
                <option value="">All Departments</option>
                {departments.map((d) => (
                  <option key={d.id} value={d.id}>{d.name || `Dept #${d.id}`}</option>
                ))}
              </select>
              <ChevronDown className="absolute right-2 top-2.5 w-4 h-4 text-gray-400" />
            </div>
            <div className="relative">
              <select
                value={employmentTypeFilter}
                onChange={(e) => { setEmploymentTypeFilter(e.target.value); setCurrentPage(1); }}
                className="border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 appearance-none pr-8"
              >
                <option value="">All Types</option>
                {EMPLOYMENT_TYPE_OPTIONS.map((t) => (
                  <option key={t.value} value={t.value}>{t.label}</option>
                ))}
              </select>
              <ChevronDown className="absolute right-2 top-2.5 w-4 h-4 text-gray-400" />
            </div>
          </div>
          <div className="flex gap-2">
            <EmployeeBulkActions
              employees={employees}
              onImport={handleBulkImport}
            />
            <button onClick={openCreate} className="bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium px-4 py-2 rounded-lg transition-colors flex items-center gap-2">
              <Plus className="w-4 h-4" /> Add Employee
            </button>
          </div>
        </div>

        {employees.length === 0 && !loading ? (
          <div className="text-center py-16 bg-white rounded-xl border border-gray-100 shadow-sm">
            <p className="text-gray-500 font-medium">
              {employees.length === 0 ? "No employees found yet." : "No employees match your search."}
            </p>
          </div>
        ) : (
          <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-gray-50 border-b border-gray-100">
                  <tr>
                    <th className="w-8 px-2 py-3"></th>
                    <th className="text-left px-3 py-3 font-semibold text-gray-600">Employee ID</th>
                    <th className="text-left px-3 py-3 font-semibold text-gray-600">Employee Name</th>
                    <th className="text-left px-3 py-3 font-semibold text-gray-600">Email</th>
                    <th className="text-left px-3 py-3 font-semibold text-gray-600">Position</th>
                    <th className="text-left px-3 py-3 font-semibold text-gray-600">Department</th>
                    <th className="text-left px-3 py-3 font-semibold text-gray-600">Type</th>
                    <th className="text-left px-3 py-3 font-semibold text-gray-600">Status</th>
                    <th className="text-left px-3 py-3 font-semibold text-gray-600">Joined</th>
                    <th className="text-right px-3 py-3 font-semibold text-gray-600 whitespace-nowrap min-w-[170px]">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-50">
                  {employees.map((e) => (
                    <tr key={e.id} className="hover:bg-gray-50 transition-colors">
                      <td className="px-2 py-3">
                        <button
                          onClick={() => setExpandedId(expandedId === e.id ? null : e.id)}
                          className="text-gray-400 hover:text-gray-600 text-xs"
                        >
                          {expandedId === e.id ? "▼" : "▶"}
                        </button>
                      </td>
                      <td className="px-3 py-3">
                        <span className="text-xs font-mono font-bold text-blue-600 bg-blue-50 px-2 py-1 rounded-md">{e.employeeId || e.employee_id}</span>
                      </td>
                      <td className="px-3 py-3">
                        <p className="text-sm font-medium text-gray-900">{(e.firstName || e.first_name)
                          ? `${e.firstName || e.first_name} ${e.lastName || e.last_name || ""}`.trim()
                          : e.employeeCode || e.employee_code || "N/A"}</p>
                      </td>
                      <td className="px-3 py-3">
                        <p className="text-sm text-gray-700">{e.email}</p>
                        <p className="text-xs text-gray-500">{e.phone}</p>
                      </td>
                      <td className="px-3 py-3">
                        <p className="text-sm text-gray-700 font-medium">{e.jobTitle || e.job_title}</p>
                      </td>
                      <td className="px-3 py-3">
                        <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium ${DEPARTMENT_COLORS[(e.departmentId || e.department_id || 0) % DEPARTMENT_COLORS.length]} text-white`}>{e.departmentName || e.department?.name || "-"}</span>
                      </td>
                      <td className="px-3 py-3">
                        <span className="text-xs text-gray-600">{EMPLOYMENT_TYPE_OPTIONS.find((opt) => opt.value === (e.employmentType || e.employment_type))?.label || e.employmentType || e.employment_type}</span>
                      </td>
                      <td className="px-3 py-3">
                        <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_COLORS[e.status] || ""}`}>{STATUS_OPTIONS.find((opt) => opt.value === e.status)?.label || e.status}</span>
                      </td>
                      <td className="px-3 py-3">
                        <p className="text-xs text-gray-500">{(e.dateOfJoining || e.date_of_joining) ? formatDate(e.dateOfJoining || e.date_of_joining) : "-"}</p>
                      </td>
                      <td className="px-3 py-3 text-right">
                        {/* HR Admin BUG-10: one row of evenly spaced 32px buttons; Delete is set apart so it is not hit by mistake */}
                        <div className="flex flex-nowrap items-center justify-end gap-1.5">
                          <button type="button" onClick={() => openView(e.id)} className={ROW_ACTION + " text-blue-600 hover:bg-blue-50 hover:border-blue-200"} title="View" aria-label={`View ${e.first_name || ""} ${e.last_name || ""}`.trim()}>
                            <Eye className="h-4 w-4" />
                          </button>
                          <button type="button" onClick={() => openEdit(e)} className={ROW_ACTION + " text-emerald-600 hover:bg-emerald-50 hover:border-emerald-200"} title="Edit" aria-label={`Edit ${e.first_name || ""} ${e.last_name || ""}`.trim()}>
                            <Edit className="h-4 w-4" />
                          </button>
                          <button type="button" onClick={() => handleResetPassword(e.id)} className={ROW_ACTION + " text-amber-600 hover:bg-amber-50 hover:border-amber-200"} title="Reset password" aria-label="Reset password">
                            <Unlock className="h-4 w-4" />
                          </button>
                          <span className="mx-0.5 h-5 w-px bg-gray-200" aria-hidden="true" />
                          <button type="button" onClick={() => handleDelete(e.id, e.status)} className={ROW_ACTION + " text-rose-500 hover:bg-rose-50 hover:border-rose-200"}
                            title={e.status === "active" ? "Deactivate" : "Delete"} aria-label={e.status === "active" ? "Deactivate" : "Delete"}>
                            {e.status === "active" ? <Trash2 className="h-4 w-4" /> : <X className="h-4 w-4" />}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {totalPages > 1 && (
              <div className="flex justify-between items-center px-6 py-3 border-t border-gray-100">
                <span className="text-xs text-gray-400">Page {safePage} of {totalPages}</span>
                <div className="flex gap-1">
                  <button onClick={() => setCurrentPage((p) => Math.max(1, p - 1))} disabled={safePage <= 1} className="px-3 py-1 text-xs border border-gray-200 rounded disabled:opacity-40 hover:bg-gray-50">Prev</button>
                  {Array.from({ length: totalPages }, (_, i) => i + 1).map((p) => (
                    <button key={p} onClick={() => setCurrentPage(p)} className={`px-3 py-1 text-xs border rounded ${p === safePage ? "bg-blue-600 text-white border-blue-600" : "border-gray-200 hover:bg-gray-50"}`}>{p}</button>
                  ))}
                  <button onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))} disabled={safePage >= totalPages} className="px-3 py-1 text-xs border border-gray-200 rounded disabled:opacity-40 hover:bg-gray-50">Next</button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm" role="dialog" aria-modal="true" aria-labelledby="employee-record-title">
          <div className="flex max-h-[92vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
            <div className="flex items-start justify-between gap-4 border-b border-slate-100 bg-gradient-to-r from-slate-50 to-blue-50/60 px-6 py-4">
              <div className="flex items-center gap-3">
                <span className="grid h-10 w-10 place-items-center rounded-xl bg-blue-600 text-white shadow-sm"><User className="h-5 w-5" aria-hidden="true" /></span>
                <div>
                  <h2 id="employee-record-title" className="text-lg font-bold text-slate-900">{editId ? "Edit employee" : "Add new employee"}</h2>
                  <p className="text-xs text-slate-500">Fields marked <span className="text-rose-600">*</span> are required.</p>
                </div>
              </div>
              <button type="button" onClick={() => { setShowModal(false); resetForm(); }} aria-label="Close"
                className="rounded-lg p-1.5 text-slate-400 hover:bg-white hover:text-slate-700"><X className="h-5 w-5" /></button>
            </div>
            <form id="employee-record-form" onSubmit={handleSubmit} noValidate className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
              {formErrors.submit && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-700">{formErrors.submit}</div>}

              <EmpSection title="Identity">
                <EmpField label="First name" required name="first_name" error={formErrors.first_name}><input type="text" placeholder="e.g. Aarav" {...fieldProps("first_name")} /></EmpField>
                <EmpField label="Last name" required name="last_name" error={formErrors.last_name}><input type="text" placeholder="e.g. Sharma" {...fieldProps("last_name")} /></EmpField>
              </EmpSection>

              <EmpSection title="Contact">
                <EmpField label="Email (login)" required name="email" error={formErrors.email}><input type="email" placeholder="name@company.com" {...fieldProps("email")} /></EmpField>
                <EmpField label="Work email" name="work_email" error={formErrors.work_email}><input type="email" placeholder="Optional" {...fieldProps("work_email")} /></EmpField>
                <EmpField label="Personal email" name="personal_email" error={formErrors.personal_email}><input type="email" placeholder="Optional" {...fieldProps("personal_email")} /></EmpField>
                <EmpField label="Phone" name="phone" error={formErrors.phone} hint="Include the country code, e.g. +91 98765 43210"><input type="tel" placeholder="+91 98765 43210" {...fieldProps("phone")} /></EmpField>
              </EmpSection>

              <EmpSection title="Employment">
                <EmpField label="Job title" required name="job_title" error={formErrors.job_title}><StructureInput kind="position" placeholder="e.g. Software Engineer" {...fieldProps("job_title")} onChange={setText("job_title")} invalid={!!formErrors.job_title} /></EmpField>
                <EmpField label="Employment type" name="employment_type">
                  {ownTypes.length > 0 ? (
                    <select {...fieldProps("employment_type")} value={formData.employment_type_key || (formData.employment_type === "probation" ? "probation" : "")}
                      onChange={(e) => setFormData((p) => ({ ...p, ...typeChoice(ownTypes, e.target.value, p.employment_type) }))}>
                      <option value="">{editId && formData.employment_type !== "probation" ? `${EMPLOYMENT_TYPE_OPTIONS.find((o) => o.value === formData.employment_type)?.label || "Not set"} (choose your employment type)` : "Full Time (default)"}</option>
                      {typeChoices(ownTypes, formData.employment_type_key).map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                      <option value="probation">On probation</option>
                    </select>
                  ) : (
                    <select {...fieldProps("employment_type")}>{EMPLOYMENT_TYPE_OPTIONS.map((opt) => <option key={opt.value} value={opt.value}>{opt.label}</option>)}</select>
                  )}
                </EmpField>
                <EmpField label="Status" name="status">
                  <select {...fieldProps("status")}>{STATUS_OPTIONS.map((opt) => <option key={opt.value} value={opt.value}>{opt.label}</option>)}</select>
                </EmpField>
                <EmpField label="Department" name="department_id">
                  <select {...fieldProps("department_id")}><option value="">Select department</option>{deptList.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
                </EmpField>
                <EmpField label="Reporting manager" name="reporting_manager_id">
                  <select {...fieldProps("reporting_manager_id")}>
                    <option value="">None</option>
                    {managerList.filter((m) => m.id !== editId).map((m) => <option key={m.id} value={m.id}>{m.first_name} {m.last_name} ({m.employee_code})</option>)}
                  </select>
                </EmpField>
                <EmpField label="Joining date" required={!editId} name="date_of_joining" error={formErrors.date_of_joining}>
                  <input type="date" {...joiningDateLimits()} {...fieldProps("date_of_joining")} />
                </EmpField>
                <EmpField label="Confirmation date" name="confirmation_date" error={formErrors.confirmation_date} hint="On or after the joining date">
                  <input type="date" {...joiningDateLimits()} min={formData.date_of_joining || joiningDateLimits().min} {...fieldProps("confirmation_date")} />
                </EmpField>
              </EmpSection>

              <EmpSection title="Organization">
                <EmpField label="Company" name="company" error={formErrors.company}><input type="text" placeholder="e.g. Northwind Traders" {...fieldProps("company")} /></EmpField>
                <EmpField label="Business unit" name="business_unit" error={formErrors.business_unit}><input type="text" placeholder="e.g. Enterprise" {...fieldProps("business_unit")} /></EmpField>
                <EmpField label="Division" name="division" error={formErrors.division}><input type="text" placeholder="e.g. Engineering" {...fieldProps("division")} /></EmpField>
                <EmpField label="Team" name="team" error={formErrors.team}><StructureInput kind="team" placeholder="e.g. Frontend" {...fieldProps("team")} onChange={setText("team")} invalid={!!formErrors.team} /></EmpField>
              </EmpSection>

              <EmpSection title="Compensation">
                <EmpField label="Basic salary (per month)" name="basic_salary" error={formErrors.basic_salary}>
                  <input type="number" inputMode="decimal" min="0" step="0.01" placeholder="e.g. 25000" {...fieldProps("basic_salary")} />
                </EmpField>
                <EmpField label="CTC (per year)" name="ctc" error={formErrors.ctc} hint="Total yearly cost to company">
                  <input type="number" inputMode="decimal" min="0" step="0.01" placeholder="e.g. 360000" {...fieldProps("ctc")} />
                </EmpField>
              </EmpSection>

              <EmpSection title="Address">
                <EmpField label="Current address" name="current_address" error={formErrors.current_address}><textarea rows={2} placeholder="e.g. 12 MG Road, Indiranagar" {...fieldProps("current_address")} /></EmpField>
                <EmpField label="Permanent address" name="permanent_address" error={formErrors.permanent_address}><textarea rows={2} placeholder="e.g. 12 MG Road, Indiranagar" {...fieldProps("permanent_address")} /></EmpField>
                <EmpField label="City" name="city" error={formErrors.city}><input type="text" placeholder="e.g. Bengaluru" {...fieldProps("city")} /></EmpField>
                <EmpField label="State" name="state" error={formErrors.state}><input type="text" placeholder="e.g. Karnataka" {...fieldProps("state")} /></EmpField>
                <EmpField label="Country" name="country" error={formErrors.country}><input type="text" placeholder="e.g. India" {...fieldProps("country")} /></EmpField>
                <EmpField label="Pincode" name="pincode" error={formErrors.pincode}><input type="text" inputMode="numeric" placeholder="e.g. 560001" {...fieldProps("pincode")} /></EmpField>
              </EmpSection>

              {!editId && (
                <p className="rounded-xl border border-blue-100 bg-blue-50 px-4 py-3 text-xs text-slate-600">
                  No password is needed. A temporary one is generated and e-mailed, and shown to you once after you save. The employee confirms their email, then chooses their own password at first sign-in.
                </p>
              )}
            </form>
            <div className="flex justify-end gap-3 border-t border-slate-100 bg-slate-50 px-6 py-4">
              <button type="button" onClick={() => { setShowModal(false); resetForm(); }} className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">Cancel</button>
              <button type="submit" form="employee-record-form" disabled={submitting} className="rounded-xl bg-blue-600 px-5 py-2 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-blue-700 disabled:bg-blue-400">
                {submitting ? "Saving..." : editId ? "Save changes" : "Create employee"}
              </button>
            </div>
          </div>
        </div>
      )}

      {newLogin && (
        <div role="dialog" aria-modal="true" aria-label="Temporary login" className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-md mx-4 p-6">
            <h2 className="text-lg font-semibold text-slate-800">{newLogin.name} has been added</h2>
            <p className="text-sm text-slate-600 mt-2">A welcome email and a confirmation link were sent to {newLogin.email}. This temporary password is shown only once; they must change it at first sign-in.</p>
            <div className="bg-slate-50 border border-slate-200 rounded-lg px-4 py-3 my-4">
              <code data-testid="temp-password" className="text-sm font-mono font-bold text-slate-800 select-all">{newLogin.password}</code>
            </div>
            <div className="flex justify-end">
              <button onClick={() => setNewLogin(null)} className="px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-lg hover:bg-blue-700">Done</button>
            </div>
          </div>
        </div>
      )}

      {showResetPwd && resetPwdResult && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-md mx-4 p-6">
            <div className="flex items-center gap-3 mb-4">
              <div className="w-10 h-10 bg-green-100 rounded-full flex items-center justify-center">
                <CheckCircle className="w-6 h-6 text-green-600" />
              </div>
              <h2 className="text-lg font-semibold text-slate-800">Password Reset Successful</h2>
            </div>
            <p className="text-sm text-slate-600 mb-4">
              Temporary password generated. Share it with the employee.
            </p>
            <div className="bg-slate-50 border border-slate-200 rounded-lg px-4 py-3 mb-4">
              <code className="text-sm font-mono font-bold text-slate-800">{resetPwdResult}</code>
            </div>
            <div className="flex justify-end">
              <button
                onClick={() => { setShowResetPwd(false); setResetPwdResult(null); }}
                className="px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-lg hover:bg-blue-700"
              >
                Done
              </button>
            </div>
          </div>
        </div>
      )}

      {showImportModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4 p-6">
            <div className="flex justify-between items-center mb-4">
              <h2 className="text-lg font-bold text-gray-800">Import Employees</h2>
              <button onClick={() => { setShowImportModal(false); setImportFile(null); }} className="text-gray-400 hover:text-gray-600 text-xl leading-none">&times;</button>
            </div>

            <div className="mb-4 p-3 bg-blue-50 border border-blue-200 rounded-lg text-sm text-blue-700">
              Upload an Excel (.xlsx, .xls) or CSV file with employee records. Columns are auto-mapped by header name.
            </div>

            <div className="mb-4">
              <label className="block text-sm font-medium text-gray-700 mb-2">Choose File</label>
              <div className="border-2 border-dashed border-gray-300 rounded-lg p-6 text-center hover:border-blue-400 transition-colors cursor-pointer" onClick={() => document.getElementById("import-file-input")?.click()}>
                {importFile ? (
                  <div>
                    <CheckCircle className="w-8 h-8 text-green-500 mx-auto mb-2" />
                    <p className="text-sm font-medium text-gray-700">{importFile.name}</p>
                    <p className="text-xs text-gray-500">{(importFile.size / 1024).toFixed(1)} KB</p>
                  </div>
                ) : (
                  <div>
                    <Upload className="w-8 h-8 text-gray-400 mx-auto mb-2" />
                    <p className="text-sm text-gray-500">Click to select or drag & drop a file</p>
                    <p className="text-xs text-gray-400 mt-1">.xlsx, .xls, or .csv</p>
                  </div>
                )}
              </div>
              <input id="import-file-input" type="file" accept=".xlsx,.xls,.csv" className="hidden" onChange={(e) => setImportFile(e.target.files[0] || null)} />
            </div>

            <div className="flex justify-between items-center">
              <button onClick={handleDownloadTemplate} className="text-blue-600 hover:text-blue-800 text-sm font-medium flex items-center gap-1">
                <Download className="w-4 h-4" /> Download Template
              </button>
              <div className="flex gap-2">
                <button onClick={() => { setShowImportModal(false); setImportFile(null); }} className="px-4 py-2 text-sm border border-gray-200 rounded-lg hover:bg-gray-50">Cancel</button>
                <button onClick={handleImport} disabled={!importFile || importing} className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 disabled:bg-blue-400 text-white rounded-lg font-medium transition-colors">
                  {importing ? "Importing..." : "Import"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {importResult && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4 p-6">
            <div className="flex items-center gap-3 mb-4">
              <div className={`w-10 h-10 rounded-full flex items-center justify-center ${importResult.failed > 0 ? "bg-yellow-100" : "bg-green-100"}`}>
                {importResult.failed > 0 ? <AlertCircle className="w-6 h-6 text-yellow-600" /> : <CheckCircle className="w-6 h-6 text-green-600" />}
              </div>
              <h2 className="text-lg font-semibold text-slate-800">Import Complete</h2>
            </div>

            <div className="grid grid-cols-3 gap-2 mb-4">
              <div className="bg-gray-50 rounded-lg p-2 text-center">
                <p className="text-xl font-bold text-gray-800">{importResult.total_rows}</p>
                <p className="text-xs text-gray-500">Total Rows</p>
              </div>
              <div className="bg-green-50 rounded-lg p-2 text-center">
                <p className="text-xl font-bold text-green-600">{importResult.created}</p>
                <p className="text-xs text-gray-500">Employees Created</p>
              </div>
              <div className="bg-blue-50 rounded-lg p-2 text-center">
                <p className="text-xl font-bold text-blue-600">{importResult.updated}</p>
                <p className="text-xs text-gray-500">Updated</p>
              </div>
              <div className="bg-blue-50 rounded-lg p-2 text-center">
                <p className="text-xl font-bold text-blue-600">{importResult.departments_created || 0}</p>
                <p className="text-xs text-gray-500">Departments Created</p>
              </div>
              <div className="bg-blue-50 rounded-lg p-2 text-center">
                <p className="text-xl font-bold text-blue-600">{importResult.designations_created || 0}</p>
                <p className="text-xs text-gray-500">Designations Created</p>
              </div>
              <div className="bg-yellow-50 rounded-lg p-2 text-center">
                <p className="text-xl font-bold text-yellow-600">{importResult.skipped + importResult.failed}</p>
                <p className="text-xs text-gray-500">Skipped / Failed</p>
              </div>
            </div>

            {importResult.errors?.length > 0 && (
              <div className="mb-4">
                <div className="flex justify-between items-center mb-2">
                  <p className="text-sm font-medium text-red-600">{importResult.errors.length} error(s) found</p>
                  <button onClick={handleDownloadErrorReport} className="text-blue-600 hover:text-blue-800 text-xs font-medium flex items-center gap-1">
                    <Download className="w-3 h-3" /> Download Error Report
                  </button>
                </div>
                <div className="max-h-32 overflow-y-auto bg-red-50 border border-red-200 rounded-lg p-2">
                  {importResult.errors.slice(0, 20).map((err, i) => (
                    <p key={i} className="text-xs text-red-700 mb-1">Row {err.row}{err.field ? ` (${err.field})` : ""}: {err.error}</p>
                  ))}
                  {importResult.errors.length > 20 && (
                    <p className="text-xs text-gray-500 mt-1">...and {importResult.errors.length - 20} more errors</p>
                  )}
                </div>
              </div>
            )}

            <div className="flex justify-end">
              <button onClick={() => setImportResult(null)} className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg font-medium">
                Done
              </button>
            </div>
          </div>
        </div>
      )}

    </HRPage>
  );
}
