import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Check, Copy, Download } from "lucide-react";
import type { Result } from "../api";

export function ReportView({ result, downloadUrl }: { result: Result | null; downloadUrl: string | null }) {
  const [copied, setCopied] = useState(false);
  if (!result) {
    return <section className="card"><p className="empty">The report appears here when the analysis is done.</p></section>;
  }
  const copy = async () => {
    await navigator.clipboard.writeText(result.markdown);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  return (
    <section className="card report">
      <header className="card-head">
        <h2>{result.kind === "report" ? "Report" : "Answer"}</h2>
        <div className="actions">
          <button className="btn ghost" onClick={copy}>
            {copied ? <Check size={15} /> : <Copy size={15} />} {copied ? "Copied" : "Copy Markdown"}
          </button>
          {downloadUrl && (
            <a className="btn ghost" href={downloadUrl} download>
              <Download size={15} /> Download .md
            </a>
          )}
        </div>
      </header>
      <article className="markdown">
        <ReactMarkdown remarkPlugins={[remarkGfm]}
          components={{ a: ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noreferrer" /> }}>
          {result.markdown}
        </ReactMarkdown>
      </article>
    </section>
  );
}
