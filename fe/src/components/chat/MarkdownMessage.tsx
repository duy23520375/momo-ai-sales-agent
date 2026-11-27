"use client";

import type { Components } from "react-markdown";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

const markdownComponents: Components = {
  p: ({ children }) => (
    <p className="mb-2.5 text-[14.5px] leading-[1.7] text-[var(--ink-dim)] last:mb-0">{children}</p>
  ),
  h1: ({ children }) => (
    <h1 className="mt-4 mb-2 text-base font-bold tracking-tight text-[var(--ink)] first:mt-0">
      {children}
    </h1>
  ),
  h2: ({ children }) => (
    <h2 className="mt-3.5 mb-1.5 text-[15px] font-semibold tracking-tight text-[var(--ink)] first:mt-0">
      {children}
    </h2>
  ),
  h3: ({ children }) => (
    <h3 className="mt-3 mb-1 text-sm font-semibold text-[var(--ink)] first:mt-0">{children}</h3>
  ),
  ul: ({ children }) => (
    <ul className="my-2 flex list-disc flex-col gap-1.5 pl-5 text-[14.5px] leading-[1.65] text-[var(--ink-dim)] marker:text-[var(--plum)]/80 last:mb-0">
      {children}
    </ul>
  ),
  ol: ({ children }) => (
    <ol className="my-2 flex list-decimal flex-col gap-1.5 pl-5 text-[14.5px] leading-[1.65] text-[var(--ink-dim)] marker:font-semibold marker:text-[var(--plum)] last:mb-0">
      {children}
    </ol>
  ),
  li: ({ children }) => <li className="pl-0.5 [&>p]:mb-1 [&>p:last-child]:mb-0">{children}</li>,
  strong: ({ children }) => <strong className="font-semibold text-[var(--ink)]">{children}</strong>,
  em: ({ children }) => <em className="text-[var(--ink-dim)] italic">{children}</em>,
  blockquote: ({ children }) => (
    <blockquote className="my-2.5 rounded-r-lg border-l-3 border-[var(--plum)]/60 bg-[var(--plum-soft)]/60 px-3.5 py-2 text-[14px] text-[var(--ink-dim)] [&>p]:mb-1 [&>p:last-child]:mb-0">
      {children}
    </blockquote>
  ),
  code: ({ children }) => (
    <code className="rounded-md border border-[var(--line-strong)] bg-[var(--surface-warm)] px-1.5 py-0.5 font-mono text-[12px] font-medium text-[var(--ink)] [pre_&]:border-0 [pre_&]:bg-transparent [pre_&]:p-0 [pre_&]:text-[#F9FAFB]">
      {children}
    </code>
  ),
  pre: ({ children }) => (
    <pre className="my-2.5 overflow-x-auto rounded-xl bg-[#0f0d18] p-3.5 font-mono text-[12.5px] leading-relaxed text-[#F9FAFB]">
      {children}
    </pre>
  ),
  table: ({ children }) => (
    <div className="my-3 overflow-x-auto rounded-xl border border-[var(--line-strong)] bg-[var(--surface)]">
      <table className="w-full border-collapse text-left text-[13px]">{children}</table>
    </div>
  ),
  thead: ({ children }) => <thead className="bg-[var(--surface-warm)] text-[var(--ink-dim)]">{children}</thead>,
  tr: ({ children }) => <tr className="border-b border-[var(--line-strong)] last:border-0">{children}</tr>,
  th: ({ children }) => (
    <th className="px-3 py-2 text-xs font-semibold whitespace-nowrap">{children}</th>
  ),
  td: ({ children }) => (
    <td className="px-3 py-2 align-top text-[var(--ink-dim)] tabular-nums">{children}</td>
  ),
  a: ({ href, children }) => {
    const cleanHref = href?.trim() ?? "";
    const isSafe =
      (cleanHref.startsWith("/") && !cleanHref.startsWith("//")) ||
      cleanHref.startsWith("#") ||
      /^https?:\/\//i.test(cleanHref) ||
      /^mailto:/i.test(cleanHref) ||
      /^tel:/i.test(cleanHref);
    if (!isSafe) {
      return <span className="font-medium text-[var(--ink)]">{children}</span>;
    }
    return (
      <a
        href={cleanHref}
        target="_blank"
        rel="noopener noreferrer"
        className="font-medium text-[var(--plum)] underline decoration-[var(--plum)]/40 underline-offset-2 transition-colors hover:decoration-[var(--plum)]"
      >
        {children}
      </a>
    );
  },
  hr: () => <hr className="my-3 border-[var(--line-strong)]" />,
};

interface MarkdownMessageProps {
  content: string;
}

export function MarkdownMessage({ content }: MarkdownMessageProps) {
  return (
    <div className="min-w-0 break-words">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
        {content}
      </ReactMarkdown>
    </div>
  );
}
