import { useState, useEffect, useRef } from "react";
import PasswordInput from "../../../../components/PasswordInput";
import { Lock, ShieldCheck, Shield, CheckCircle, XCircle, Loader2, AlertCircle } from "lucide-react";
import { changePassword, forgotMyPassword, getMyMfa, startMyMfa, confirmMyMfa, disableMyMfa } from "../../../../service/authService";
import EmployeePageShell from "../../../../components/employee/EmployeePageShell";

const calcStrength = (pw) => {
  if (!pw) return { score: 0, label: "", color: "" };
  let score = 0;
  if (pw.length >= 8) score++;
  if (pw.length >= 12) score++;
  if (/[A-Z]/.test(pw)) score++;
  if (/[0-9]/.test(pw)) score++;
  if (/[^A-Za-z0-9]/.test(pw)) score++;
  if (score <= 1) return { score, label: "Weak", color: "bg-red-400" };
  if (score <= 3) return { score, label: "Medium", color: "bg-amber-400" };
  return { score, label: "Strong", color: "bg-emerald-500" };
};

const requirements = [
  { label: "At least 8 characters", test: (pw) => pw.length >= 8 },
  { label: "One uppercase letter", test: (pw) => /[A-Z]/.test(pw) },
  { label: "One number", test: (pw) => /[0-9]/.test(pw) },
  { label: "One special character", test: (pw) => /[^A-Za-z0-9]/.test(pw) },
];

// Each field has its own show/hide eye (PasswordInput), with an accessible label.
const PasswordField = ({ id, label, value, onChange, placeholder, autoComplete }) => (
  <div>
    <label htmlFor={id} className="text-xs font-semibold text-slate-400 dark:text-[#94a3b8] uppercase tracking-widest block mb-1.5">{label}</label>
    <PasswordInput
      id={id}
      value={value}
      onChange={onChange}
      autoComplete={autoComplete}
      placeholder={placeholder || "••••••••"}
      iconSize={15}
      leading={(
        <div className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-300 dark:text-[#64748b]">
          <Lock size={15} />
        </div>
      )}
      className="w-full border border-slate-200 dark:border-[#334155] rounded-xl pl-9 pr-10 py-2.5 text-sm font-medium text-slate-800 dark:text-[#e2e8f0] bg-slate-50 dark:bg-[#0f172a] outline-none focus:ring-2 focus:ring-blue-300 focus:border-blue-400 focus:bg-white dark:focus:bg-[#0f172a] transition"
      toggleClassName="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 dark:text-[#94a3b8] hover:text-slate-600 dark:hover:text-[#cbd5e1] transition"
    />
  </div>
);

export default function ChangePassword() {
  const [current, setCurrent] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirm, setConfirm] = useState("");
  const [twoFA, setTwoFA] = useState(false);
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);
  const [success, setSuccess] = useState(null);
  const [errors, setErrors] = useState({});
  const mounted = useRef(true);
  const passwordNotice = useRef(null);

  useEffect(() => {
    mounted.current = true;
    setLoading(true);
    getMyMfa()
      .then((res) => { if (mounted.current) setTwoFA(!!(res?.enabled)); })
      .catch(() => {})
      .finally(() => {
        if (mounted.current) setLoading(false);
      });
    return () => { mounted.current = false; };
  }, []);

  const strength = calcStrength(newPw);

  const validate = () => {
    const e = {};
    if (!current) e.current = "Enter your current password";
    if (!newPw) e.newPw = "Enter a new password";
    if (strength.score < 3) e.newPw = "Password is too weak";
    if (newPw !== confirm) e.confirm = "Passwords do not match";
    if (!confirm) e.confirm = "Confirm your password";
    return e;
  };

  const [reset, setReset] = useState({ busy: false, sent: false, email: "", error: "" });
  const handleForgot = () => {
    if (reset.busy) return;
    setReset({ busy: true, sent: false, email: "", error: "" });
    forgotMyPassword()
      .then((res) => { if (mounted.current) setReset({ busy: false, sent: true, email: res?.email || "", error: "" }); })
      .catch((err) => { if (mounted.current) setReset({ busy: false, sent: false, email: "", error: err?.message || "The reset link could not be sent. Try again in a minute." }); });
  };

  const handleSubmit = () => {
    const e = validate();
    if (Object.keys(e).length) { setErrors(e); return; }
    setSaving(true);
    setErrors({});
    setSuccess(null);
    changePassword({ currentPassword: current, newPassword: newPw })
      .then(() => {
        if (!mounted.current) return;
        setSuccess("password");
        setCurrent("");
        setNewPw("");
        setConfirm("");
        setReset({ busy: false, sent: false, email: "", error: "" });
        // BUG-34: the confirmation shows right under the button (where the user is looking) and stays for 8 seconds
        requestAnimationFrame(() => passwordNotice.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" }));
        setTimeout(() => { if (mounted.current) setSuccess((s) => (s === "password" ? null : s)); }, 8000);
      })
      .catch((err) => {
        if (mounted.current) {
          setErrors({ _api: err?.message || "Failed to update password" });
          requestAnimationFrame(() => passwordNotice.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" }));
        }
      })
      .finally(() => {
        if (mounted.current) setSaving(false);
      });
  };

  // Employee QA BUG-77: a real authenticator set-up. Turning it on shows a key, then needs a code from the app; turning it off needs a
  // current code. Errors are said in plain words, never the server's field names.
  const [mfaStep, setMfaStep] = useState(null);        // null | "setup" | "disable"
  const [enrollment, setEnrollment] = useState(null);  // { secret, otpauth_uri }
  const [mfaCode, setMfaCode] = useState("");
  const plain2fa = (err, fallback) => {
    const msg = err?.message || "";
    return !msg || /[a-z][A-Z]|Extra inputs|field required|value error|_/.test(msg) ? fallback : msg;
  };

  const handleToggle2FA = () => {
    setErrors({});
    setSuccess(null);
    setMfaCode("");
    if (twoFA) { setMfaStep("disable"); return; }
    setSaving(true);
    startMyMfa()
      .then((res) => { if (mounted.current) { setEnrollment(res); setMfaStep("setup"); } })
      .catch((err) => { if (mounted.current) setErrors({ _2fa: plain2fa(err, "Unable to update two-factor authentication. Please try again.") }); })
      .finally(() => { if (mounted.current) setSaving(false); });
  };

  const submitMfaCode = (e) => {
    e?.preventDefault?.();
    const code = mfaCode.replace(/\D/g, "");
    if (code.length !== 6) { setErrors({ _2fa: "Enter the 6-digit code your authenticator app shows." }); return; }
    setSaving(true);
    setErrors({});
    const turningOn = mfaStep === "setup";
    (turningOn ? confirmMyMfa(code) : disableMyMfa(code))
      .then(() => {
        if (!mounted.current) return;
        setTwoFA(turningOn);
        setMfaStep(null);
        setEnrollment(null);
        setMfaCode("");
        setSuccess("2fa");
        setTimeout(() => { if (mounted.current) setSuccess(null); }, 4000);
      })
      .catch((err) => { if (mounted.current) setErrors({ _2fa: plain2fa(err, "Unable to update two-factor authentication. Please try again.") }); })
      .finally(() => { if (mounted.current) setSaving(false); });
  };

  const cancelMfa = () => { setMfaStep(null); setEnrollment(null); setMfaCode(""); setErrors({}); };


  if (loading) {
    return (
      <EmployeePageShell title="Security Settings" subtitle="Profile">
        <div className="flex items-center justify-center py-20">
          <Loader2 className="w-6 h-6 text-blue-500 animate-spin" />
          <span className="ml-3 text-sm text-slate-500 dark:text-[#94a3b8] font-medium">Loading settings...</span>
        </div>
      </EmployeePageShell>
    );
  }

  return (
    <EmployeePageShell title="Security Settings" subtitle="Manage your password and authentication preferences.">
      <div className="max-w-lg">
        {success === "2fa" && (
          <div className="mb-6 flex items-center gap-3 bg-emerald-50 dark:bg-emerald-900/30 border border-emerald-200 dark:border-emerald-800 rounded-xl px-4 py-3 text-emerald-700 dark:text-emerald-300 text-sm font-semibold">
            <CheckCircle size={16} /> Two-factor authentication {twoFA ? "enabled" : "disabled"} successfully!
          </div>
        )}

        {/* Password Form */}
        <div className="bg-white dark:bg-[#1e293b] rounded-2xl shadow-sm border border-slate-100 dark:border-[#334155] p-6 mb-5">
          <div className="flex items-center gap-2 mb-5">
            <div className="p-2 rounded-xl bg-blue-50 dark:bg-blue-500/20">
              <Lock size={16} className="text-blue-500" />
            </div>
            <h2 className="text-base font-bold text-slate-800 dark:text-[#f1f5f9]">Change Password</h2>
          </div>

          <div className="space-y-4">
            <div>
              <PasswordField
                label="Current Password"
                value={current}
                onChange={(e) => { setCurrent(e.target.value); setErrors((p) => ({ ...p, current: "" })); setSuccess((s) => (s === "password" ? null : s)); }}
                id="es-current-password"
                autoComplete="current-password"
              />
              {errors.current && <p className="text-xs text-red-500 mt-1">{errors.current}</p>}
              <div className="mt-2 text-xs">
                {reset.sent ? (
                  <p role="status" className="text-emerald-600 dark:text-emerald-400 font-medium">
                    A reset link has been sent to {reset.email || "your registered email"}. Open it to choose a new password; it works once and expires soon.
                  </p>
                ) : (
                  <>
                    <button type="button" onClick={handleForgot} disabled={reset.busy} className="text-blue-600 hover:text-blue-700 font-semibold underline disabled:opacity-60">
                      {reset.busy ? "Sending..." : "Forgot your current password? Email me a reset link"}
                    </button>
                    {reset.error && <p role="alert" className="text-red-500 mt-1">{reset.error}</p>}
                  </>
                )}
              </div>
            </div>

            <div>
              <PasswordField
                label="New Password"
                value={newPw}
                onChange={(e) => { setNewPw(e.target.value); setErrors((p) => ({ ...p, newPw: "" })); setSuccess((s) => (s === "password" ? null : s)); }}
                id="es-new-password"
                autoComplete="new-password"
                placeholder="Create a strong password"
              />
              {errors.newPw && <p className="text-xs text-red-500 mt-1">{errors.newPw}</p>}

              {newPw && (
                <div className="mt-3">
                  <div className="flex gap-1 mb-1.5">
                    {[1, 2, 3, 4, 5].map((i) => (
                      <div
                        key={i}
                        className={`h-1.5 flex-1 rounded-full transition-all duration-300 ${
                          i <= strength.score ? strength.color : "bg-slate-200 dark:bg-[#334155]"
                        }`}
                      />
                    ))}
                  </div>
                  <p className={`text-xs font-semibold ${
                    strength.label === "Strong" ? "text-emerald-600"
                    : strength.label === "Medium" ? "text-amber-500"
                    : "text-red-500"
                  }`}>
                    {strength.label} Password
                  </p>

                  <div className="mt-3 space-y-1.5">
                    {requirements.map((req) => {
                      const met = req.test(newPw);
                      return (
                        <div key={req.label} className="flex items-center gap-2">
                          {met
                            ? <CheckCircle size={13} className="text-emerald-500 shrink-0" />
                            : <XCircle size={13} className="text-slate-300 shrink-0" />
                          }
                          <span className={`text-xs ${met ? "text-slate-600 dark:text-[#94a3b8]" : "text-slate-400 dark:text-[#64748b]"}`}>{req.label}</span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>

            <div>
              <PasswordField
                label="Confirm New Password"
                value={confirm}
                onChange={(e) => { setConfirm(e.target.value); setErrors((p) => ({ ...p, confirm: "" })); }}
                id="es-confirm-password"
                autoComplete="new-password"
                placeholder="Re-enter your new password"
              />
              {errors.confirm && <p className="text-xs text-red-500 mt-1">{errors.confirm}</p>}
              {confirm && newPw && confirm === newPw && (
                <p className="text-xs text-emerald-600 dark:text-emerald-400 font-medium mt-1 flex items-center gap-1">
                  <CheckCircle size={12} /> Passwords match
                </p>
              )}
            </div>
          </div>

          <button
            onClick={handleSubmit}
            disabled={saving}
            className="mt-6 w-full py-3 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-400 text-white text-sm font-bold rounded-xl transition shadow-sm shadow-blue-200 flex items-center justify-center gap-2"
          >
            {saving ? <><Loader2 size={14} className="animate-spin" /> Updating...</> : "Update Password"}
          </button>
          <div ref={passwordNotice} aria-live="polite">
            {success === "password" && (
              <div role="status" className="mt-4 flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800 dark:border-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-300">
                <CheckCircle size={18} className="mt-0.5 shrink-0" aria-hidden="true" />
                <span className="flex-1"><strong className="block">Password updated successfully</strong>Use your new password the next time you sign in.</span>
                <button type="button" onClick={() => setSuccess(null)} aria-label="Dismiss message" className="rounded p-0.5 text-emerald-700 hover:bg-emerald-100"><XCircle size={16} aria-hidden="true" /></button>
              </div>
            )}
            {errors._api && (
              <div role="alert" className="mt-4 flex items-start gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm font-semibold text-red-700 dark:border-red-800 dark:bg-red-900/30 dark:text-red-300">
                <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden="true" /> {errors._api}
              </div>
            )}
          </div>
        </div>

        {/* 2FA Section */}
        <div className="bg-white dark:bg-[#1e293b] rounded-2xl shadow-sm border border-slate-100 dark:border-[#334155] p-6">
          <div className="flex items-center gap-2 mb-1">
            <div className="p-2 rounded-xl bg-blue-50 dark:bg-blue-500/20">
              <ShieldCheck size={16} className="text-blue-500" />
            </div>
            <h2 className="text-base font-bold text-slate-800 dark:text-[#f1f5f9]">Two-Factor Authentication</h2>
          </div>
          <p className="text-xs text-slate-400 dark:text-[#94a3b8] mb-5 ml-10">Add an extra layer of security to your account with 2FA.</p>

          {errors._2fa && (
            <div role="alert" data-testid="twofa-error" className="mt-2 mb-5 flex items-start gap-2 bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 rounded-xl px-4 py-3 text-red-700 dark:text-red-300 text-sm font-semibold">
              <AlertCircle size={14} /> {errors._2fa}
            </div>
          )}

          <div className="flex items-center justify-between p-4 bg-slate-50 dark:bg-[#0f172a] rounded-xl border border-slate-100 dark:border-[#334155]">
            <div className="flex items-center gap-3">
              <Shield size={18} className={twoFA ? "text-blue-500" : "text-slate-300 dark:text-[#64748b]"} />
              <div>
                <p className="text-sm font-semibold text-slate-800 dark:text-[#f1f5f9]">Authenticator App</p>
                <p className="text-xs text-slate-400 dark:text-[#94a3b8] mt-0.5">
                  {twoFA ? "2FA is enabled on your account" : "Use Google Authenticator or Authy"}
                </p>
              </div>
            </div>

            {saving ? (
              <Loader2 size={18} className="text-blue-500 animate-spin" />
            ) : (
              <button
                onClick={handleToggle2FA}
                className={`relative w-12 h-6 rounded-full transition-colors duration-300 ${twoFA ? "bg-blue-500" : "bg-slate-200 dark:bg-[#334155]"}`}
                aria-label={twoFA ? "Turn off two-factor authentication" : "Turn on two-factor authentication"}
                aria-pressed={twoFA}
                disabled={!!mfaStep}
              >
                <span
                  className={`absolute top-1 w-4 h-4 rounded-full bg-white shadow transition-all duration-300 ${
                    twoFA ? "left-7" : "left-1"
                  }`}
                />
              </button>
            )}
          </div>

          {mfaStep && (
            <form onSubmit={submitMfaCode} data-testid="twofa-step" className="mt-4 p-4 rounded-xl border border-slate-200 dark:border-[#334155] space-y-3">
              {mfaStep === "setup" ? (
                <>
                  <p className="text-sm font-semibold text-slate-800 dark:text-[#f1f5f9]">1. Add this account to your authenticator app</p>
                  <p className="text-xs text-slate-500 dark:text-[#94a3b8]">In Google Authenticator or Authy choose "Enter a setup key" and type this key, or open the link on your phone.</p>
                  <p aria-label="Authenticator key" className="font-mono text-sm tracking-wider break-all bg-slate-50 dark:bg-[#0f172a] rounded-lg px-3 py-2 text-slate-800 dark:text-[#e2e8f0]">{enrollment?.secret}</p>
                  {enrollment?.otpauth_uri && <a href={enrollment.otpauth_uri} className="text-xs font-semibold text-blue-600 underline">Open in my authenticator app</a>}
                  <p className="text-sm font-semibold text-slate-800 dark:text-[#f1f5f9] pt-1">2. Enter the 6-digit code it shows</p>
                </>
              ) : (
                <p className="text-sm font-semibold text-slate-800 dark:text-[#f1f5f9]">To turn off two-factor authentication, enter the 6-digit code your app shows now.</p>
              )}
              <label htmlFor="twofa-code" className="sr-only">Authenticator code</label>
              <input id="twofa-code" value={mfaCode} onChange={(e) => setMfaCode(e.target.value.replace(/[^\d ]/g, "").slice(0, 7))} inputMode="numeric"
                autoComplete="one-time-code" placeholder="123456" maxLength={7}
                className="w-40 border border-slate-200 dark:border-[#334155] rounded-xl px-3 py-2 text-sm tracking-widest bg-white dark:bg-[#0f172a] text-slate-800 dark:text-[#e2e8f0] outline-none focus:ring-2 focus:ring-blue-300" />
              <div className="flex gap-2">
                <button type="submit" disabled={saving} className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white text-sm font-semibold">
                  {mfaStep === "setup" ? "Turn on" : "Turn off"}
                </button>
                <button type="button" onClick={cancelMfa} className="px-4 py-2 rounded-xl border border-slate-200 dark:border-[#334155] text-sm font-semibold text-slate-600 dark:text-[#94a3b8]">Cancel</button>
              </div>
            </form>
          )}

          {twoFA && !mfaStep && (
            <div className="mt-4 p-4 bg-blue-50 dark:bg-blue-900/30 border border-blue-100 dark:border-blue-800 rounded-xl">
              <p className="text-xs font-semibold text-blue-700 dark:text-blue-300 mb-1">✓ Two-factor authentication is active</p>
              <p className="text-xs text-blue-500 dark:text-blue-400">
                You'll be asked for the 6-digit code from your app each time you sign in with your password.
              </p>
            </div>
          )}
        </div>
      </div>
    </EmployeePageShell>
  );
}
