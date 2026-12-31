import { useEffect, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { switchTheme, useDark } from "./lib.js";
import { useSession } from "./session.jsx";

// Each icon is one line drawing on a 24 by 24 grid.
const ICONS = {
  dashboard: "M4 13h6V4H4zM14 20h6v-9h-6zM4 20h6v-3H4zM14 7h6V4h-6z",
  options: "M3 5c3 9 8 13 18 14M3 19h18",
  round_levels: "M3 7h18M3 17h18M5 14l4-4 4 3 6-6",
  chart_patterns: "M3 18l4-6 3 3 4-10 3 8 4-3",
  previous_day: "M7 4v16M4 8h6v8H4zM17 4v16M14 7h6v6h-6z",
  compare: "M5 20V10M12 20V4M19 20v-7",
  reports: "M6 3h8l4 4v14H6zM9 12h6M9 16h6",
  data: "M4 6c0-4 16-4 16 0v12c0 4-16 4-16 0zM4 6c0 4 16 4 16 0M4 12c0 4 16 4 16 0",
  accounts: "M12 12a4 4 0 100-8 4 4 0 000 8zM4 21c1-8 15-8 16 0",
  menu: "M4 7h16M4 12h16M4 17h16",
  close: "M6 6l12 12M18 6L6 18",
  sun: "M12 8a4 4 0 100 8 4 4 0 000-8zM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M19 5l-1.5 1.5M6.5 17.5L5 19",
  moon: "M20 14A8 8 0 1110 4a7 7 0 0010 10z",
};
export const Icon = ({ name }) => (
  <svg viewBox="0 0 24 24" className="size-5 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={ICONS[name]} /></svg>
);

export function Brand() {
  return (
    <Link to="/" className="flex items-center gap-2.5 text-ink-text">
      <svg viewBox="0 0 32 32" className="size-8" aria-hidden="true"><path d="M11 5v22M21 5v22" stroke="var(--gold)" strokeWidth="2" /><path d="M7.5 13h7v9h-7zM17.5 10h7v9h-7z" fill="var(--gold)" /></svg>
      <span className="wide font-bold">Nifty50 Analytics</span>
    </Link>
  );
}

const MENU = [
  ["Market", [["/", "Dashboard", "dashboard"], ["/options", "Options", "options"], ["/reports", "Reports", "reports"]]],
  ["Strategies", [["/strategy/round_levels", "Round levels", "round_levels"], ["/strategy/chart_patterns", "Chart patterns", "chart_patterns"],
    ["/strategy/previous_day", "Previous day", "previous_day"], ["/compare", "Compare", "compare"]]],
];
const FOR_ADMINS = ["Admin", [["/data", "Data status", "data"], ["/accounts", "Accounts", "accounts"]]];

/** The frame around every page: the menu at the side, or behind a button on a phone. */
export default function Shell({ children }) {
  const { user, admin, logOut } = useSession(), dark = useDark(), [open, setOpen] = useState(false), { pathname } = useLocation(), go = useNavigate();
  useEffect(() => { setOpen(false); window.scrollTo(0, 0); }, [pathname]);
  const quiet = "flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-ink-muted transition-colors hover:bg-ink-2 hover:text-ink-text";
  return (
    <div className="lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]">
      <aside className="on-ink sticky top-0 z-20 flex flex-col bg-ink px-3 py-3 text-ink-text lg:h-screen lg:py-5">
        <div className="flex items-center justify-between px-2">
          <Brand />
          <button className="rounded-lg p-2 lg:hidden" aria-expanded={open} aria-label={open ? "Close the menu" : "Open the menu"} onClick={() => setOpen(!open)}><Icon name={open ? "close" : "menu"} /></button>
        </div>
        <div className={`${open ? "flex" : "hidden"} max-h-[calc(100dvh-4rem)] flex-1 flex-col overflow-y-auto lg:flex lg:max-h-none`}>
          <nav aria-label="Pages">
            {[...MENU, ...(admin ? [FOR_ADMINS] : [])].map(([group, pages]) => (
              <div key={group} className="mt-6">
                <h2 className="px-3 pb-1.5 text-xs font-medium text-ink-muted">{group}</h2>
                {pages.map(([to, name, icon]) => (
                  <NavLink key={to} to={to} end className={({ isActive }) => `flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors ${isActive ? "bg-ink-2 font-semibold text-gold" : "text-ink-muted hover:bg-ink-2 hover:text-ink-text"}`}>
                    <Icon name={icon} />{name}
                  </NavLink>
                ))}
              </div>
            ))}
          </nav>
          <div className="mt-8 border-t border-ink-line pt-3 lg:mt-auto">
            <button className={`${quiet} w-full`} onClick={switchTheme}><Icon name={dark ? "sun" : "moon"} />{dark ? "Light theme" : "Dark theme"}</button>
            <NavLink to="/account" className={quiet}><Icon name="accounts" /><span className="min-w-0 truncate">{user.name}, {user.role}</span></NavLink>
            <button className={`${quiet} w-full`} onClick={() => { go("/"); logOut(); }}><span className="size-5" />Log out</button>
          </div>
        </div>
      </aside>
      <main className="mx-auto w-full min-w-0 max-w-[88rem] px-4 py-6 sm:px-6 lg:px-8 lg:py-8">{children}</main>
    </div>
  );
}
