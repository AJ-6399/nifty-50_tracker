import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import "./app.css";
import Home from "./pages/Home.jsx";
import Login from "./pages/Login.jsx";
import { SessionProvider, useSession } from "./session.jsx";
import Shell from "./shell.jsx";
import { Button, Waiting } from "./ui.jsx";

// Each page is a file of its own that loads when it is first opened, so the home page stays small.
const Accounts = lazy(() => import("./pages/Accounts.jsx"));
const Compare = lazy(() => import("./pages/Compare.jsx"));
const Dashboard = lazy(() => import("./pages/Dashboard.jsx"));
const DataStatus = lazy(() => import("./pages/DataStatus.jsx"));
const MyAccount = lazy(() => import("./pages/MyAccount.jsx"));
const Options = lazy(() => import("./pages/Options.jsx"));
const Reports = lazy(() => import("./pages/Reports.jsx"));
const Strategy = lazy(() => import("./pages/Strategy.jsx"));

function App() {
  const { user, admin, loading, error, retry } = useSession(), here = useLocation();
  if (loading) return null;
  if (error) return <main className="p-8"><p className="mb-4">The website can't reach its server right now.</p><Button onClick={retry}>Try again</Button></main>;
  if (!user) {
    return (
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/about" element={<Home />} />
        <Route path="/login" element={<Login />} />
        <Route path="*" element={<Navigate to="/login" replace state={{ from: here.pathname }} />} />
      </Routes>
    );
  }
  return (
    <Routes>
      <Route path="/about" element={<Home />} />
      <Route path="/login" element={<Navigate to={here.state?.from ?? "/"} replace />} />
      <Route path="*" element={
        <Shell>
          <Suspense fallback={<Waiting />}>
            <Routes>
              <Route path="/" element={<Dashboard />} />
              <Route path="/strategy/:name" element={<Strategy />} />
              <Route path="/compare" element={<Compare />} />
              <Route path="/results" element={<Compare />} />
              <Route path="/options" element={<Options />} />
              <Route path="/reports" element={<Reports />} />
              <Route path="/account" element={<MyAccount />} />
              {admin && <Route path="/data" element={<DataStatus />} />}
              {admin && <Route path="/accounts" element={<Accounts />} />}
              <Route path="*" element={<p>There is no page at this address, or it is for admins only.</p>} />
            </Routes>
          </Suspense>
        </Shell>
      } />
    </Routes>
  );
}

createRoot(document.getElementById("root")).render(<StrictMode><BrowserRouter><SessionProvider><App /></SessionProvider></BrowserRouter></StrictMode>);
