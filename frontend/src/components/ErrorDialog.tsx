import { Button, Disclosure, Modal } from "@heroui/react";
import { Check, Copy, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { copyText } from "../lib/format";
import { useT } from "../lib/i18n";
import { useApp } from "./AppContext";

export function ErrorDialog() {
  const { error, clearError, devMode, meta } = useApp();
  const { t, tx } = useT();
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    if (!error) return;
    const report = {
      app: "AutoListing",
      version: meta?.version,
      ...error,
      time: error.time || new Date().toISOString(),
      userAgent: navigator.userAgent,
    };
    await copyText(JSON.stringify(report, null, 2));
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  return (
    <Modal.Backdrop isOpen={!!error} onOpenChange={(open) => !open && clearError()}>
      <Modal.Container size="md">
        <Modal.Dialog>
          <Modal.CloseTrigger />
          <Modal.Header>
            <Modal.Icon className="bg-danger-soft text-danger">
              <TriangleAlert className="size-5" />
            </Modal.Icon>
            <Modal.Heading>{tx(error?.title) || t("Something went wrong")}</Modal.Heading>
          </Modal.Header>
          <Modal.Body>
            <div className="flex flex-col gap-3">
              <p>{tx(error?.message)}</p>
              {tx(error?.hint) ? <p className="text-sm text-muted">{tx(error?.hint)}</p> : null}
              {error?.details ? (
                <Disclosure defaultExpanded={devMode}>
                  <Disclosure.Heading>
                    <Button slot="trigger" variant="ghost" size="sm">
                      {t("Technical details")}
                      <Disclosure.Indicator />
                    </Button>
                  </Disclosure.Heading>
                  <Disclosure.Content>
                    <Disclosure.Body>
                      <pre className="max-h-64 overflow-auto rounded-lg bg-default p-3 text-xs whitespace-pre-wrap break-all">
                        {error.code}
                        {"\n"}
                        {error.details}
                      </pre>
                    </Disclosure.Body>
                  </Disclosure.Content>
                </Disclosure>
              ) : null}
            </div>
          </Modal.Body>
          <Modal.Footer>
            <Button variant="secondary" onPress={copy}>
              {copied ? <Check className="size-4" /> : <Copy className="size-4" />}
              {copied ? t("Copied") : t("Copy error")}
            </Button>
            <Button slot="close">{t("OK")}</Button>
          </Modal.Footer>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
