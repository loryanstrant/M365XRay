import { useId, useRef, useState, type ReactNode } from "react";

/** Bubble width in pixels (Tailwind w-72). */
const BUBBLE = 288;

/**
 * A small "i" beside a heading that explains what a box or chart shows.
 *
 * Opens on hover, on keyboard focus and on tap (touch has no hover), and the
 * text is tied to the button with aria-describedby so a screen reader reads it
 * with the button. Escape closes it.
 *
 * The bubble is display:none while closed. A merely invisible bubble still
 * takes up layout space, and one near the right edge widened the page enough
 * to give it a horizontal scroll bar. When it opens it lines up with whichever
 * side of the button keeps it on screen.
 */
export default function InfoTip({
  children,
  label = "What this shows",
}: {
  children: ReactNode;
  label?: string;
}) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [alignRight, setAlignRight] = useState(false);

  const show = () => {
    const rect = button.current?.getBoundingClientRect();
    if (rect) setAlignRight(rect.left + BUBBLE > window.innerWidth - 16);
    setOpen(true);
  };

  return (
    <span className="relative inline-flex align-middle" onMouseEnter={show} onMouseLeave={() => setOpen(false)}>
      <button
        ref={button}
        type="button"
        aria-label={label}
        aria-describedby={id}
        aria-expanded={open}
        onClick={() => (open ? setOpen(false) : show())}
        onFocus={show}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => {
          if (e.key === "Escape") setOpen(false);
        }}
        className="ml-1.5 inline-flex h-4 w-4 items-center justify-center rounded-full border border-slate-300 text-[10px] font-semibold leading-none text-slate-400 hover:border-brand-500 hover:text-brand-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500 dark:border-slate-600 dark:text-slate-500 dark:hover:text-brand-400"
      >
        i
      </button>
      <span
        id={id}
        role="tooltip"
        className={`pointer-events-none absolute top-6 z-30 w-72 rounded-lg border border-slate-200 bg-white p-3 text-left text-xs font-normal normal-case leading-relaxed tracking-normal text-slate-600 shadow-lg dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 ${
          alignRight ? "right-0" : "left-0"
        } ${open ? "block" : "hidden"}`}
      >
        {children}
      </span>
    </span>
  );
}
