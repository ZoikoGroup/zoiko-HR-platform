import { useEffect, useState, useMemo } from "react";
import { useParams } from "react-router-dom";
import {
  CheckCircle2,
  Download,
  Eye,
  FileText,
  PenTool,
  Calendar,
  Briefcase,
  Building2,
  User,
  ShieldCheck,
  Clock,
  Sparkles,
  ArrowRight,
  Upload,
  AlertCircle,
  FileCheck2,
  Lock,
  Send,
} from "lucide-react";
import { getPortal, getPortalDocumentFile, savePortalDetails, uploadPortalDocument, acknowledgePortalDocument,
  savePortalOutsideActivities, portalPackageFileUrl, submitSignedPackage } from "../service/hrService";
import OutsideActivitiesForm from "../components/documents/OutsideActivitiesForm";
import OnboardingSubmitted from "../components/documents/OnboardingSubmitted";
import DetailsSubmitted from "../components/documents/DetailsSubmitted";
import PhoneField from "../components/PhoneField";
import SearchableSelect from "../components/SearchableSelect";
import FileInput from "../components/FileInput";
import { COUNTRY_CHOICES, countryIso, countryName, phoneRegion, postalExample, validateFields } from "../utils/fieldRules";
import { formatDate } from "../utils/dateTime";
import PortalStructuredForms from "../modules/zoiko-hr/onboarding/PortalStructuredForms";
import { rememberOnboardingPortal } from "./public/onboardingReturn";
import PackageFormFiller from "../components/documents/PackageFormFiller";
import WelcomeMessage from "../components/WelcomeMessage";
import { openFile } from "../utils/fileViewer";
import PortalMyDocuments from "../components/documents/PortalMyDocuments";

// The new hire's own pre-onboarding page. Public: the link token is the credential.

const ALLOWED_EXT = ["pdf", "jpg", "jpeg", "png", "doc", "docx"];
const MAX_BYTES = 10 * 1024 * 1024;

const COUNTRY_OPTIONS = COUNTRY_CHOICES.map((c) => ({
  value: c.name,
  label: `${c.name} (${c.code})`,
  display: c.name,
  keywords: [c.code],
}));

// Emergency contacts removed per requirement
const DETAIL_FIELDS = [
  { key: "phone", label: "Phone Number", type: "tel", required: true },
  { key: "address", label: "Residential Street Address", wide: true, placeholder: "123 Main St, Apt 4B", required: true },
  { key: "city", label: "City", placeholder: "New York", required: true },
  { key: "state", label: "State / Province / Region", placeholder: "NY" },
  { key: "country", label: "Country", placeholder: "Select a country", required: true },
  { key: "postal_code", label: "Postal / ZIP Code", placeholder: "10001", required: true },
];

// The shared field rules (utils/fieldRules.js), the same ones the server applies to this form.
const detailRules = (d) => ({
  phone: ["phone", { country: d.country, required: true }],
  address: ["address", { required: true }],
  city: ["place_name", { required: true }],
  state: ["state", { country: d.country }],
  country: ["country", { required: true }],
  postal_code: ["postal_code", { country: d.country, required: true }],
});

const detailsFromView = (view) => {
  const d = view?.details || {};
  const out = {};
  DETAIL_FIELDS.forEach(({ key }) => {
    out[key] = (key === "phone" ? view?.phone || d.phone : d[key]) || "";   // blanks come pre-filled from the new starter form
  });
  const iso = countryIso(out.country);
  if (iso) {
    out.country = countryName(iso) || out.country;
  } else if (!out.country.trim()) {
    out.country = countryName(phoneRegion(out.phone, "")) || "";
  }
  return out;
};

/** The organisation's upload category may set its own file types and maximum size (Settings › Documents requested). */
function validateFile(file, doc) {
  if (!file) return "Choose a file first.";
  const ext = (file.name.split(".").pop() || "").toLowerCase();
  const types = doc?.accepted_types?.length ? doc.accepted_types : ALLOWED_EXT;
  const maxMb = doc?.max_size_mb ? Math.min(doc.max_size_mb, MAX_BYTES / (1024 * 1024)) : MAX_BYTES / (1024 * 1024);
  if (!types.includes(ext)) return `Allowed file types: ${types.map((t) => t.toUpperCase()).join(", ")}.`;
  if (file.size > maxMb * 1024 * 1024) return `The file is larger than ${maxMb} MB.`;
  return null;
}

function StatusBadge({ status, requiresSignature }) {
  if (requiresSignature && status === "approved") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700 ring-1 ring-inset ring-emerald-600/20">
        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
        Signed & Verified
      </span>
    );
  }
  if (requiresSignature && status !== "approved") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-700 ring-1 ring-inset ring-blue-600/20 animate-pulse">
        <PenTool className="h-3.5 w-3.5 text-blue-600" />
        E-Signature Required
      </span>
    );
  }
  if (status === "approved") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 ring-1 ring-inset ring-emerald-600/20">
        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
        Ready / Approved
      </span>
    );
  }
  if (status === "pending") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-700 ring-1 ring-inset ring-amber-600/20">
        <Clock className="h-3.5 w-3.5 text-amber-600" />
        Under HR Review
      </span>
    );
  }
  if (status === "rejected") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-50 px-2.5 py-1 text-xs font-medium text-rose-700 ring-1 ring-inset ring-rose-600/20">
        <AlertCircle className="h-3.5 w-3.5 text-rose-600" />
        Revision Requested
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">
      <Clock className="h-3.5 w-3.5 text-slate-400" />
      Awaiting Upload
    </span>
  );
}

function SignableDocCard({ doc, token, onUpdated, onError }) {
  const [busy, setBusy] = useState(false);
  const isSigned = doc.requires_signature && doc.status === "approved";

  const handleDownload = async () => {
    setBusy(true);
    try {
      const res = await getPortalDocumentFile(token, doc.id);
      openFile(res.blob, res.filename || `${doc.title}.pdf`, "download");
    } catch (err) {
      onError(err.message || "Could not download document.");
    } finally {
      setBusy(false);
    }
  };

  const handlePreview = async () => {
    setBusy(true);
    try {
      const res = await getPortalDocumentFile(token, doc.id);
      openFile(res.blob, res.filename || `${doc.title}.pdf`, "preview");
    } catch (err) {
      onError(err.message || "Could not preview document.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={`group rounded-2xl border p-4 sm:p-5 transition-all duration-200 ${
      isSigned
        ? "border-emerald-100 bg-white hover:border-emerald-200 hover:shadow-xs"
        : "border-blue-200/90 bg-gradient-to-r from-blue-50/50 via-white to-indigo-50/30 hover:border-blue-300 hover:shadow-md"
    }`}>
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex items-start gap-3 min-w-0">
          <span className={`grid h-10 w-10 shrink-0 place-items-center rounded-xl transition ${
            isSigned ? "bg-emerald-50 text-emerald-600" : "bg-blue-600 text-white shadow-xs"
          }`}>
            {isSigned ? <FileCheck2 className="h-5 w-5" /> : <PenTool className="h-5 w-5" />}
          </span>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h4 className="text-sm font-semibold text-slate-900 break-words">{doc.title}</h4>
              <StatusBadge status={doc.status} requiresSignature={doc.requires_signature} />
            </div>
            <p className="mt-1 text-xs text-slate-500">
              {isSigned
                ? "This document has been electronically signed and approved."
                : doc.needs_declaration
                  ? "Before signing, complete Schedule A: declare your outside activities (or confirm you have none) below."
                  : "Legally binding agreement. Please review the clauses and apply your electronic signature."}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0 self-end sm:self-center">
          {doc.uploaded && (
            <button
              type="button"
              onClick={handlePreview}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-xs hover:bg-slate-50 hover:text-slate-900 disabled:opacity-50 transition"
            >
              <Eye className="h-3.5 w-3.5 text-slate-500" />
              Preview
            </button>
          )}

          {isSigned ? (
            <button
              type="button"
              onClick={handleDownload}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50/80 px-3 py-1.5 text-xs font-semibold text-emerald-700 hover:bg-emerald-100 disabled:opacity-50 transition"
            >
              <Download className="h-3.5 w-3.5" />
              Download Signed PDF
            </button>
          ) : doc.sign_url ? (
            <a
              href={
                doc.sign_url.startsWith("http")
                  ? (typeof window !== "undefined" && doc.sign_url.includes(window.location.host)
                      ? doc.sign_url
                      : doc.sign_url.replace(/^https?:\/\/[^/]+/, ""))
                  : doc.sign_url
              }
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-blue-600 to-indigo-600 px-4 py-1.5 text-xs font-semibold text-white shadow-xs hover:from-blue-700 hover:to-indigo-700 hover:shadow transition"
            >
              <PenTool className="h-3.5 w-3.5" />
              Sign Electronically
              <ArrowRight className="h-3.5 w-3.5 ml-0.5" />
            </a>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function OperationalDocRow({ doc, token, onError }) {
  const [busy, setBusy] = useState(false);

  const handleDownload = async () => {
    setBusy(true);
    try {
      const res = await getPortalDocumentFile(token, doc.id);
      openFile(res.blob, res.filename || `${doc.title}.pdf`, "download");
    } catch (err) {
      onError(err.message || "Could not download document.");
    } finally {
      setBusy(false);
    }
  };

  const handlePreview = async () => {
    setBusy(true);
    try {
      const res = await getPortalDocumentFile(token, doc.id);
      openFile(res.blob, res.filename || `${doc.title}.pdf`, "preview");
    } catch (err) {
      onError(err.message || "Could not preview document.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 py-3 border-b border-slate-100 last:border-0 hover:bg-slate-50/60 rounded-xl px-3 transition">
      <div className="flex items-center gap-3 min-w-0">
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-blue-50 text-blue-600">
          <FileText className="h-4 w-4" />
        </span>
        <div className="min-w-0">
          <span className="text-sm font-medium text-slate-800 break-words">{doc.title}</span>
          <p className="text-[11px] text-slate-400">
            {doc.package_mode === "VOLUNTARY"
              ? "Optional and entirely voluntary. Return it to HR only if you wish; it is never added to your personnel file."
              : doc.package_mode === "INFO" ? "Template you will use after you join"
                : !doc.package_mode && doc.uploaded ? "Uploaded by you and approved by HR" : "Reference document"}
          </p>
        </div>
      </div>

      <div className="flex items-center gap-2 shrink-0 self-end sm:self-center">
        {doc.uploaded && (
          <button
            type="button"
            onClick={handlePreview}
            disabled={busy}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50 hover:text-slate-900 disabled:opacity-50 transition"
          >
            <Eye className="h-3.5 w-3.5 text-slate-400" />
            View
          </button>
        )}
        <button
          type="button"
          onClick={handleDownload}
          disabled={busy}
          className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50/60 px-2.5 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-100 disabled:opacity-50 transition"
        >
          <Download className="h-3.5 w-3.5" />
          Download PDF
        </button>
      </div>
    </div>
  );
}

/** The state of the whole "Required Signatures" section: something to sign, waiting for HR, or all done (HR Admin BUG-14). */
function SignaturesBadge({ open, waiting }) {
  const [label, tone] = open ? ["Action Required", "text-blue-700 bg-blue-50 border-blue-200/60"]
    : waiting ? ["Waiting for HR", "text-amber-700 bg-amber-50 border-amber-200/70"]
      : ["Completed", "text-emerald-700 bg-emerald-50 border-emerald-200/70"];
  return <span className={`shrink-0 text-xs font-medium px-2 py-0.5 rounded-full border ${tone}`}>{label}</span>;
}

/** A document the new hire will get, before HR has sent it. */
function PendingDocCard({ doc }) {
  const action = { SIGN: "sign", ACKNOWLEDGE: "read and acknowledge", COMPLETE: "fill in" }[doc.mode] || "open";
  return (
    <div className="flex items-start gap-3 rounded-2xl border border-dashed border-slate-300 bg-white/70 p-4 sm:p-5">
      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-slate-100 text-slate-500"><Clock className="h-5 w-5" /></span>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <h4 className="text-sm font-semibold text-slate-900 break-words">{doc.title}</h4>
          <span className="rounded-full border border-amber-200/70 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700">
            {doc.waiting_for === "address" ? "Waiting for your address" : "Being prepared by HR"}
          </span>
        </div>
        <p className="mt-1 text-xs text-slate-500">
          {doc.waiting_for === "address"
            ? `It is prepared as soon as you give your home address. You can then ${action} it here.`
            : `HR will send it to you. You can ${action} it here, and you'll get an email when it's ready.`}
        </p>
      </div>
    </div>
  );
}

function UploadableDocRow({ doc, token, onUpdated, onError }) {
  const [file, setFile] = useState(null);
  const [fileError, setFileError] = useState(null);
  const [uploading, setUploading] = useState(false);
  const isForm = doc.package_mode === "COMPLETE";            // a form filled in online (an upload is the alternative)
  const open = doc.status === "requested" || doc.status === "rejected";
  const [filling, setFilling] = useState(false);
  const [showUpload, setShowUpload] = useState(!isForm);
  const [viewing, setViewing] = useState(false);

  const viewSubmitted = async () => {
    setViewing(true);
    try {
      const res = await getPortalDocumentFile(token, doc.id);
      openFile(res.blob, res.filename || `${doc.title}.pdf`, "preview");
    } catch (err) {
      onError(err.message || "Could not open the document.");
    } finally {
      setViewing(false);
    }
  };

  const upload = async () => {
    const problem = validateFile(file, doc);
    if (problem) { setFileError(problem); return; }
    setUploading(true);
    try {
      const view = await uploadPortalDocument(token, doc.id, file);
      setFile(null);
      onUpdated(view, `${doc.title} uploaded successfully.`);
    } catch (err) {
      onError(err.message || "Upload failed. Please try again.");
    } finally {
      setUploading(false);
    }
  };

  return (
    <div id={`portal-doc-${doc.id}`} className="rounded-xl border border-slate-200/80 bg-white p-4 transition">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5 min-w-0">
          <FileText className="h-4 w-4 text-slate-400 shrink-0" />
          <span className="text-sm font-semibold text-slate-800">{doc.title}</span>
          {doc.optional && open && (
            <span className="shrink-0 rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-600">Optional</span>
          )}
        </div>
        <StatusBadge status={doc.status} requiresSignature={false} />
      </div>

      {doc.description && <p className="mt-1.5 text-xs text-slate-600 break-words">{doc.description}</p>}
      {doc.optional && open && <p className="mt-1.5 text-xs text-slate-500">Only if it applies to you. You can submit without it.</p>}
      {doc.status === "rejected" && doc.rejection_reason && (
        <p className="mt-2 text-xs text-rose-600 bg-rose-50 border border-rose-100 rounded-lg p-2.5 break-words">
          Revision requested: {doc.rejection_reason}
        </p>
      )}
      {isForm && open && !filling && (
        <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-center">
          <button type="button" onClick={() => setFilling(true)}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white shadow-xs hover:bg-blue-700 sm:w-auto">
            <PenTool className="h-3.5 w-3.5" />{doc.status === "rejected" ? "Correct the form online" : "Fill in online"}
          </button>
          {!showUpload && (
            <button type="button" onClick={() => setShowUpload(true)} className="text-xs font-semibold text-slate-500 hover:text-slate-700 hover:underline">
              Or upload a completed copy instead
            </button>
          )}
        </div>
      )}
      {isForm && open && filling && (
        <PackageFormFiller token={token} category={doc.category} onClose={() => setFilling(false)}
          onSubmitted={(view, msg) => { setFilling(false); onUpdated(view, msg); }} />
      )}
      {isForm && !open && doc.uploaded && (
        <button type="button" onClick={viewSubmitted} disabled={viewing}
          className="mt-2 inline-flex items-center gap-1.5 text-xs font-semibold text-blue-600 hover:underline disabled:opacity-50">
          <Eye className="h-3.5 w-3.5" />{viewing ? "Opening…" : "View what you submitted"}
        </button>
      )}
      {isForm && open && showUpload && !filling && doc.has_package_file && (
        <p className="mt-2 text-xs text-slate-600">
          <a href={portalPackageFileUrl(token, doc.category)} className="font-semibold text-blue-600 hover:underline">Download the form</a>,
          complete and sign it, then upload it here.
        </p>
      )}

      {open && showUpload && !filling && (
        <div className="mt-3 flex flex-col sm:flex-row sm:items-center gap-2">
          <FileInput
            accept={(doc.accepted_types?.length ? doc.accepted_types : ALLOWED_EXT).map((t) => `.${t}`).join(",")}
            ariaLabel={`File for ${doc.title}`}
            file={file}
            invalid={!!fileError}
            size="sm"
            className="w-full"
            onChange={(f) => {
              setFile(f);
              setFileError(f ? validateFile(f, doc) : null);
            }}
          />
          <button
            onClick={upload}
            disabled={!file || !!fileError || uploading}
            className="shrink-0 w-full sm:w-auto inline-flex items-center justify-center gap-1.5 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-300 text-white text-xs font-semibold px-4 py-2 rounded-lg transition shadow-xs"
          >
            <Upload className="h-3.5 w-3.5" />
            {uploading ? "Uploading..." : "Upload File"}
          </button>
        </div>
      )}
      {fileError && <p className="mt-1 text-xs text-rose-600">{fileError}</p>}
    </div>
  );
}

function AcknowledgeDocCard({ doc, token, ack, onUpdated, onError }) {
  const [busy, setBusy] = useState(false);
  const [checked, setChecked] = useState(false);
  const done = doc.status === "approved";

  const open = async () => {
    try {
      const res = await getPortalDocumentFile(token, doc.id);
      openFile(res.blob, res.filename || `${doc.title}.pdf`, "preview");
    } catch (err) {
      onError(err.message || "Could not open the document.");
    }
  };

  const submit = async () => {
    setBusy(true);
    try {
      const view = await acknowledgePortalDocument(token, doc.id, ack?.ack_text_version);
      onUpdated(view, `Thank you. Your acknowledgement of the ${doc.title} has been recorded.`);
    } catch (err) {
      onError(err.message || "Could not record your acknowledgement.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={`rounded-2xl border p-4 sm:p-5 ${done ? "border-emerald-100 bg-white" : "border-sky-200 bg-sky-50/40"}`}>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 items-start gap-3">
          <span className={`grid h-10 w-10 shrink-0 place-items-center rounded-xl ${done ? "bg-emerald-50 text-emerald-600" : "bg-sky-600 text-white"}`}>
            {done ? <FileCheck2 className="h-5 w-5" /> : <FileText className="h-5 w-5" />}
          </span>
          <div className="min-w-0">
            <h4 className="break-words text-sm font-semibold text-slate-900">{doc.title}</h4>
            <p className="mt-1 text-xs text-slate-500">
              {done ? `Receipt acknowledged${doc.acknowledged_at ? ` on ${formatDate(doc.acknowledged_at)}` : ""}.`
                : "Please read this document and confirm you have received it. This is not a signature."}
            </p>
          </div>
        </div>
        <button type="button" onClick={open}
          className="inline-flex shrink-0 items-center gap-1.5 self-end rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 sm:self-start">
          <Eye className="h-3.5 w-3.5 text-slate-500" />Read document
        </button>
      </div>
      {!done && (
        <div className="mt-3 flex flex-col gap-2 border-t border-sky-100 pt-3 sm:flex-row sm:items-center sm:justify-between">
          <label className="flex items-start gap-2 text-xs text-slate-700">
            <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} className="mt-0.5 rounded border-slate-300" />
            <span>{ack?.ack_text || "I confirm that I have received and read this document."}</span>
          </label>
          <button type="button" onClick={submit} disabled={!checked || busy}
            className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
            <CheckCircle2 className="h-3.5 w-3.5" />{busy ? "Saving…" : "Acknowledge receipt"}
          </button>
        </div>
      )}
    </div>
  );
}

function OutsideActivitiesCard({ token, onUpdated, onError }) {
  return (
    <OutsideActivitiesForm
      save={(body) => savePortalOutsideActivities(token, body)}
      onSaved={(view) => onUpdated(view, "Thank you. Schedule A is complete; you can now sign your Affidavit of Employment Exclusivity.")}
      onError={onError}
    />
  );
}

function SubmitSection({ submission, onSubmit, submitting }) {
  const outstanding = submission?.outstanding || [];
  const ready = !!submission?.can_submit;
  return (
    <section id="portal-submit" className="scroll-mt-20 overflow-hidden rounded-3xl border border-blue-200 bg-white shadow-sm">
      <div className="h-1.5 bg-gradient-to-r from-blue-600 via-blue-500 to-sky-400" aria-hidden="true" />
      <div className="p-5 sm:p-7">
        <div className="flex items-start gap-3">
          <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-blue-50 text-blue-600"><Send className="h-5 w-5" /></span>
          <div className="min-w-0">
            <h2 className="text-base font-bold tracking-tight text-slate-900">Submit your onboarding documents</h2>
            <p className="mt-1 text-sm text-slate-500">
              {ready
                ? "Everything is complete. Submit to let HR know you have finished; they will review your documents and confirm next steps."
                : "Once every item below is done, submit to let HR know you have finished."}
            </p>
          </div>
        </div>
        {!ready && outstanding.length > 0 && (
          <ul className="mt-4 space-y-1.5 rounded-2xl border border-slate-100 bg-slate-50/70 p-4">
            {outstanding.map((o, i) => (
              <li key={`${o.title}-${i}`} className="flex items-start gap-2 text-sm text-slate-700">
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-blue-500" aria-hidden="true" />
                <span><span className="font-medium capitalize">{o.action}</span> · {o.title}</span>
              </li>
            ))}
          </ul>
        )}
        <div className="mt-5 flex flex-col-reverse items-stretch gap-3 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-xs text-slate-400">
            {ready ? "You can't change signed documents after submitting." : `${outstanding.length} item${outstanding.length === 1 ? "" : "s"} left`}
          </p>
          <button
            type="button"
            onClick={onSubmit}
            disabled={!ready || submitting}
            className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-blue-600 px-7 py-2.5 text-sm font-semibold text-white shadow-sm shadow-blue-600/20 transition hover:bg-blue-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:bg-slate-300 disabled:shadow-none"
          >
            {submitting ? "Submitting…" : "Submit onboarding documents"}
            {!submitting && <ArrowRight className="h-4 w-4" />}
          </button>
        </div>
      </div>
    </section>
  );
}

export default function OnboardingPortalPage() {
  const { token } = useParams();
  const [view, setView] = useState(null);
  const [loading, setLoading] = useState(true);
  const [invalid, setInvalid] = useState(false);
  const [loadError, setLoadError] = useState(null);
  const [details, setDetails] = useState(detailsFromView(null));
  const [countryManual, setCountryManual] = useState(false);
  const [saving, setSaving] = useState(false);
  const [banner, setBanner] = useState({ type: "", text: "" });
  const [submitting, setSubmitting] = useState(false);
  const [detailErrors, setDetailErrors] = useState({});
  const [editDetails, setEditDetails] = useState(false);
  const [detailsDone, setDetailsDone] = useState(null); // { released, nextActions } after "Submit details"

  const load = async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const data = await getPortal(token);
      rememberOnboardingPortal(token); // the signing page's "Back" button returns here
      setView(data);
      setDetails(detailsFromView(data));
      setCountryManual(Boolean(countryIso(data?.details?.country)));
    } catch (err) {
      if (err?.status === 404 || err?.status === 410) setInvalid(true);
      else setLoadError(err?.message || "We could not load this onboarding portal.");
    } finally {
      setLoading(false);
    }
  };

  // after a structured form is saved: the checklist, progress and Submit button follow; details being typed are kept
  const refreshStatus = async () => {
    try {
      const data = await getPortal(token);
      if (data) {
        const wasInForm = view?.details_in_form;
        setView(data);
        if (wasInForm && !data.details_in_form) {              // the starter form just supplied them
          setDetails(detailsFromView(data));
          setCountryManual(Boolean(countryIso(data?.details?.country)));
        }
      }
    } catch {
      /* the next full load shows any problem */
    }
  };

  useEffect(() => {
    document.title = "Pre-onboarding Portal | Zoiko HR";
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  const applyView = (data, message) => {
    if (data) setView(data);
    setBanner({ type: "success", text: message });
  };

  const saveDetails = async (e) => {
    e.preventDefault();
    const errors = validateFields(details, detailRules(details));
    setDetailErrors(errors);
    const firstBad = DETAIL_FIELDS.find((f) => errors[f.key]);
    if (firstBad) {
      document.getElementById(`pd-${firstBad.key}`)?.focus();
      return;
    }
    setSaving(true);
    const readyBefore = (view?.documents || []).filter((d) => d.sign_url).length;
    try {
      const payload = { submit: true };
      DETAIL_FIELDS.forEach(({ key }) => {
        payload[key] = details[key].trim() || null;
      });
      const data = await savePortalDetails(token, payload);
      if (data) {
        setView(data);
        setDetails(detailsFromView(data));
        setCountryManual(Boolean(countryIso(data?.details?.country)));
        const docs = data.documents || [];
        const released = Math.max(0, docs.filter((d) => d.sign_url).length - readyBefore);
        const nextActions = data.submission?.outstanding?.length || 0;
        setDetailsDone({ released, nextActions });
        if (typeof window !== "undefined") window.scrollTo?.(0, 0);
      }
    } catch (err) {
      if (err?.status === 404 || err?.status === 410) setInvalid(true);
      else if (Array.isArray(err?.validation)) {
        const fieldErrors = {};
        err.validation.forEach((item) => {
          const key = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : null;
          if (key && DETAIL_FIELDS.some((f) => f.key === key)) fieldErrors[key] = item.msg;
        });
        setDetailErrors(fieldErrors);
        setBanner({ type: "error", text: "Please correct the highlighted details." });
      } else setBanner({ type: "error", text: err?.message || "Could not submit your details. Please try again." });
    } finally {
      setSaving(false);
    }
  };

  // Group documents by what the new hire must do: sign, acknowledge, upload/complete, or nothing (for information / voluntary)
  const documents = view?.documents || [];
  // agreements the welcome e-mail names that HR has not sent yet: listed with what they wait for (HR Admin BUG-13)
  const pendingDocs = view?.pending_documents || [];
  const pendingSignatures = pendingDocs.filter((d) => d.mode === "SIGN");
  const pendingOthers = pendingDocs.filter((d) => d.mode !== "SIGN");
  const { signableDocs, ackDocs, operationalDocs, uploadableDocs, progress: docProgress } = useMemo(() => {
    const signable = [];
    const acks = [];
    const operational = [];
    const uploadable = [];
    let completed = 0;
    let total = 0;

    documents.forEach((d) => {
      const mode = d.package_mode;
      if (d.requires_signature) {
        signable.push(d);
      } else if (mode === "ACKNOWLEDGE") {
        acks.push(d);
      } else if (mode === "INFO" || mode === "VOLUNTARY" || (!mode && d.uploaded && d.status === "approved")) {
        operational.push(d);
        return;                                   // optional / informational: not counted in progress
      } else {
        uploadable.push(d);
        if (d.optional && d.status === "requested") return;   // "if applicable": counted once it is uploaded
      }
      total++;
      if (d.status === "approved" || (!d.requires_signature && mode !== "ACKNOWLEDGE" && d.status === "pending")) completed++;
    });

    return {
      signableDocs: signable,
      ackDocs: acks,
      operationalDocs: operational,
      uploadableDocs: uploadable,
      progress: { completed, total, percent: total ? Math.round((completed / total) * 100) : 0 },
    };
  }, [documents]);
  // QA report #17 (BUG-16): the contact details and the structured forms count too, so 100% means everything is done
  const steps = view?.submission?.steps;
  const progress = useMemo(() => {
    const list = steps || [];
    const total = docProgress.total + list.length;
    const completed = docProgress.completed + list.filter((s) => s.done).length;
    return { total, completed, percent: total ? Math.round((completed / total) * 100) : 0 };
  }, [docProgress, steps]);
  const needs = useMemo(() => {
    const base = view?.package?.needs || [];
    const affidavitWaiting = documents.some((d) => d.needs_declaration && d.status !== "approved");
    return affidavitWaiting && !base.includes("outside_activities") ? [...base, "outside_activities"] : base;
  }, [view, documents]);

  const overallStatus = useMemo(() => {
    if (!progress.total) return { label: "Not started", tone: "amber" };
    if (progress.completed === progress.total) return { label: "Completed", tone: "emerald" };
    if (progress.completed > 0) return { label: "In progress", tone: "blue" };
    return { label: "Not started", tone: "amber" };
  }, [documents, progress]);

  if (loading && !view) {
    return (
      <div className="min-h-screen bg-gradient-to-br from-sky-50 via-blue-50 to-indigo-50 flex flex-col items-center justify-center px-4 relative overflow-hidden">
        <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-96 h-96 bg-blue-200/30 blur-3xl rounded-full pointer-events-none" />
        <div className="relative flex flex-col items-center">
          <div className="h-10 w-10 animate-spin rounded-full border-3 border-blue-600 border-b-transparent shadow-sm" />
          <p className="mt-4 text-sm font-medium text-slate-600">Loading your onboarding portal...</p>
        </div>
      </div>
    );
  }

  if (invalid || (!view && loadError)) {
    return (
      <div className="min-h-screen bg-gradient-to-br from-sky-50 via-blue-50 to-indigo-50 flex items-center justify-center px-4">
        <div className="bg-white rounded-3xl shadow-lg border border-blue-100/80 max-w-md w-full p-8 text-center relative overflow-hidden">
          <div className="mx-auto mb-4 grid h-14 w-14 place-items-center rounded-2xl bg-blue-50 text-blue-600 ring-8 ring-blue-50/50">
            <Lock className="h-7 w-7" />
          </div>
          <h1 className="text-xl font-bold text-slate-900 mb-2">{invalid ? "Link Not Available" : "Unable to Load"}</h1>
          <p className="text-sm text-slate-600 leading-relaxed">
            {invalid
              ? "This onboarding link is expired or invalid. Please reach out to your HR contact to request a fresh portal invitation."
              : loadError}
          </p>
          {!invalid && (
            <button
              onClick={load}
              className="mt-6 w-full rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold py-2.5 transition shadow-sm"
            >
              Try Again
            </button>
          )}
        </div>
      </div>
    );
  }

  const orientation = view.orientation || [];
  const detailsInForm = !!view.details_in_form;
  const detailsGiven = !!view.details?.details_submitted_at;
  const submission = view.submission || null;

  const submitAll = async () => {
    setSubmitting(true);
    try {
      const res = await submitSignedPackage(token);
      if (res?.view) setView(res.view);
      if (typeof window !== "undefined") window.scrollTo?.(0, 0);
    } catch (err) {
      setBanner({ type: "error", text: err?.message || "Your documents could not be submitted. Please try again." });
      load();
    } finally {
      setSubmitting(false);
    }
  };

  if (detailsDone) {
    return (
      <DetailsSubmitted
        organizationName={view.organization_name}
        candidateName={view.candidate_name}
        details={view.details}
        phone={view.phone}
        released={detailsDone.released}
        nextActions={detailsDone.nextActions}
      />
    );
  }

  if (submission?.submitted_at) {   // once submitted, the success page is all the new hire sees
    return (
      <OnboardingSubmitted
        organizationName={view.organization_name}
        candidateName={view.candidate_name}
        position={view.position}
        joiningDate={view.joining_date}
        submittedAt={submission.submitted_at}
        documentsCount={docProgress.total}
      />
    );
  }

  return (
    <div className="isolate min-h-screen bg-gradient-to-br from-sky-50 via-blue-50 to-indigo-50 text-slate-800 antialiased relative overflow-hidden">
      {/* Light blue background: soft glows and a faint dot grid (isolate keeps them above the page colour) */}
      <div aria-hidden="true" className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
        <div className="absolute -top-48 left-1/2 -translate-x-1/2 w-[1200px] h-[560px] rounded-full bg-gradient-to-b from-blue-200/70 via-sky-100/50 to-transparent blur-3xl" />
        <div className="absolute top-1/3 -right-40 w-[520px] h-[520px] rounded-full bg-sky-200/50 blur-3xl" />
        <div className="absolute bottom-0 -left-40 w-[520px] h-[520px] rounded-full bg-indigo-200/40 blur-3xl" />
        <div className="absolute inset-0 opacity-[0.35] [background-image:radial-gradient(rgb(147_197_253/0.55)_1px,transparent_1px)] [background-size:22px_22px] [mask-image:linear-gradient(to_bottom,black,transparent_70%)]" />
      </div>

      {/* Modern Top Header Bar */}
      <header className="sticky top-0 z-30 border-b border-blue-100/80 bg-white/85 backdrop-blur-md">
        <div className="max-w-4xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-3 min-w-0">
            <div className="flex items-center gap-2">
              <span className="grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-br from-blue-600 to-indigo-700 text-white font-bold text-sm shadow-xs">
                ZH
              </span>
              <div>
                <span className="text-sm font-bold tracking-tight text-slate-900 block leading-tight">Zoiko HR</span>
                <span className="text-[10px] font-medium text-slate-400 block leading-none">Employee Onboarding</span>
              </div>
            </div>
            {view.organization_name && (
              <span className="hidden sm:inline-flex items-center gap-1 rounded-md bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-700 ring-1 ring-inset ring-blue-600/20 truncate max-w-[200px]">
                {view.organization_name}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2.5">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100/80 px-2.5 py-1 text-xs font-medium text-slate-600">
              <ShieldCheck className="h-3.5 w-3.5 text-blue-600" />
              Secure Portal
            </span>
          </div>
        </div>
      </header>

      {/* Main Container */}
      <main className="max-w-4xl mx-auto px-4 sm:px-6 py-6 sm:py-10 space-y-6">
        {/* Banner alerts */}
        {banner.text && (
          <div
            className={`flex items-start justify-between gap-3 rounded-2xl border px-4 py-3 text-sm transition-all shadow-xs ${
              banner.type === "success"
                ? "border-emerald-200 bg-emerald-50/90 text-emerald-800"
                : "border-rose-200 bg-rose-50/90 text-rose-800"
            }`}
          >
            <div className="flex items-center gap-2 min-w-0">
              {banner.type === "success" ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
              ) : (
                <AlertCircle className="h-4 w-4 text-rose-600 shrink-0" />
              )}
              <span className="break-words font-medium">{banner.text}</span>
            </div>
            <button
              onClick={() => setBanner({ type: "", text: "" })}
              aria-label="Dismiss"
              className="shrink-0 p-1 font-bold text-slate-400 hover:text-slate-600 leading-none"
            >
              &times;
            </button>
          </div>
        )}

        {/* Hero Card */}
        <section className="relative overflow-hidden rounded-3xl border border-blue-100/90 bg-white p-4 sm:p-8 shadow-sm">
          {/* Top highlight bar */}
          <div className="absolute top-0 left-0 right-0 h-1.5 bg-gradient-to-r from-blue-600 via-indigo-600 to-sky-400" />

          <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-4">
            <div className="flex items-start gap-4">
              <div className="grid h-12 w-12 sm:h-14 sm:w-14 shrink-0 place-items-center rounded-2xl bg-gradient-to-br from-blue-600 to-indigo-700 text-white font-bold text-lg sm:text-xl shadow-md ring-4 ring-blue-50">
                {(view.candidate_name || "NH").slice(0, 2).toUpperCase()}
              </div>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h1 className="break-words text-xl sm:text-2xl font-bold tracking-tight text-slate-900">
                    Welcome, {view.candidate_name}!
                  </h1>
                  <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold capitalize ${
                    overallStatus.tone === "emerald"
                      ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                      : overallStatus.tone === "blue"
                      ? "bg-blue-50 text-blue-700 border border-blue-200"
                      : "bg-amber-50 text-amber-700 border border-amber-200"
                  }`}>
                    <span className={`h-1.5 w-1.5 rounded-full ${
                      overallStatus.tone === "emerald"
                        ? "bg-emerald-600"
                        : overallStatus.tone === "blue"
                        ? "bg-blue-600"
                        : "bg-amber-600"
                    }`} />
                    Status: {overallStatus.label}
                  </span>
                </div>
              </div>
            </div>
          </div>

          {/* full width under the name (not squeezed beside the avatar on a phone); long messages fold behind "Read more" */}
          {/* rendered by the server: the same words as the welcome e-mail */}
          <WelcomeMessage blocks={view.welcome_blocks} signature={view.welcome_signature} />

          {/* Key metadata grid */}
          <div className="mt-5 grid grid-cols-2 sm:grid-cols-4 gap-2.5 sm:gap-3">
            <div className="rounded-2xl border border-slate-100 bg-slate-50/70 p-3 sm:p-3.5 transition">
              <div className="flex items-center gap-2 text-xs font-medium text-slate-400 mb-1">
                <Briefcase className="h-3.5 w-3.5 text-blue-600" />
                Position
              </div>
              <p className="text-sm font-semibold text-slate-800 break-words">{view.position || "—"}</p>
            </div>

            <div className="rounded-2xl border border-slate-100 bg-slate-50/70 p-3 sm:p-3.5 transition">
              <div className="flex items-center gap-2 text-xs font-medium text-slate-400 mb-1">
                <Building2 className="h-3.5 w-3.5 text-blue-600" />
                Department
              </div>
              <p className="text-sm font-semibold text-slate-800 break-words">{view.department_name || "—"}</p>
            </div>

            <div className="rounded-2xl border border-slate-100 bg-slate-50/70 p-3 sm:p-3.5 transition">
              <div className="flex items-center gap-2 text-xs font-medium text-slate-400 mb-1">
                <Calendar className="h-3.5 w-3.5 text-blue-600" />
                Start Date
              </div>
              <p className="text-sm font-semibold text-slate-800 truncate">
                {view.joining_date ? formatDate(view.joining_date) : "To be confirmed"}
              </p>
            </div>

            <div className="rounded-2xl border border-slate-100 bg-slate-50/70 p-3 sm:p-3.5 transition">
              <div className="flex items-center gap-2 text-xs font-medium text-slate-400 mb-1">
                <User className="h-3.5 w-3.5 text-blue-600" />
                Manager
              </div>
              <p className="text-sm font-semibold text-slate-800 break-words">{view.manager_name || "HR Team"}</p>
            </div>
          </div>

          {/* Progress Overview */}
          {progress.total > 0 && (
            <div className="mt-6 pt-5 border-t border-slate-100">
              <div className="flex items-center justify-between gap-2 text-xs font-medium mb-2">
                <span className="text-slate-600 font-semibold">Onboarding Completion Progress</span>
                <span className="text-blue-700 font-bold">{progress.completed} of {progress.total} items completed ({progress.percent}%)</span>
              </div>
              <div className="h-2.5 w-full rounded-full bg-slate-100 overflow-hidden">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-blue-600 to-indigo-600 transition-all duration-500 ease-out"
                  style={{ width: `${progress.percent}%` }}
                />
              </div>
            </div>
          )}

          {view.expires_at && (
            <div className="mt-4 flex items-center gap-1.5 text-[11px] text-slate-400">
              <Clock className="h-3 w-3" />
              <span>This private onboarding link remains active until {formatDate(view.expires_at)}.</span>
            </div>
          )}
        </section>

        {/* Section 1: Signable Documents (Requires Electronic Signature) */}
        {signableDocs.length + pendingSignatures.length > 0 && (
          <section className="space-y-3" aria-label="Required signatures">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="grid h-6 w-6 place-items-center rounded-lg bg-blue-600 text-white shadow-xs">
                  <PenTool className="h-3.5 w-3.5" />
                </span>
                <h2 className="text-base font-bold text-slate-900 tracking-tight">
                  Required Signatures ({signableDocs.filter((d) => d.status === "approved").length} of {signableDocs.length + pendingSignatures.length} signed)
                </h2>
              </div>
              <SignaturesBadge open={signableDocs.some((d) => d.status !== "approved")} waiting={pendingSignatures.length > 0} />
            </div>

            <div className="space-y-3">
              {signableDocs.map((doc) => (
                <SignableDocCard
                  key={doc.id}
                  doc={doc}
                  token={token}
                  onUpdated={applyView}
                  onError={(text) => setBanner({ type: "error", text })}
                />
              ))}
              {pendingSignatures.map((doc) => <PendingDocCard key={doc.category} doc={doc} />)}
            </div>

            <p className="flex items-center gap-1.5 px-1 text-xs text-slate-500">
              <ShieldCheck className="h-3.5 w-3.5 text-blue-600" />
              HR is told as soon as you sign. When everything is done, submit at the bottom of this page.
            </p>
          </section>
        )}

        {needs.length > 0 && (
          <section className="space-y-3 rounded-3xl border border-amber-200 bg-amber-50/50 p-5 sm:p-6">
            <div className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 text-amber-600" />
              <h2 className="text-base font-bold tracking-tight text-slate-900">Still needed from you</h2>
            </div>
            <p className="text-xs text-slate-600">
              Some of your agreements are prepared as soon as you give these details. They appear above for signing straight away.
            </p>
            {needs.includes("address") && (
              <a href={detailsInForm ? "#portal-form-HR-ONB-001" : "#portal-details"} className="block rounded-2xl border border-slate-200 bg-white p-4 text-sm font-medium text-blue-700 hover:bg-blue-50/40">
                Add your residential address {detailsInForm ? "on the New starter information form" : "below"} – it is printed in your Non-Disclosure Agreement and Employment Contract. →
              </a>
            )}
            {needs.includes("outside_activities") && (
              <OutsideActivitiesCard token={token} onUpdated={applyView} onError={(text) => setBanner({ type: "error", text })} />
            )}
          </section>
        )}

        {ackDocs.length > 0 && (
          <section className="space-y-3">
            <div className="flex items-center gap-2">
              <span className="grid h-6 w-6 place-items-center rounded-lg bg-sky-600 text-white shadow-xs"><FileText className="h-3.5 w-3.5" /></span>
              <h2 className="text-base font-bold tracking-tight text-slate-900">
                To read and acknowledge ({ackDocs.filter((d) => d.status === "approved").length} of {ackDocs.length})
              </h2>
            </div>
            {ackDocs.map((doc) => (
              <AcknowledgeDocCard key={doc.id} doc={doc} token={token} ack={view.package}
                onUpdated={applyView} onError={(text) => setBanner({ type: "error", text })} />
            ))}
          </section>
        )}

        {pendingOthers.length > 0 && (
          <section className="space-y-3" aria-label="Documents on their way">
            <h2 className="text-base font-bold tracking-tight text-slate-900">On their way to you</h2>
            {pendingOthers.map((doc) => <PendingDocCard key={doc.category} doc={doc} />)}
          </section>
        )}

        {/* Section 2: Structured Forms (Cleaned, Emergency Contacts Excluded) */}
        <PortalStructuredForms token={token} onChanged={refreshStatus} />

        {/* Section 3: Operational Templates & Corporate Handbooks */}
        {operationalDocs.length > 0 && (
          <section className="rounded-3xl border border-blue-100/90 bg-white p-5 sm:p-6 shadow-sm space-y-4">
            <div className="flex items-center justify-between gap-2 border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <span className="grid h-6 w-6 place-items-center rounded-lg bg-slate-100 text-slate-700">
                  <FileText className="h-3.5 w-3.5" />
                </span>
                <h2 className="text-base font-bold text-slate-900 tracking-tight">
                  For information (no action needed)
                </h2>
              </div>
              <span className="text-xs text-slate-400 font-medium">{operationalDocs.length} documents</span>
            </div>

            <div className="space-y-1">
              {operationalDocs.map((doc) => (
                <OperationalDocRow
                  key={doc.id}
                  doc={doc}
                  token={token}
                  onError={(text) => setBanner({ type: "error", text })}
                />
              ))}
            </div>
          </section>
        )}

        {/* Section 4: Uploadable / Verification Documents */}
        {uploadableDocs.length > 0 && (
          <section className="rounded-3xl border border-blue-100/90 bg-white p-5 sm:p-6 shadow-sm space-y-4">
            <div className="flex items-center justify-between gap-2 border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <span className="grid h-6 w-6 place-items-center rounded-lg bg-amber-50 text-amber-600">
                  <Upload className="h-3.5 w-3.5" />
                </span>
                <h2 className="text-base font-bold text-slate-900 tracking-tight">Verification Documents</h2>
              </div>
              <span className="text-xs text-slate-400 font-medium">{uploadableDocs.length} items</span>
            </div>

            <div className="grid grid-cols-1 gap-3">
              {uploadableDocs.map((doc) => (
                <UploadableDocRow
                  key={doc.id}
                  doc={doc}
                  token={token}
                  onUpdated={applyView}
                  onError={(text) => setBanner({ type: "error", text })}
                />
              ))}
            </div>
          </section>
        )}

        {/* My documents: status, preview / download of the hire's own copies, ZIP, resubmit when returned */}
        <PortalMyDocuments token={token} refreshKey={view} onUpdated={applyView}
          onError={(text) => setBanner({ type: "error", text })} />

        {/* Section 5: Personal Details. Asked on the New starter form while it is open (HR Admin BUG-15); afterwards the
            details given there are shown, and can be updated. */}
        {!detailsInForm && (
        <section id="portal-details" className="scroll-mt-20 rounded-3xl border border-blue-100/90 bg-white p-5 sm:p-7 shadow-sm">
          <div className="border-b border-slate-100 pb-4 mb-5">
            <div className="flex items-center gap-2">
              <span className="grid h-6 w-6 place-items-center rounded-lg bg-indigo-50 text-indigo-600">
                <User className="h-3.5 w-3.5" />
              </span>
              <h2 className="text-base font-bold text-slate-900 tracking-tight">Your Contact & Address Details</h2>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              {detailsGiven && !editDetails
                ? "Taken from your New starter information form. Update them here if something changes."
                : "Provide your residential address and contact phone number to finalize your employee profile."}
            </p>
          </div>

          {view.details?.details_submitted_at && (
            <p className="-mt-2 mb-4 inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700 ring-1 ring-inset ring-blue-600/20">
              <CheckCircle2 className="h-3.5 w-3.5" /> Submitted on {formatDate(view.details.details_submitted_at)}. You can update them below.
            </p>
          )}
          {detailsGiven && !editDetails ? (
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <p className="min-w-0 break-words text-sm text-slate-700">
                {[details.phone, details.address, details.city, details.state, details.postal_code, details.country].filter(Boolean).join(", ")}
              </p>
              <button type="button" onClick={() => setEditDetails(true)}
                className="inline-flex min-h-10 shrink-0 items-center justify-center rounded-xl border border-slate-200 bg-white px-4 text-sm font-semibold text-slate-700 hover:bg-slate-50">
                Update details
              </button>
            </div>
          ) : (
          <form onSubmit={saveDetails} noValidate className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {DETAIL_FIELDS.map((f) => {
              const err = detailErrors[f.key];
              const inputCls = `w-full min-h-10 rounded-xl border px-3.5 py-2 text-sm bg-slate-50/50 focus:bg-white focus:ring-2 transition outline-none ${
                err ? "border-rose-300 focus:border-rose-500 focus:ring-rose-100" : "border-slate-200 focus:border-blue-500 focus:ring-blue-100"}`;
              const setValue = (value) => {
                setDetails((prev) => ({ ...prev, [f.key]: value }));
                if (err) setDetailErrors((prev) => ({ ...prev, [f.key]: undefined }));
              };
              return (
                <div key={f.key} className={f.wide ? "min-w-0 sm:col-span-2" : "min-w-0"}>
                  <label htmlFor={`pd-${f.key}`} className="block text-xs font-semibold text-slate-700 mb-1.5">
                    {f.label}{f.required && <span className="text-blue-600" aria-hidden="true"> *</span>}
                  </label>
                  {f.key === "phone" ? (
                    <PhoneField
                      id={`pd-${f.key}`}
                      value={details.phone}
                      country={details.country}
                      onChange={setValue}
                      onCountryChange={(iso) => {
                        if (countryManual) return;
                        const matched = countryName(iso);
                        if (!matched) return;
                        setDetails((prev) => ({ ...prev, country: matched }));
                        setDetailErrors((prev) => (prev.country ? { ...prev, country: undefined } : prev));
                      }}
                      invalid={!!err}
                      required
                      describedBy={err ? `pd-${f.key}-error` : undefined}
                      className={inputCls}
                    />
                  ) : f.key === "country" ? (
                    <SearchableSelect
                      id={`pd-${f.key}`}
                      value={details.country}
                      onChange={(next) => {
                        setCountryManual(Boolean(next));
                        setValue(next);
                      }}
                      options={COUNTRY_OPTIONS}
                      placeholder={f.placeholder}
                      ariaLabel={f.label}
                      searchLabel="Search countries"
                      listLabel="Countries"
                      searchPlaceholder="Search country or code"
                      noMatchText="No country matches"
                      invalid={!!err}
                      describedBy={err ? `pd-${f.key}-error` : undefined}
                      className={inputCls}
                    />
                  ) : (
                    <input
                      id={`pd-${f.key}`}
                      type={f.type || "text"}
                      value={details[f.key]}
                      placeholder={f.key === "postal_code" ? (postalExample(details.country) || f.placeholder) : f.placeholder}
                      required={f.required}
                      aria-invalid={err ? "true" : undefined}
                      aria-describedby={err ? `pd-${f.key}-error` : undefined}
                      onChange={(e) => setValue(e.target.value)}
                      className={inputCls}
                    />
                  )}
                  {err && <p id={`pd-${f.key}-error`} className="mt-1 text-xs text-rose-600">{err}</p>}
                </div>
              );
            })}

            <div className="sm:col-span-2 mt-2 flex flex-col-reverse gap-3 border-t border-slate-100 pt-5 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-xs text-slate-400"><span className="text-blue-600">*</span> Required. Your details are shared only with HR.</p>
              <button
                type="submit"
                disabled={saving}
                className="inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-7 py-2.5 text-sm font-semibold text-white shadow-sm shadow-blue-600/20 transition hover:bg-blue-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 disabled:opacity-60 sm:w-auto"
              >
                {saving ? "Submitting…" : view.details?.details_submitted_at ? "Update details" : "Submit details"}
                {!saving && <ArrowRight className="h-4 w-4" />}
              </button>
            </div>
          </form>
          )}
        </section>
        )}

        {/* Section 6: Orientation (if any) */}
        {orientation.length > 0 && (
          <section className="rounded-3xl border border-blue-100/90 bg-white p-5 sm:p-6 shadow-sm space-y-3">
            <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
              <span className="grid h-6 w-6 place-items-center rounded-lg bg-blue-50 text-blue-600">
                <Calendar className="h-3.5 w-3.5" />
              </span>
              <h2 className="text-base font-bold text-slate-900 tracking-tight">Orientation Schedule</h2>
            </div>
            <ul className="divide-y divide-slate-100">
              {orientation.map((o, i) => (
                <li key={`${o.title}-${i}`} className="py-3 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                  <div className="min-w-0">
                    <p className="font-semibold text-slate-800 text-sm break-words">{o.title}</p>
                    <p className="text-xs text-slate-500 mt-0.5">
                      {[o.date && formatDate(o.date), o.time, o.location].filter(Boolean).join(" · ")}
                    </p>
                  </div>
                  {/^https?:\/\//i.test(o.meeting_link || "") && (
                    <a
                      href={o.meeting_link}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="shrink-0 inline-flex items-center justify-center rounded-xl bg-blue-50 hover:bg-blue-100 text-blue-700 text-xs font-semibold px-4 py-1.5 transition"
                    >
                      Join Meeting
                    </a>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}

        {submission && !submission.submitted_at && (
          <SubmitSection submission={submission} onSubmit={submitAll} submitting={submitting} />
        )}

        {/* Footer */}
        <footer className="pt-6 pb-12 text-center space-y-2">
          <p className="text-xs text-slate-400">
            Zoiko HR Platform · Protected by enterprise-grade 256-bit SSL encryption.
          </p>
          <p className="text-[11px] text-slate-400">
            Have questions or need assistance? Reply directly to your welcome email from HR.
          </p>
        </footer>
      </main>
    </div>
  );
}
