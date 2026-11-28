import { Badge, Button, Checkbox } from "krts.ui";
import { CloudUpload } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useT } from "../lib/i18n";
import type { AdLinks, Source } from "../lib/types";
import { useApp } from "./AppContext";
import { Callout, Panel, TextAreaInput } from "./ui";

const SITES: { id: Source; label: string }[] = [
  { id: "xe", label: "xe.gr" },
  { id: "spitogatos", label: "spitogatos.gr" },
];

interface Props {
  text: string;
  onTextChange: (text: string) => void;
  onStart: (text: string, testRun: boolean) => Promise<void>;
  busy: boolean;
}

/** Paste links to xe.gr / spitogatos.gr ads; they are read and added to the CRM straight away. */
export function ManualUpload({ text, onTextChange, onStart, busy }: Props) {
  const { devMode, settings } = useApp();
  const { t, tn } = useT();
  const [parsed, setParsed] = useState<AdLinks | null>(null);
  const [testRun, setTestRun] = useState(false);

  // Which ads the text links to. The backend parses it, so this matches what will be uploaded.
  useEffect(() => {
    if (!text.trim()) {
      setParsed(null);
      return;
    }
    let stale = false;
    const timer = window.setTimeout(() => {
      api
        .adLinks(text)
        .then((res) => !stale && setParsed(res))
        .catch(() => !stale && setParsed(null));
    }, 200);
    return () => {
      stale = true;
      window.clearTimeout(timer);
    };
  }, [text]);

  const links = parsed?.links ?? [];
  const rejected = parsed?.rejected ?? [];
  // Without a preview (backend busy or unreachable) the upload itself still checks the links.
  const canStart = !busy && (parsed ? links.length > 0 : text.trim().length > 0);

  return (
    <Panel
      className="mx-auto w-full max-w-3xl"
      title={t("Add ads by link")}
      info={t("Paste links to xe.gr or spitogatos.gr ads. Each ad is read and added to your CRM straight away, without a review step. A property the CRM already has is updated instead of added twice.")}
      footer={
        <div className="flex flex-col-reverse items-stretch gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex min-h-6 flex-wrap items-center gap-1.5">
            {links.length === 0 ? <span className="text-sm text-fg-muted">{t("No links yet")}</span> : null}
            {SITES.map((site) => {
              const n = links.filter((l) => l.source === site.id).length;
              return n ? (
                <Badge key={site.id} className="tabular-nums">
                  {site.label} · {n}
                </Badge>
              ) : null;
            })}
          </div>
          <Button
            variant="primary"
            size="md"
            isDisabled={!canStart}
            isPending={busy}
            onPress={() => onStart(text, testRun)}
            startContent={<CloudUpload className="size-[18px]" />}
          >
            {links.length ? t("Add {n} to CRM", { n: links.length }) : t("Add to CRM")}
          </Button>
        </div>
      }
    >
      <TextAreaInput
        label={t("Ad links")}
        info={t("One link per line. Every ad is added, even one that was added before. An owner who is already a contact (same phone) is linked, never changed.")}
        value={text}
        onChange={onTextChange}
        autoFocus
        rows={9}
        inputClassName="font-mono text-[13px] leading-relaxed"
        placeholder={"https://www.xe.gr/property/d/…\nhttps://www.spitogatos.gr/aggelia/…"}
      />

      {rejected.length > 0 ? (
        <Callout
          tone="warning"
          title={tn(rejected.length, "{n} link is not an xe.gr or spitogatos.gr ad", "{n} links are not xe.gr or spitogatos.gr ads")}
        >
          {t("Skipped when uploading:")}
          <ul className="mt-1 flex flex-col gap-0.5">
            {rejected.map((link) => (
              <li key={link} className="font-mono text-xs break-all">
                {link}
              </li>
            ))}
          </ul>
        </Callout>
      ) : null}

      {settings?.dry_run ? (
        <Callout tone="warning" title={t("Dry run is on")}>
          {t("Nothing will be sent to the CRM. Turn it off in Settings.")}
        </Callout>
      ) : null}

      {devMode ? (
        <Checkbox className="text-sm" isSelected={testRun} onChange={setTestRun}>
          {t("Mark as a test run (adds “[ΔΟΚΙΜΗ]” to the internal note)")}
        </Checkbox>
      ) : null}
    </Panel>
  );
}
