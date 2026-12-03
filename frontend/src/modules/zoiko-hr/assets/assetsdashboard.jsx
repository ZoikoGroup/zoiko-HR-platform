import { useState, useEffect } from "react";
import {
  Package, UserCheck, PackageCheck, Wrench, PlusCircle, FileText, BarChart3, LayoutDashboard, PieChart, Layers, Zap,
  ArrowRight, ClipboardList, PackagePlus, Loader2, AlertCircle,
} from "lucide-react";
import { getAssetDashboard } from "../../../service/hrService";
import Maintenance from "./maintenance";
import AssetReports from "./reports";
import {
  AssetGlyph, AssetsShell, EmptyState, Notice, SectionCard, StatTile, StatusDistribution,
} from "../../organization-admin/assetsUi";

const TABS = [
  { key: "overview", label: "Overview", icon: BarChart3 },
  { key: "maintenance", label: "Maintenance", icon: Wrench },
  { key: "reports", label: "Reports", icon: FileText },
];

// donut colours for the categories, in order
const DONUT = ["#3b82f6", "#8b5cf6", "#10b981", "#f59e0b", "#06b6d4", "#f43f5e", "#64748b"];

function CategoryDonut({ breakdown = [] }) {
  const rows = breakdown.filter((c) => c?.count > 0).sort((a, b) => b.count - a.count);
  const top = rows.slice(0, 6);
  const rest = rows.slice(6).reduce((n, c) => n + c.count, 0);
  const parts = rest > 0 ? [...top, { category: "Other categories", count: rest }] : top;
  const sum = parts.reduce((n, c) => n + c.count, 0);
  if (!sum) return <EmptyState icon={PieChart} title="No categories yet">Give assets a category to see the mix here.</EmptyState>;
  let at = 0;
  const stops = parts.map((c, i) => {
    const from = (at / sum) * 360;
    at += c.count;
    return `${DONUT[i % DONUT.length]} ${from}deg ${(at / sum) * 360}deg`;
  });
  return (
    <div className="flex flex-col items-center gap-6 sm:flex-row">
      <div className="relative h-40 w-40 shrink-0 rounded-full" role="img"
        aria-label={parts.map((c) => `${c.category}: ${c.count}`).join(", ")}
        style={{ background: `conic-gradient(${stops.join(", ")})` }}>
        <div className="absolute inset-5 grid place-items-center rounded-full bg-white text-center dark:bg-[#1e293b]">
          <div>
            <p className="font-['Sora',system-ui,sans-serif] text-2xl font-bold text-slate-900 dark:text-slate-100">{sum}</p>
            <p className="text-[11px] uppercase tracking-wide text-slate-400">assets</p>
          </div>
        </div>
      </div>
      <ul className="w-full space-y-2.5">
        {parts.map((c, i) => (
          <li key={c.category} className="flex items-center gap-3">
            <span aria-hidden="true" className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: DONUT[i % DONUT.length] }} />
            <AssetGlyph name="" category={c.category} size="sm" />
            <span className="min-w-0 flex-1 truncate text-sm font-medium text-slate-700 dark:text-slate-200">{c.category}</span>
            <span className="text-sm font-bold text-slate-900 dark:text-slate-100">{c.count}</span>
            <span className="w-10 text-right text-xs text-slate-400">{Math.round((c.count / sum) * 100)}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function QuickLink({ href, icon: Icon, title, text }) {
  return (
    <a href={href} className="group flex items-center gap-3 rounded-xl border border-slate-200 p-3 transition hover:-translate-y-0.5 hover:border-blue-200 hover:bg-blue-50/40 hover:shadow-sm dark:border-[#334155] dark:hover:bg-slate-700/30">
      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-[#0E1B38] text-blue-200"><Icon size={18} aria-hidden="true" /></span>
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-semibold text-slate-800 dark:text-slate-100">{title}</span>
        <span className="block truncate text-xs text-slate-500 dark:text-slate-400">{text}</span>
      </span>
      <ArrowRight size={16} className="text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-blue-500" aria-hidden="true" />
    </a>
  );
}

function OverviewTab({ dashboard }) {
  const {
    total_assets = 0, assigned_count = 0, available_count = 0,
    maintenance_count = 0, recently_added = 0,
    category_breakdown = [], status_breakdown = [],
  } = dashboard;

  return (
    <>
      <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-3 xl:grid-cols-5">
        <StatTile label="Total Assets" value={total_assets} icon={Package} tone="slate" hint="everything the organization holds" />
        <StatTile label="Assigned" value={assigned_count} of={total_assets} icon={UserCheck} tone="blue" />
        <StatTile label="Available" value={available_count} of={total_assets} icon={PackageCheck} tone="green" />
        <StatTile label="Under Maintenance" value={maintenance_count} of={total_assets} icon={Wrench} tone="amber" />
        <StatTile label="Recently Added" value={recently_added} icon={PlusCircle} tone="violet" hint="in the last 30 days" />
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-5">
        <div className="xl:col-span-3">
          <SectionCard title="Category Breakdown" subtitle="What your assets are" icon={PieChart} bodyClass="p-5">
            <CategoryDonut breakdown={category_breakdown} />
          </SectionCard>
        </div>
        <div className="space-y-6 xl:col-span-2">
          <SectionCard title="Status Distribution" subtitle="Where every asset is right now" icon={Layers} bodyClass="p-5">
            {status_breakdown.some((s) => s?.count > 0)
              ? <StatusDistribution breakdown={status_breakdown} total={total_assets} />
              : <p className="py-6 text-center text-xs text-slate-400">No data available</p>}
          </SectionCard>
          <SectionCard title="Quick actions" icon={Zap} bodyClass="space-y-2 p-4">
            <QuickLink href="/organization-admin/assets" icon={PackagePlus} title="Add or assign assets" text="Open the inventory" />
            <QuickLink href="/organization-admin/assets/requests" icon={ClipboardList} title="Review requests" text="Approve and hand over what employees asked for" />
          </SectionCard>
        </div>
      </div>
    </>
  );
}

export default function AssetsDashboard() {
  const [activeTab, setActiveTab] = useState("overview");
  const [dashboard, setDashboard] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let mounted = true;
    const fetch = async () => {
      setLoading(true);
      setError(null);
      try {
        const data = await getAssetDashboard();
        if (mounted) setDashboard(data);
      } catch (err) {
        if (mounted) setError(err.message || "Failed to load dashboard");
      } finally {
        if (mounted) setLoading(false);
      }
    };
    fetch();
    return () => { mounted = false; };
  }, []);

  const renderContent = () => {
    if (activeTab === "maintenance") return <Maintenance />;
    if (activeTab === "reports") return <AssetReports />;
    if (loading) {
      return (
        <div className="flex items-center justify-center py-20">
          <Loader2 className="h-7 w-7 animate-spin text-blue-500" />
          <span className="ml-3 text-slate-500">Loading dashboard...</span>
        </div>
      );
    }
    if (error || !dashboard) {
      return <Notice tone="red" icon={AlertCircle}>Error: {error || "No data returned"}</Notice>;
    }
    return <OverviewTab dashboard={dashboard} />;
  };

  const total = dashboard?.total_assets;
  const inUse = typeof total === "number" && total > 0 ? `${Math.round(((dashboard?.assigned_count || 0) / total) * 100)}%` : "—";

  return (
    <AssetsShell page="Overview" title="Assets Dashboard" icon={LayoutDashboard}
      subtitle="Overview of company asset inventory and status"
      highlights={dashboard ? [
        { label: "Total", value: total ?? 0 },
        { label: "In use", value: inUse },
        { label: "Categories", value: (dashboard.category_breakdown || []).length },
      ] : []}>
      <div className="flex w-fit max-w-full gap-1 overflow-x-auto rounded-2xl border border-slate-200 bg-white p-1 shadow-sm dark:border-[#334155] dark:bg-[#1e293b]" role="tablist" aria-label="Dashboard views">
        {TABS.map((tab) => (
          <button key={tab.key} type="button" role="tab" aria-selected={activeTab === tab.key}
            onClick={() => setActiveTab(tab.key)}
            className={`flex shrink-0 items-center gap-2 whitespace-nowrap rounded-xl px-4 py-2 text-sm font-semibold transition-colors ${
              activeTab === tab.key ? "bg-[#0E1B38] text-white shadow-sm" : "text-slate-500 hover:bg-slate-50 hover:text-slate-800 dark:hover:bg-slate-700/40"}`}>
            <tab.icon size={16} aria-hidden="true" />{tab.label}
          </button>
        ))}
      </div>
      {renderContent()}
    </AssetsShell>
  );
}
