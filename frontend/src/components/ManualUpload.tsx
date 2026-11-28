import { Alert, Button, Card, Checkbox, Chip, Description, Label, TextArea, TextField } from "@heroui/react";
import { ArrowLeft, CloudUpload } from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useT } from "../lib/i18n";
import type { AdLinks, Source } from "../lib/types";
import { useApp } from "./AppContext";

const SITES: { id: Source; label: string }[] = [
  { id: "xe", label: "xe.gr" },
  { id: "spitogatos", label: "spitogatos.gr" },
];

interface Props {
  text: string;
  onTextChange: (text: string) => void;
  onStart: (text: string, testRun: boolean) => Promise<void>;
  onBack: () => void;
  busy: boolean;
}

/** Paste links to xe.gr / spitogatos.gr ads; they are read and added to the CRM straight away. */
export function ManualUpload({ text, onTextChange, onStart, onBack, busy }: Props) {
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
    <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35 }}>
      <Card className="mx-auto w-full max-w-3xl">
        <Card.Header>
          <Card.Title>{t("Manual upload")}</Card.Title>
          <Card.Description>
            {t("Paste links to xe.gr or spitogatos.gr ads. Each ad is read and added to your CRM straight away, without a review step. A property the CRM already has is updated instead of added twice.")}
          </Card.Description>
        </Card.Header>
        <Card.Content className="flex flex-col gap-4">
          <TextField value={text} onChange={onTextChange} fullWidth autoFocus>
            <Label>{t("Ad links")}</Label>
            <TextArea
              rows={8}
              className="font-mono text-sm"
              placeholder={"https://www.xe.gr/property/d/…\nhttps://www.spitogatos.gr/aggelia/…"}
            />
            <Description>
              {t("One link per line. Every ad is added, even one that was added before. An owner who is already a contact (same phone) is linked, never changed.")}
            </Description>
          </TextField>

          {links.length > 0 ? (
            <div className="flex flex-wrap items-center gap-2">
              {SITES.map((site) => {
                const n = links.filter((l) => l.source === site.id).length;
                return n ? (
                  <Chip key={site.id} size="sm" color="accent" variant="soft">
                    {site.label}: {n}
                  </Chip>
                ) : null;
              })}
            </div>
          ) : null}

          {rejected.length > 0 ? (
            <Alert status="warning">
              <Alert.Indicator />
              <Alert.Content>
                <Alert.Title>
                  {tn(rejected.length, "{n} link is not an xe.gr or spitogatos.gr ad", "{n} links are not xe.gr or spitogatos.gr ads")}
                </Alert.Title>
                <Alert.Description>
                  {t("Skipped when uploading:")}
                  <ul className="mt-1 flex flex-col gap-0.5">
                    {rejected.map((link) => (
                      <li key={link} className="font-mono text-xs break-all">
                        {link}
                      </li>
                    ))}
                  </ul>
                </Alert.Description>
              </Alert.Content>
            </Alert>
          ) : null}

          {settings?.dry_run ? (
            <Alert status="warning">
              <Alert.Indicator />
              <Alert.Content>
                <Alert.Title>{t("Dry run is on")}</Alert.Title>
                <Alert.Description>{t("Nothing will be sent to the CRM. Turn it off in Settings.")}</Alert.Description>
              </Alert.Content>
            </Alert>
          ) : null}

          {devMode ? (
            <Checkbox isSelected={testRun} onChange={setTestRun}>
              <Checkbox.Content>
                <Checkbox.Control>
                  <Checkbox.Indicator />
                </Checkbox.Control>
                {t("Mark as a test run (adds “[ΔΟΚΙΜΗ]” to the internal note)")}
              </Checkbox.Content>
            </Checkbox>
          ) : null}
        </Card.Content>
        <Card.Footer className="flex flex-col-reverse items-stretch gap-2 sm:flex-row sm:items-center sm:justify-between">
          <Button variant="ghost" onPress={onBack} isDisabled={busy}>
            <ArrowLeft className="size-4" />
            {t("Back")}
          </Button>
          <Button size="lg" isDisabled={!canStart} isPending={busy} onPress={() => onStart(text, testRun)}>
            <CloudUpload className="size-5" />
            {links.length ? t("Add {n} to CRM", { n: links.length }) : t("Add to CRM")}
          </Button>
        </Card.Footer>
      </Card>
    </motion.div>
  );
}
