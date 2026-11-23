import { Check, Loader2, ShieldAlert, ShieldCheck, X } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { GuardrailResult, ToolChipState } from "@/lib/types";

interface ToolChipsProps {
  tools?: ToolChipState[];
  guardrail?: GuardrailResult | null;
}

export function ToolChips({ tools, guardrail }: ToolChipsProps) {
  const hasTools = Boolean(tools && tools.length > 0);
  if (!hasTools && !guardrail) {
    return null;
  }

  return (
    <div className="mb-2 flex flex-wrap items-center gap-1.5">
      {tools?.map((tool, idx) => (
        <Badge
          key={`${tool.name}-${idx}`}
          variant={tool.status === "error" ? "destructive" : "secondary"}
          className="h-auto gap-1 px-2 py-0.5 text-[11px] font-medium"
        >
          {tool.status === "running" && <Loader2 className="size-3 animate-spin" />}
          {tool.status === "done" && <Check className="size-3 text-emerald-600" />}
          {tool.status === "error" && <X className="size-3" />}
          <span>{tool.name}</span>
          {tool.summary ? <span className="opacity-75">· {tool.summary}</span> : null}
        </Badge>
      ))}

      {guardrail ? (
        <Badge
          variant={guardrail.passed ? "outline" : "destructive"}
          className={`h-auto gap-1 px-2 py-0.5 text-[11px] font-medium ${
            guardrail.passed ? "border-emerald-300 bg-emerald-50 text-emerald-700" : ""
          }`}
        >
          {guardrail.passed ? (
            <ShieldCheck className="size-3" />
          ) : (
            <ShieldAlert className="size-3" />
          )}
          <span>
            {guardrail.passed
              ? guardrail.retried
                ? "Guardrail · Đã tự sửa & Đạt"
                : "Guardrail · Đạt"
              : `Guardrail · ${guardrail.violations.join(", ") || "Cảnh báo"}`}
          </span>
        </Badge>
      ) : null}
    </div>
  );
}
