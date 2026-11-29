import { MotionConfig } from "motion/react";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { AppProvider } from "./components/AppContext";
import { LangProvider } from "./lib/i18n";
import "./index.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <LangProvider>
      <AppProvider>
        {/* Reduced motion: motion drops movement and keeps fades (CSS transitions use motion-reduce:). */}
        <MotionConfig reducedMotion="user">
          <App />
        </MotionConfig>
      </AppProvider>
    </LangProvider>
  </StrictMode>,
);
