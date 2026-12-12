import { NavLink, useLocation } from "react-router-dom";
import { useAuth, ROLE_HOME } from "../lib/auth";
import { ConnectionStatusBadge, RuntimeModeBadge } from "./StatusBadges";

export default function Navbar() {
  const { me, logout } = useAuth();
  const location = useLocation();
  if (!me || location.pathname === "/") return null;
  return (
    <header className="sticky top-0 z-20 border-b border-navy-900/10 bg-navy-700 text-white shadow-sm">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-4 sm:px-6 py-3">
        <div className="flex items-center gap-2 sm:gap-3 min-w-0">
          <span className="text-xl shrink-0" aria-hidden>🫀</span>
          <div className="truncate">
            <span className="font-display text-base sm:text-lg font-bold tracking-tight">LifeLine AI</span>
            <span className="ml-2 hidden pill bg-white/10 text-white/80 uppercase text-[10px] tracking-wider sm:inline-flex">
              {me.staff_role ? `${me.role} · ${me.staff_role}` : me.role}
            </span>
          </div>
          <div className="ml-1 sm:ml-2 flex items-center gap-1.5 shrink-0">
            <ConnectionStatusBadge />
            <RuntimeModeBadge />
          </div>
        </div>
        <nav className="flex flex-wrap items-center gap-2.5 sm:gap-4 text-xs sm:text-sm">
          <NavLink
            to={ROLE_HOME[me.role]}
            end
            className={({ isActive }) =>
              `font-medium transition hover:text-teal-200 ${isActive ? "text-teal-200" : "text-white/80"}`
            }
          >
            Dashboard
          </NavLink>
          {me.role === "patient" && (
            <NavLink
              to="/family"
              end
              className={({ isActive }) =>
                `font-medium transition hover:text-teal-200 ${isActive ? "text-teal-200" : "text-white/80"}`
              }
            >
              Households
            </NavLink>
          )}
          <NavLink
            to="/"
            end
            className={({ isActive }) =>
              `font-medium transition hover:text-teal-200 ${isActive ? "text-teal-200" : "text-white/80"}`
            }
          >
            About
          </NavLink>
          <span className="hidden text-xs text-white/60 sm:inline">
            {me.full_name}
          </span>
          <button
            onClick={logout}
            className="btn-secondary !bg-transparent !text-white !border-white/25 hover:!bg-white/10 text-xs px-2.5 py-1"
          >
            Log out
          </button>
        </nav>
      </div>
    </header>
  );
}
