import { BrowserRouter, Routes, Route } from "react-router-dom";
import { useState, useCallback } from "react";
import Navbar from "./components/Navbar";
import LiveDashboard  from "./pages/LiveDashboard";
import BIDashboard    from "./pages/BIDashboard";
import SafetyDashboard from "./pages/SafetyDashboard";
import useWebSocket from "./hooks/useWebSocket";

export default function App() {
  const [lastMsg, setLastMsg] = useState(null);

  const handleMessage = useCallback((msg) => {
    setLastMsg(msg);
  }, []);

  const wsStatus = useWebSocket(handleMessage);

  return (
    <BrowserRouter>
      <Navbar wsStatus={wsStatus} />
      <Routes>
        <Route path="/"       element={<LiveDashboard   wsMsg={lastMsg} />} />
        <Route path="/bi"     element={<BIDashboard />} />
        <Route path="/safety" element={<SafetyDashboard wsMsg={lastMsg} />} />
      </Routes>
    </BrowserRouter>
  );
}
