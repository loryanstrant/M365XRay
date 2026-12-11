import type { ReactNode } from "react";
import { Link } from "react-router-dom";

// A small, safe renderer for Ask answers: paragraphs, headings (shown bold),
// bullet and numbered lists, bold, inline code, code blocks and links. Output
// is React elements only, never HTML, so model text can't inject markup. Links
// starting with "/" become in-app links; http(s) links open in a new tab; any
// other target is shown as plain text.

const LINK_CLASS = "text-brand-700 hover:underline dark:text-brand-400";
const INLINE = /\[([^\]]+)\]\(([^)\s]+)\)|\*\*([^*]+)\*\*|`([^`]+)`/g;

function inline(text: string, keyBase: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let n = 0;
  for (const m of text.matchAll(INLINE)) {
    const at = m.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    const key = `${keyBase}-${n++}`;
    if (m[1] !== undefined) {
      const href = m[2];
      if (href.startsWith("/") && !href.startsWith("//")) {
        out.push(
          <Link key={key} to={href} className={LINK_CLASS}>
            {m[1]}
          </Link>,
        );
      } else if (/^https?:\/\//i.test(href)) {
        out.push(
          <a key={key} href={href} target="_blank" rel="noreferrer noopener" className={LINK_CLASS}>
            {m[1]}
          </a>,
        );
      } else {
        out.push(m[1]);
      }
    } else if (m[3] !== undefined) {
      out.push(<strong key={key}>{m[3]}</strong>);
    } else if (m[4] !== undefined) {
      out.push(
        <code key={key} className="rounded bg-slate-100 px-1 py-0.5 text-[0.85em] dark:bg-slate-700">
          {m[4]}
        </code>,
      );
    }
    last = at + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

type Block =
  | { kind: "p"; text: string }
  | { kind: "h"; text: string }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; items: string[] }
  | { kind: "code"; text: string };

function parse(src: string): Block[] {
  const blocks: Block[] = [];
  const lines = src.replace(/\r\n/g, "\n").split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
    } else if (line.trim().startsWith("```")) {
      const body: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith("```")) body.push(lines[i++]);
      i++;
      blocks.push({ kind: "code", text: body.join("\n") });
    } else if (/^#{1,6}\s+/.test(line)) {
      blocks.push({ kind: "h", text: line.replace(/^#{1,6}\s+/, "") });
      i++;
    } else if (/^\s*[-*]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*[-*]\s+/, ""));
      blocks.push({ kind: "ul", items });
    } else if (/^\s*\d+[.)]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*\d+[.)]\s+/, ""));
      blocks.push({ kind: "ol", items });
    } else {
      const para: string[] = [];
      while (
        i < lines.length &&
        lines[i].trim() &&
        !lines[i].trim().startsWith("```") &&
        !/^#{1,6}\s+/.test(lines[i]) &&
        !/^\s*([-*]|\d+[.)])\s+/.test(lines[i])
      ) {
        para.push(lines[i++]);
      }
      blocks.push({ kind: "p", text: para.join("\n") });
    }
  }
  return blocks;
}

export default function AskMarkdown({ text }: { text: string }) {
  return (
    <div className="space-y-2 break-words text-sm leading-relaxed">
      {parse(text).map((b, i) => {
        const k = `b${i}`;
        if (b.kind === "h") return <p key={k} className="font-semibold">{inline(b.text, k)}</p>;
        if (b.kind === "code")
          return (
            <pre key={k} className="overflow-x-auto rounded-lg bg-slate-100 p-3 text-xs dark:bg-slate-900">
              {b.text}
            </pre>
          );
        if (b.kind === "ul" || b.kind === "ol") {
          const Tag = b.kind;
          return (
            <Tag key={k} className={`space-y-1 pl-5 ${b.kind === "ul" ? "list-disc" : "list-decimal"}`}>
              {b.items.map((it, j) => (
                <li key={j}>{inline(it, `${k}-${j}`)}</li>
              ))}
            </Tag>
          );
        }
        return (
          <p key={k} className="whitespace-pre-line">
            {inline(b.text, k)}
          </p>
        );
      })}
    </div>
  );
}
