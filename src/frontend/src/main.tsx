import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles/globals.css";
import { CleanSlateApp } from "./next_workbench/CleanSlateApp";

const rootEl = document.getElementById("root");
if (rootEl) {
  createRoot(rootEl).render(
    <StrictMode>
      <CleanSlateApp />
    </StrictMode>,
  );
}
