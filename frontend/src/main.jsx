import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./index.css";
import "./hooks/useTheme";   // applies the saved theme before first paint (incl. login)

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
