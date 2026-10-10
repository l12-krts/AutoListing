import { ProgressBar, Spinner } from "@heroui/react";
import { CircleAlert, CircleCheck, CircleDashed, CircleX } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { elapsed } from "../lib/format";
import { useT } from "../lib/i18n";
import type { Step } from "../lib/types";
import { useApp } from "./AppContext";

function StepIcon({ status }: { status: Step["status"] }) {
  return (
    <div className="flex size-7 shrink-0 items-center justify-center">
      <AnimatePresence mode="wait" initial={false}>
        <motion.span
          key={status}
          initial={{ scale: 0.4, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          exit={{ scale: 0.4, opacity: 0 }}
          transition={{ type: "spring", stiffness: 420, damping: 24 }}
          className="flex"
        >
          {status === "running" ? (
            <Spinner size="sm" />
          ) : status === "done" ? (
            <CircleCheck className="size-6 text-success" />
          ) : status === "error" ? (
            <CircleX className="size-6 text-danger" />
          ) : status === "warning" ? (
            <CircleAlert className="size-6 text-warning" />
          ) : (
            <CircleDashed className="size-6 text-muted" />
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
    <ol className="flex flex-col gap-1">
      {steps.map((step, i) => (
        <motion.li
          key={step.id}
          layout
          initial={{ opacity: 0, x: -12 }}
          animate={{ opacity: step.status === "pending" ? 0.55 : 1, x: 0 }}
          transition={{ delay: i * 0.04 }}
          className="flex gap-3 rounded-xl px-2 py-2"
        >
          <StepIcon status={step.status} />
          <div className="flex min-w-0 flex-1 flex-col gap-1">
            <div className="flex items-baseline justify-between gap-3">
              <span className={step.status === "running" ? "font-medium" : ""}>{tx(step.label)}</span>
              {devMode && step.started_at ? (
                <span className="shrink-0 font-mono text-xs text-muted">{elapsed(step.started_at, step.finished_at)}</span>
              ) : null}
            </div>
            <AnimatePresence mode="wait" initial={false}>
              {tx(step.message) ? (
                <motion.span
                  key={tx(step.message)}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -4 }}
                  transition={{ duration: 0.18 }}
                  className={`truncate text-sm ${step.status === "error" ? "text-danger" : "text-muted"}`}
                >
                  {tx(step.message)}
                </motion.span>
              ) : null}
            </AnimatePresence>
            {step.status === "running" && step.total ? (
              <ProgressBar
                aria-label={tx(step.label)}
                size="sm"
                value={step.current || 0}
                maxValue={step.total}
                className="max-w-md"
              >
                <ProgressBar.Track>
                  <ProgressBar.Fill />
                </ProgressBar.Track>
              </ProgressBar>
            ) : null}
          </div>
        </motion.li>
      ))}
    </ol>
  );
}
