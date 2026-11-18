import { useEffect, useState } from "react";
import { ExternalLink, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { getAbout, type AboutInfo } from "@/lib/resources";

const HMSCAL_DOI = "https://doi.org/10.5281/zenodo.19793606";
const IO_DOCS = "https://swatplus.gitbook.io/io-docs";

/** The app's logo mark, shared by the sidebar and this window. */
export function LogoMark({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <div
      className={`relative grid grid-cols-2 gap-[2px] rounded-[8px] bg-foreground p-[5px] ${className}`}
    >
      <span className="rounded-[1.5px] bg-background" />
      <span className="rounded-[1.5px] bg-background/55" />
      <span className="rounded-[1.5px] bg-background/55" />
      <span className="rounded-[1.5px] bg-background" />
    </div>
  );
}

/** "0.3.0a0" as "v0.3.0 alpha"; other versions as they are. */
export function versionLabel(version: string | null | undefined): string {
  if (!version) return "development build";
  const pre = /^(\d+\.\d+\.\d+)(a|b|rc)(\d+)$/.exec(version);
  if (!pre) return `v${version}`;
  const stage = { a: "alpha", b: "beta", rc: "release candidate" }[pre[2] as "a" | "b" | "rc"];
  return `v${pre[1]} ${stage}${pre[3] === "0" ? "" : ` ${pre[3]}`}`;
}

function ExternalRow({ label, href, text }: { label: string; href: string; text?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-1.5">
      <span className="shrink-0 text-[12px] text-muted-foreground">{label}</span>
      <a
        href={href}
        target="_blank"
        rel="noreferrer"
        className="inline-flex min-w-0 items-center gap-1 text-[12.5px] font-medium text-primary underline-offset-2 hover:underline"
      >
        <span className="truncate">{text ?? href.replace(/^https:\/\//, "")}</span>
        <ExternalLink className="h-3 w-3 shrink-0" />
      </a>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-1.5">
      <span className="shrink-0 text-[12px] text-muted-foreground">{label}</span>
      <span className="truncate text-[12.5px]">{value}</span>
    </div>
  );
}

export default function AboutDialog({ onClose }: { onClose: () => void }) {
  const [info, setInfo] = useState<AboutInfo | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getAbout().then(
      (about) => {
        if (!cancelled) setInfo(about);
      },
      () => {
        if (!cancelled) setFailed(true);
      }
    );
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      cancelled = true;
      window.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-background/70 backdrop-blur-sm"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="about-title"
        className="w-[480px] max-w-[calc(100vw-32px)] rounded-xl border border-border/70 bg-card p-6 shadow-card"
      >
        <div className="flex items-start gap-3">
          <LogoMark className="h-10 w-10" />
          <div className="min-w-0 flex-1">
            <div id="about-title" className="text-[17px] font-semibold tracking-tight">
              SWAT+ai
            </div>
            <div className="font-mono text-[11px] text-muted-foreground">
              {info ? versionLabel(info.version) : failed ? "version unknown" : "…"}
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded-md p-1 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <p className="mt-4 text-[13px] leading-relaxed">
          {info?.description ??
            "Calibration and analysis of SWAT+ models: setup check, sensitivity analysis, calibration and evaluation."}
        </p>
        <p className="mt-2 text-[12.5px] leading-relaxed text-muted-foreground">
          It checks a project&apos;s input files, runs SWAT+, follows a calibration and compares
          the outputs with observed data. Everything runs on this computer; only a question to
          the AI assistant, when you ask one, leaves it.
        </p>
        {info ? (
          <p className="mt-2 text-[12.5px] text-muted-foreground">{info.status}</p>
        ) : null}

        <div className="mt-4 divide-y divide-border/60 border-y border-border/60">
          <Row label="Author" value={info?.author ?? "Elzon Rippel"} />
          <Row label="Licence" value={`${info?.license ?? "MIT"} (open source)`} />
          <ExternalRow
            label="Source code"
            href={info?.repository ?? "https://github.com/ECRIPPEL/swatplus-ai"}
          />
          <ExternalRow
            label="Report a problem"
            href={info?.issues ?? "https://github.com/ECRIPPEL/swatplus-ai/issues"}
            text="GitHub issues"
          />
          <ExternalRow
            label="Calibration method"
            href={HMSCAL_DOI}
            text="HMSCal (doi:10.5281/zenodo.19793606)"
          />
          <ExternalRow label="SWAT+ file reference" href={IO_DOCS} text="SWAT+ I/O documentation" />
          {info ? <Row label="Runs on" value={`Python ${info.python} · ${info.platform}`} /> : null}
        </div>

        <div className="mt-5 flex justify-end">
          <Button size="sm" variant="outline" onClick={onClose}>
            Close
          </Button>
        </div>
      </div>
    </div>
  );
}
