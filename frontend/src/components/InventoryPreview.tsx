import { useLayoutEffect, useRef, type ReactNode, type RefObject } from "react";
import { Link } from "react-router-dom";

interface PreviewProps {
  id: string;
  title: string;
  selection: string;
  returnFocus: RefObject<HTMLElement>;
  onClose: () => void;
  footer?: ReactNode;
  children: ReactNode;
}

type PreviewLink = { detailPath: string; detailLabel: string } | { detailPath?: never; detailLabel?: never };

/** Non-modal: the adjacent results stay interactive. On narrow screens the preview precedes them. */
export function PreviewLayout({ preview, children }: { preview: ReactNode; children: ReactNode }) {
  return (
    <div className={`grid min-w-0 grid-cols-1 items-start gap-5 ${preview ? "xl:grid-cols-[minmax(0,1fr)_36%]" : ""}`}>
      <div className="min-w-0">{children}</div>
      {preview}
    </div>
  );
}

export default function InventoryPreview({
  id, title, selection, returnFocus, onClose, detailPath, detailLabel, footer, children,
}: PreviewProps & PreviewLink) {
  const panel = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  useLayoutEffect(() => {
    const element = panel.current;
    if (!element) return;
    element.scrollTop = 0;
    heading.current?.focus({ preventScroll: true });
    // Wait for the table to reflow before scrolling; otherwise the browser can
    // anchor to the selected row and push the new mobile panel out of view.
    const frame = requestAnimationFrame(() => {
      const sticky = getComputedStyle(element).position === "sticky";
      if (sticky) returnFocus.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
      const main = element.closest("main");
      if (main && (!sticky || element.getBoundingClientRect().top > window.innerHeight / 3)) {
        main.scrollTop += element.getBoundingClientRect().top - main.getBoundingClientRect().top - 16;
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [selection, returnFocus]);

  function close() {
    const trigger = returnFocus.current;
    onClose();
    requestAnimationFrame(() => {
      trigger?.focus({ preventScroll: true });
      trigger?.scrollIntoView({ block: "nearest", inline: "nearest" });
    });
  }

  return (
    <aside
      ref={panel}
      id={id}
      aria-labelledby={`${id}-title`}
      onKeyDown={(event) => {
        if (event.key === "Escape" && !event.defaultPrevented) {
          event.preventDefault();
          close();
        }
      }}
      className="card order-first min-w-0 scroll-mt-4 text-sm [overflow-wrap:anywhere] xl:sticky xl:top-4 xl:order-last xl:max-h-[calc(100dvh-2rem)] xl:overflow-y-auto"
    >
      <header className="flex items-center justify-between gap-2 border-b border-slate-200 px-4 py-3 sm:px-6 dark:border-slate-700">
        <h2 ref={heading} id={`${id}-title`} tabIndex={-1} className="muted rounded font-semibold focus-visible:outline-offset-4">
          {title}<span className="sr-only">: {selection}</span>
        </h2>
        <button
          type="button"
          className="muted -mr-2 grid h-9 w-9 shrink-0 place-items-center rounded-lg hover:bg-slate-100 dark:hover:bg-slate-700"
          aria-label={`Close ${title.toLowerCase()}`}
          onClick={close}
        >
          <svg aria-hidden width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6">
            <path d="m4 4 12 12M16 4 4 16" />
          </svg>
        </button>
      </header>
      <div className="space-y-6 p-4 sm:p-6">
        {children}
        {(detailPath || footer) && (
          <div className="space-y-3 text-center">
            {detailPath && (
              <Link to={detailPath} className="btn-primary flex items-center justify-center gap-3 py-2.5">
                <span aria-hidden>→</span> {detailLabel}
              </Link>
            )}
            {footer}
          </div>
        )}
      </div>
    </aside>
  );
}
