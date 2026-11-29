import { ProgressBar, Spinner } from "krts.ui";
import { CircleAlert, CircleCheck, CircleDashed, CircleX } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { elapsed } from "../lib/format";
import { useT } from "../lib/i18n";
import type { Step } from "../lib/types";
import { useApp } from "./AppContext";

const EASE_OUT = [0.23, 1, 0.32, 1] as const;

function StepIcon({ status }: { status: Step["status"] }) {
  return (
    <div className="flex size-6 shrink-0 items-center justify-center">
      <AnimatePresence mode="wait" initial={false}>
        <motion.span
          key={status}
          initial={{ opacity: 0, transform: "scale(0.7)", filter: "blur(2px)" }}
          animate={{ opacity: 1, transform: "scale(1)", filter: "blur(0px)" }}
          exit={{ opacity: 0, transform: "scale(0.85)", filter: "blur(2px)", transition: { duration: 0.1 } }}
          transition={{ duration: 0.2, ease: EASE_OUT }}
          className="flex"
        >
          {status === "running" ? (
            <Spinner size={16} className="text-fg" />
          ) : status === "done" ? (
            <CircleCheck className="size-5 text-success" />
          ) : status === "error" ? (
            <CircleX className="size-5 text-danger" />
          ) : status === "warning" ? (
            <CircleAlert className="size-5 text-warning" />
          ) : (
            <CircleDashed className="size-5 text-fg-subtle" />
          )}
        </motion.span>
      </AnimatePresence>
    </div>
  );
}

export function StepList({ steps }: { steps: Step[] }) {
  const { devMode } = useApp();
  const { tx } = useT();
  return (
    <ol className="flex flex-col">
      {steps.map((step) => (
        <li
          key={step.id}
          className={`flex gap-3 rounded-[10px] px-2 py-2 transition-opacity duration-200 ease-out ${
            step.status === "pending" ? "opacity-50" : ""
          } ${step.status === "running" ? "bg-surface/70" : ""}`}
        >
          <StepIcon status={step.status} />
          <div className="flex min-w-0 flex-1 flex-col gap-1">
            <div className="flex items-baseline justify-between gap-3">
              <span className={`text-[15px] ${step.status === "running" ? "font-medium" : ""}`}>{tx(step.label)}</span>
              {devMode && step.started_at ? (
                <span className="shrink-0 font-mono text-xs text-fg-subtle tabular-nums">{elapsed(step.started_at, step.finished_at)}</span>
              ) : null}
            </div>
            <AnimatePresence mode="wait" initial={false}>
              {tx(step.message) ? (
                <motion.span
                  key={tx(step.message)}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: 0.15 }}
                  className={`truncate text-[13px] ${step.status === "error" ? "text-danger" : "text-fg-muted"}`}
                >
                  {tx(step.message)}
                </motion.span>
              ) : null}
            </AnimatePresence>
            {step.status === "running" && step.total ? (
              <ProgressBar aria-label={tx(step.label)} value={step.current || 0} maxValue={step.total} className="mt-0.5 max-w-sm" />
            ) : null}
          </div>
        </li>
      ))}
    </ol>
  );
}
