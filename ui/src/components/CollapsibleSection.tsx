import { useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";

function readOpen(key: string, fallback: boolean): boolean {
  try {
    const stored = window.localStorage.getItem(key);
    return stored === null ? fallback : stored === "1";
  } catch {
    return fallback;
  }
}

function writeOpen(key: string, open: boolean): void {
  try {
    window.localStorage.setItem(key, open ? "1" : "0");
  } catch {
    // The section just starts closed again next time.
  }
}

/**
 * A page section the user opens on demand: a one-line header (title and
 * what is inside), its content mounted only while open. The choice is
 * remembered per section in this browser.
 */
export default function CollapsibleSection({
  id,
  title,
  desc,
  defaultOpen = false,
  children,
}: {
  id: string;
  title: string;
  desc: string;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const key = `swatplus_studio_v1.section.${id}.open`;
  const [open, setOpen] = useState(() => readOpen(key, defaultOpen));
  const toggle = () => {
    writeOpen(key, !open);
    setOpen(!open);
  };
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <section className="space-y-4">
      <button
        type="button"
        onClick={toggle}
        aria-expanded={open}
        className={cn(
          "flex w-full items-center gap-3 rounded-xl border bg-card px-4 py-3 text-left",
          "transition-colors hover:bg-muted/60",
          open && "border-transparent bg-transparent px-1 hover:bg-transparent"
        )}
      >
        <Chevron className="h-4 w-4 shrink-0 text-muted-foreground" />
        <span className="text-[14px] font-semibold">{title}</span>
        <span className="truncate text-[12px] text-muted-foreground">{desc}</span>
        <span className="ml-auto shrink-0 text-[11.5px] text-muted-foreground">
          {open ? "Hide" : "Show"}
        </span>
      </button>
      {open ? children : null}
    </section>
  );
}
