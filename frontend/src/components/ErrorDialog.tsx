import { Button, Dialog, Disclosure, Modal } from "krts.ui";
import { Check, Copy, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { copyText } from "../lib/format";
import { useT } from "../lib/i18n";
import type { AppErrorInfo } from "../lib/types";
import { useApp } from "./AppContext";

export function ErrorDialog() {
  const { error, clearError, devMode, meta } = useApp();
  const { t, tx } = useT();
  const [copied, setCopied] = useState(false);
  // Keep the text while the dialog animates out.
  const [shown, setShown] = useState<AppErrorInfo | null>(error);
  useEffect(() => {
    if (error) setShown(error);
  }, [error]);

  const copy = async () => {
    if (!shown) return;
    const report = {
      app: "AutoListing",
      version: meta?.version,
      ...shown,
      time: shown.time || new Date().toISOString(),
      userAgent: navigator.userAgent,
    };
    await copyText(JSON.stringify(report, null, 2));
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  return (
    <Modal isOpen={!!error} onOpenChange={(open) => !open && clearError()} size="md">
      <Dialog
        role="alertdialog"
        title={
          <span className="flex items-center gap-2">
            <span className="grid size-7 shrink-0 place-items-center rounded-full bg-danger-soft text-danger">
              <TriangleAlert className="size-4" />
            </span>
            {tx(shown?.title) || t("Something went wrong")}
          </span>
        }
        footer={(close) => (
          <>
            <Button
              size="sm"
              variant="secondary"
              onPress={copy}
              startContent={copied ? <Check className="size-4" /> : <Copy className="size-4" />}
            >
              {copied ? t("Copied") : t("Copy error")}
            </Button>
            <Button size="sm" variant="primary" onPress={close} autoFocus>
              {t("OK")}
            </Button>
          </>
        )}
      >
        <div className="flex flex-col gap-2">
          <p className="text-[15px] leading-relaxed">{tx(shown?.message)}</p>
          {tx(shown?.hint) ? <p className="text-sm text-fg-muted">{tx(shown?.hint)}</p> : null}
          {shown?.details ? (
            <Disclosure title={<span className="text-sm">{t("Technical details")}</span>} defaultExpanded={devMode}>
              <pre className="max-h-64 overflow-auto rounded-[10px] bg-surface p-3 font-mono text-xs break-all whitespace-pre-wrap text-fg">
                {shown.code}
                {"\n"}
                {shown.details}
              </pre>
            </Disclosure>
          ) : null}
        </div>
      </Dialog>
    </Modal>
  );
}
