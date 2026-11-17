import { useEffect, useState } from "react";
import { cn } from "@/lib/utils";

// A number box that can be cleared and typed into. It keeps the text as it is
// typed ("", "-", "0," on the way to a number) and passes on every value that
// reads as a number, with a comma or a point as the decimal mark; leaving the
// box without a number puts the last value back.

function parse(text: string, integer: boolean): number | null {
  const t = text.trim().replace(",", ".");
  if (t === "" || t === "-" || t === "." || t === "-.") return null;
  const n = Number(t);
  if (!Number.isFinite(n)) return null;
  return integer && !Number.isInteger(n) ? null : n;
}

const show = (value: number) => (Number.isFinite(value) ? String(value) : "");

export default function NumberField({
  value,
  onChange,
  label,
  title,
  invalid = false,
  disabled = false,
  integer = false,
  className,
}: {
  value: number;
  onChange: (value: number) => void;
  label: string;
  title?: string;
  invalid?: boolean;
  disabled?: boolean;
  integer?: boolean;
  className?: string;
}) {
  const [text, setText] = useState(() => show(value));
  const [editing, setEditing] = useState(false);
  useEffect(() => {
    if (!editing) setText(show(value));
  }, [value, editing]);
  return (
    <input
      type="text"
      inputMode={integer ? "numeric" : "decimal"}
      value={text}
      disabled={disabled}
      aria-label={label}
      title={title}
      onFocus={() => setEditing(true)}
      onBlur={() => {
        setEditing(false);
        setText(show(value));
      }}
      onChange={(e) => {
        setText(e.target.value);
        const n = parse(e.target.value, integer);
        if (n !== null) onChange(n);
      }}
      className={cn(
        "h-7 rounded-md border bg-background px-2 font-mono text-[12px] tabular-nums outline-none focus:ring-1 focus:ring-primary disabled:cursor-default disabled:border-transparent disabled:bg-transparent",
        invalid ? "border-red-500" : "border-input",
        className
      )}
    />
  );
}
