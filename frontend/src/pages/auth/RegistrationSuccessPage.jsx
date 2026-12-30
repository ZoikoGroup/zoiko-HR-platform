import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { resendVerification } from "../../service/authService";
import {
  Check,
  ArrowRight,
  Mail,
  ShieldCheck,
  Building2,
  FileText,
  Users,
} from "lucide-react";
import logo from "../../assets/zoikohr-logo-svg.svg";

export default function RegistrationSuccessPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const orgName = location.state?.organizationName ?? "Your Organization";
  const email = location.state?.email ?? "";
  const emailConfirmed = !!location.state?.emailConfirmed;       // came through Google: the address is already confirmed
  const planCode = location.state?.planCode ?? "";
  const evaluationEndsAt = location.state?.evaluationEndsAt ?? "";

  useEffect(() => {
    if (!location.state?.organizationName) {
      navigate("/register", { replace: true });
    }
  }, [location.state, navigate]);

  const evaluationDays = evaluationEndsAt
    ? Math.max(1, Math.ceil((new Date(evaluationEndsAt) - new Date()) / (1000 * 60 * 60 * 24)))
    : 14;

  const [mounted, setMounted] = useState(false);
  const [resend, setResend] = useState({ busy: false, note: "", error: "" });

  async function sendAgain() {
    setResend({ busy: true, note: "", error: "" });
    try {
      await resendVerification(email);
      setResend({ busy: false, note: "A new confirmation email is on its way.", error: "" });
    } catch (err) {
      setResend({ busy: false, note: "", error: err?.message || "The email could not be sent. Please try again." });
    }
  }

  useEffect(() => {
    const t = setTimeout(() => setMounted(true), 50);
    return () => clearTimeout(t);
  }, []);

  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-hidden bg-slate-50 px-4 py-12">
      {/* Ambient background */}
      <div className="pointer-events-none absolute inset-0 overflow-hidden">
        {/* Dot grid, faded toward the edges */}
        <div className="absolute inset-0 bg-[radial-gradient(#0000000f_1px,transparent_1px)] bg-[size:28px_28px] [mask-image:radial-gradient(ellipse_70%_60%_at_50%_35%,black,transparent)]" />

        {/* Gradient orbs — navy/blue (brand) + emerald (accent) */}
        <div className="absolute -top-32 left-1/2 h-[560px] w-[560px] -translate-x-1/2 rounded-full bg-gradient-to-br from-blue-200/60 via-emerald-200/40 to-transparent blur-3xl" />
        <div className="absolute -bottom-48 -left-24 h-[380px] w-[380px] rounded-full bg-gradient-to-tr from-emerald-200/40 via-blue-100/30 to-transparent blur-3xl" />
        <div className="absolute -bottom-32 -right-16 h-[320px] w-[320px] rounded-full bg-gradient-to-tl from-blue-200/40 to-transparent blur-3xl" />

        {/* Softly floating context icons */}
        <div className="absolute left-[12%] top-[18%] hidden animate-[float_7s_ease-in-out_infinite] rounded-2xl border border-slate-200/70 bg-white/70 p-3 shadow-sm backdrop-blur-sm sm:block">
          <Building2 size={18} className="text-blue-400" />
        </div>
        <div className="absolute right-[14%] top-[28%] hidden animate-[float_8s_ease-in-out_infinite] rounded-2xl border border-slate-200/70 bg-white/70 p-3 shadow-sm backdrop-blur-sm sm:block [animation-delay:1.2s]">
          <Users size={18} className="text-emerald-400" />
        </div>
        <div className="absolute bottom-[16%] left-[16%] hidden animate-[float_9s_ease-in-out_infinite] rounded-2xl border border-slate-200/70 bg-white/70 p-3 shadow-sm backdrop-blur-sm sm:block [animation-delay:2.4s]">
          <FileText size={18} className="text-blue-400" />
        </div>
        <div className="absolute bottom-[22%] right-[10%] hidden animate-[float_6.5s_ease-in-out_infinite] rounded-2xl border border-slate-200/70 bg-white/70 p-3 shadow-sm backdrop-blur-sm sm:block [animation-delay:0.6s]">
          <ShieldCheck size={18} className="text-emerald-400" />
        </div>
      </div>

      <style>{`
        @keyframes float {
          0%, 100% { transform: translateY(0px); }
          50% { transform: translateY(-10px); }
        }
        @media (prefers-reduced-motion: reduce) {
          [class*="animate-"] { animation: none !important; }
        }
      `}</style>

      <div
        className={`relative w-full max-w-md transition-all duration-700 ease-out ${
          mounted ? "translate-y-0 opacity-100" : "translate-y-3 opacity-0"
        }`}
      >
        {/* Brand mark */}
        <div className="mb-8 flex items-center justify-center">
          <img src={logo} alt="Zoiko HR" className="h-10 w-auto object-contain" />
        </div>

        <div className="rounded-2xl border border-slate-200/80 bg-white p-8 shadow-xl shadow-slate-900/[0.04] sm:p-10">
          {/* Success glyph */}
          <div className="flex justify-center">
            <div className="relative">
              <div className="absolute inset-0 animate-ping rounded-full bg-emerald-400/30 [animation-duration:2s]" />
              <div className="relative grid h-16 w-16 place-items-center rounded-full bg-gradient-to-br from-emerald-400 to-emerald-600 shadow-lg shadow-emerald-500/25">
                <Check size={30} strokeWidth={3} className="text-white" />
              </div>
            </div>
          </div>

          <div className="mt-6 text-center">
            <h1 className="text-xl font-semibold tracking-tight text-slate-900">
              Your workspace is ready
            </h1>
            <p className="mt-2 text-sm leading-relaxed text-slate-500">
              <span className="font-medium text-slate-700">{orgName}</span>{" "}
              {emailConfirmed ? "is ready. You can sign in now using:" : "is ready. One last step: open the confirmation email we sent to the address below and click the link. You can sign in after that."}
            </p>
            <p className="mt-0.5 flex items-center justify-center gap-1.5 text-sm font-medium text-slate-700">
              <Mail size={14} className="text-slate-400" />
              {email}
            </p>
          </div>

          {/* Status timeline */}
          <div className="mt-7 space-y-3 rounded-xl border border-slate-100 bg-slate-50/60 p-4">
            <div className="flex items-center gap-3">
              <div className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-emerald-100 text-emerald-600">
                <Check size={13} strokeWidth={3} />
              </div>
              <span className="text-sm text-slate-700">
                Registration submitted
              </span>
            </div>
            <div className="ml-3 h-3 w-px bg-slate-200" />
            <div className="flex items-center gap-3">
              <div className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-emerald-100 text-emerald-600">
                <ShieldCheck size={13} />
              </div>
              <span className="text-sm text-slate-700">
                Workspace activated — no approval needed
              </span>
            </div>
            <div className="ml-3 h-3 w-px bg-slate-200" />
            <div className="flex items-center gap-3">
              <div className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-amber-100 text-amber-600">
                <Mail size={13} />
              </div>
              <span className="text-sm text-slate-700">
                {emailConfirmed ? "Account created — ready to sign in" : "Confirm your email address to sign in"}
              </span>
            </div>
          </div>

          <p className="mt-6 text-center text-xs leading-relaxed text-slate-400">
            Your {evaluationDays}-day evaluation has started.
            No credit card required.{emailConfirmed ? " Sign in with Google or your password to set up your organization." : ""}
          </p>

          {!emailConfirmed && email && (
            <div className="mt-4 text-center text-xs text-slate-500">
              No email? Check your spam folder, or{" "}
              <button type="button" onClick={sendAgain} disabled={resend.busy} className="font-medium text-[#2563EB] hover:underline disabled:opacity-60">
                {resend.busy ? "sending…" : "send it again"}
              </button>.
              {resend.note && <p role="status" className="mt-1.5 text-emerald-700">{resend.note}</p>}
              {resend.error && <p role="alert" className="mt-1.5 text-red-600">{resend.error}</p>}
            </div>
          )}

          <button
            onClick={() => navigate("/login")}
            className="mt-7 flex w-full items-center justify-center gap-2 rounded-xl bg-[#3B82F6] px-4 py-3 text-sm font-medium text-white shadow-sm shadow-[#3B82F6]/20 transition-colors hover:bg-[#2563EB] focus:outline-none focus:ring-4 focus:ring-blue-100"
          >
            Sign In
            <ArrowRight size={16} />
          </button>
        </div>

        <p className="mt-6 text-center text-xs text-slate-400">
          Wrong email?{" "}
          <a href="/contact" className="font-medium text-[#3B82F6] hover:text-[#2563EB]">
            Contact support
          </a>
        </p>
      </div>
    </div>
  );
}
