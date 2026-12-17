import { isValidElement, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import "../styles/markdown.css";

function CodeBlock({
  code,
  lang,
  className,
}: {
  code: string;
  lang: string;
  className?: string;
}) {
  const [copied, setCopied] = useState(false);
  const timerRef = useRef<number | null>(null);

  const markCopied = () => {
    setCopied(true);
    if (timerRef.current) {
      window.clearTimeout(timerRef.current);
    }
    timerRef.current = window.setTimeout(() => {
      setCopied(false);
      timerRef.current = null;
    }, 1800);
  };

  const handleCopy = async () => {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(code);
      } else {
        const textarea = document.createElement("textarea");
        textarea.value = code;
        textarea.style.position = "fixed";
        textarea.style.opacity = "0";
        document.body.appendChild(textarea);
        textarea.select();
        document.execCommand("copy");
        document.body.removeChild(textarea);
      }
      markCopied();
    } catch {
      // 复制失败就保持原样，不假报成功
    }
  };

  useEffect(() => {
    return () => {
      if (timerRef.current) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  return (
    <div className="code-block">
      <div className="code-header">
        <span>{lang}</span>
        <button type="button" onClick={() => void handleCopy()}>
          {copied ? "已复制" : "复制"}
        </button>
      </div>
      <pre>
        <code className={className}>{code}</code>
      </pre>
    </div>
  );
}

export default function MessageContent({ content }: { content: string }) {
  return (
    <div className="md-content">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          pre({ children }) {
            const child = Array.isArray(children) ? children[0] : children;

            if (isValidElement(child)) {
              const childProps = child.props as {
                className?: string;
                children?: ReactNode;
              };

              const rawChildren = childProps.children;
              const codeText = (
                Array.isArray(rawChildren)
                  ? rawChildren.join("")
                  : String(rawChildren ?? "")
              ).replace(/\n$/, "");

              const lang =
                /language-(\w+)/.exec(childProps.className || "")?.[1] ||
                "code";

              return (
                <CodeBlock
                  code={codeText}
                  lang={lang}
                  className={childProps.className}
                />
              );
            }

            return <pre>{children}</pre>;
          },
          code({ children, className }) {
            return (
              <code className={className || "inline-code"}>{children}</code>
            );
          },
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
