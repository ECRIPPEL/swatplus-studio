import { useEffect, useState } from "react";

// "…" that fills in one dot at a time and empties again, after the text of a
// progress box ("Plating the project outputs..."). The width stays fixed so
// the text does not move; with reduced motion asked for, the three dots stay.
export default function LoadingDots() {
  const [dots, setDots] = useState(0);
  useEffect(() => {
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      setDots(3);
      return;
    }
    const timer = window.setInterval(() => setDots((n) => (n + 1) % 4), 400);
    return () => window.clearInterval(timer);
  }, []);
  return (
    <span aria-hidden className="inline-block w-[1.1em] text-left">
      {".".repeat(dots)}
    </span>
  );
}
