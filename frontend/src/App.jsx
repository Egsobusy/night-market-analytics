import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { useState, useCallback } from "react";
import { AuthProvider, useAuth } from "./context/AuthContext";
import Sidebar           from "./components/Sidebar";
import LoginPage         from "./pages/LoginPage";
import LiveDashboard     from "./pages/LiveDashboard";
import BIDashboard       from "./pages/BIDashboard";
import SafetyDashboard   from "./pages/SafetyDashboard";
import CamerasPage       from "./pages/CamerasPage";
import AnalyticsDashboard from "./pages/AnalyticsDashboard";
import ComparisonPage    from "./pages/ComparisonPage";
import ForecastPage      from "./pages/ForecastPage";
import DemographicsPage  from "./pages/DemographicsPage";
import LineEditorPage    from "./pages/LineEditorPage";
import DataPage          from "./pages/DataPage";
import CapturesPage      from "./pages/CapturesPage";
import SettingsPage      from "./pages/SettingsPage";
import WeatherPage       from "./pages/WeatherPage";
import ReportsPage       from "./pages/ReportsPage";
import useWebSocket from "./hooks/useWebSocket";

function AppShell() {
  const { session } = useAuth();
  const [lastMsg, setLastMsg] = useState(null);

  const handleMessage = useCallback((msg) => {
    setLastMsg(msg);
  }, []);

  const wsStatus = useWebSocket(handleMessage);

  if (!session) return <LoginPage />;

  return (
    <div style={{ display: "flex", height: "100vh", overflow: "hidden" }}>
      <Sidebar wsStatus={wsStatus} />
      <main style={{ flex: 1, overflow: "auto", height: "100vh" }}>
        <Routes>
          <Route path="/"          element={<LiveDashboard   wsMsg={lastMsg} />} />
          <Route path="/bi"        element={<BIDashboard />} />
          <Route path="/analytics" element={<AnalyticsDashboard />} />
          <Route path="/compare"   element={<ComparisonPage />} />
          <Route path="/forecast"  element={<ForecastPage />} />
          <Route path="/demographics" element={<DemographicsPage />} />
          <Route path="/safety"    element={<SafetyDashboard wsMsg={lastMsg} />} />
          <Route path="/captures"  element={<CapturesPage wsMsg={lastMsg} />} />
          <Route path="/cameras"   element={<CamerasPage />} />
          <Route path="/lines"     element={<LineEditorPage />} />
          <Route path="/data"      element={<DataPage />} />
          <Route path="/settings"  element={<SettingsPage />} />
          <Route path="/weather"   element={<WeatherPage />} />
          <Route path="/reports"   element={<ReportsPage />} />
          <Route path="*"          element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AppShell />
      </AuthProvider>
    </BrowserRouter>
  );
}
