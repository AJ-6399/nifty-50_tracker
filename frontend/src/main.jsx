import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, NavLink, Route, Routes } from "react-router-dom";
import "./app.css";
import Compare from "./pages/Compare.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import DataStatus from "./pages/DataStatus.jsx";
import Options from "./pages/Options.jsx";
import Reports from "./pages/Reports.jsx";
import Strategy from "./pages/Strategy.jsx";

const MENU = [
  ["/", "Dashboard"],
  ["/strategy/round_levels", "Round levels"],
  ["/strategy/chart_patterns", "Chart patterns"],
  ["/strategy/previous_day", "Previous day"],
  ["/compare", "Compare"],
  ["/options", "Options"],
  ["/reports", "Reports"],
  ["/data", "Data"],
];

function App() {
  return (
    <>
      <nav className="border-b border-line bg-card">
        <div className="mx-auto flex max-w-7xl flex-wrap gap-x-1 px-4 py-2 text-sm">
          {MENU.map(([to, name]) => (
            <NavLink key={to} to={to} end className={({ isActive }) => `rounded px-3 py-1.5 ${isActive ? "bg-page font-semibold" : "text-muted hover:text-text"}`}>{name}</NavLink>
          ))}
        </div>
      </nav>
      <main className="mx-auto max-w-7xl px-4 py-6">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/strategy/:name" element={<Strategy />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/results" element={<Compare />} />
          <Route path="/options" element={<Options />} />
          <Route path="/reports" element={<Reports />} />
          <Route path="/data" element={<DataStatus />} />
          <Route path="*" element={<p>There is no page at this address.</p>} />
        </Routes>
      </main>
    </>
  );
}

createRoot(document.getElementById("root")).render(<StrictMode><BrowserRouter><App /></BrowserRouter></StrictMode>);
