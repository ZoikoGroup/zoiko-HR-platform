import React, { useEffect } from "react";
import { Menu } from "lucide-react";
import { Link } from "react-router-dom";
import UserMenu from "./UserMenu";
import { useAuth } from "../context/AuthContext";
import { ROLE_LABELS, ROLES } from "../config/roles";
import NotificationBell from "./NotificationBell";
import logo from "../assets/zoikohr-logo-svg.svg";

/**
 * Header component for the app shell.
 * - Shows the Zoiko HR logo (links to the signed-in user's home, B14) and a role-based badge.
 * - Provides a mobile menu button (hamburger) to toggle the sidebar.
 */
export default function Header({ onMenuClick, onSearch }) {
  const { role, getFirstAccessibleRoute, defaultRedirect } = useAuth();
  // B14: "/" is not a home page (it sends visitors to /login); the logo goes to this role's dashboard.
  const home = getFirstAccessibleRoute?.() || defaultRedirect || "/";
  // Keyboard shortcut for command palette
  useEffect(() => {
    const handler = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (onSearch) onSearch();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onSearch]);

  return (
    <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur-xl backdrop-saturate-150 rounded-b-xl">
      <div className="mx-auto flex h-16 min-w-0 max-w-7xl items-center gap-2 px-3 sm:gap-4 sm:px-6 lg:px-8">
        {/* Mobile menu button */}
        <button
          type="button"
          onClick={onMenuClick}
          className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 lg:hidden"
          aria-label="Open sidebar"
        >
          <Menu className="h-5 w-5" />
        </button>

        {/* Branding */}
        <div className="flex min-w-0 items-center gap-2">
          <Link to={home} aria-label="Zoiko HR home"><img src={logo} alt="Zoiko HR" className="h-7 w-auto object-contain" /></Link>
          <span className="hidden rounded-full border border-blue-500/25 bg-blue-500/10 px-2.5 py-0.5 text-xs font-semibold text-blue-600 sm:inline-flex">
            {ROLE_LABELS[role] ?? "Super Admin"}
          </span>
        </div>

        {/* User menu */}
        <div className="ml-auto flex items-center gap-3">
          {/* Recipients only: super admins send from their own Notification Center. */}
          {role && role !== ROLES.SUPER_ADMIN && <NotificationBell role={role} />}
          <UserMenu />
        </div>
      </div>
    </header>
  );
}
