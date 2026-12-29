import {
  Check,
  CheckCircle2,
  Circle,
  ChevronDown,
  FileText,
  Globe2,
  Loader2,
  PencilLine,
  Search,
  SquareTerminal,
  Wrench,
  XCircle,
} from "lucide-react";
import {
  AnimatePresence,
  motion,
  PresenceContext,
  useReducedMotion,
} from "motion/react";
import { useLayoutEffect, useState } from "react";
import { IconSwap } from "@/components/agents/icon-swap";
import { EASE_OUT, SPRING_LAYOUT } from "@/lib/ease";
import { cn } from "@/lib/utils";
import type { AgentActivityTranslate } from "./messages";
import type {
  AgentActivityItem,
  AgentActivitySearch,
  AgentActivityStep,
  AgentActivityText,
  AgentActivityTool,
  AgentActivityTrace,
  AgentSearchResult,
} from "./types";

function StepRow({ item }: { item: AgentActivityStep }) {
  const state = item.status ?? "complete";

  return (
    <div className="flex min-h-7 items-start gap-2.5 rounded-md px-1.5 py-1">
      {/* The marker morphs as the step moves on: a finished step's dot
          blurs into its check rather than snapping. */}
      <span
        aria-hidden="true"
        className="relative mt-0.5 grid size-4 shrink-0 place-items-center text-muted-foreground/70"
      >
        <IconSwap id={state}>
            {state === "complete" ? (
              <Check className="size-4" strokeWidth={1.8} />
            ) : state === "active" ? (
              <span className="relative grid size-3 place-items-center">
                {/* The pulse is a mount animation. Clear the presence context so
                    IconSwap cannot freeze it on a step that mounts active. */}
                <PresenceContext.Provider value={null}>
                  <motion.span
                    className="absolute inset-0 rounded-full bg-foreground/10"
                    animate={{ opacity: [0.35, 0.8, 0.35] }}
                    transition={{ duration: 1.5, ease: "easeInOut", repeat: Number.POSITIVE_INFINITY }}
                  />
                </PresenceContext.Provider>
                <span className="size-1.5 rounded-full bg-foreground/60" />
              </span>
            ) : (
              <Circle className="size-3" strokeWidth={1.5} />
            )}
        </IconSwap>
      </span>
      <span
        className={cn(
          "min-w-0 flex-1 leading-5",
          state === "pending" ? "text-muted-foreground/55" : "text-foreground/90",
        )}
      >
        {item.label}
      </span>
      {item.meta ? (
        <span className="shrink-0 leading-5 text-muted-foreground/55">
          {item.meta}
        </span>
      ) : null}
    </div>
  );
}

function TextRow({ item }: { item: AgentActivityText }) {
  return (
    <div className="rounded-md px-1.5 py-1 leading-5 text-muted-foreground">
      {item.content}
    </div>
  );
}

function SearchResultRow({
  result,
}: {
  result: AgentSearchResult;
}) {
  const content = (
    <>
      <span
        aria-hidden="true"
        className="grid size-5 shrink-0 place-items-center text-muted-foreground"
      >
        {result.icon ?? <Globe2 className="size-3" strokeWidth={2} />}
      </span>
      <span className="min-w-0 truncate font-medium text-foreground/90">
        {result.title}
      </span>
      {result.domain ? (
        <span className="min-w-0 truncate text-muted-foreground/55">
          {result.domain}
        </span>
      ) : null}
    </>
  );
  const className = cn(
    "flex min-h-7 items-center gap-2 rounded-md px-1.5 py-1 text-left outline-none transition-colors",
    result.url && "hover:bg-foreground/[0.04] focus-visible:ring-2 focus-visible:ring-ring",
  );

  return result.url ? (
    <a href={result.url} className={className}>
      {content}
    </a>
  ) : (
    <div className={className}>{content}</div>
  );
}

function SearchRow({
  item,
  t,
}: {
  item: AgentActivitySearch;
  t: AgentActivityTranslate;
}) {
  const reduce = useReducedMotion() ?? false;
  const enter = reduce ? { opacity: 1 } : { opacity: 0, y: 6 };
  const visible = { opacity: 1, y: 0 };
  const exit = reduce ? { opacity: 0 } : { opacity: 0, y: -3 };
  const transition = reduce
    ? { duration: 0 }
    : {
        opacity: { duration: 0.18, ease: EASE_OUT },
        y: SPRING_LAYOUT,
        layout: SPRING_LAYOUT,
      };

  return (
    <div className="space-y-0.5">
      <div className="flex min-h-7 items-center gap-2.5 rounded-md px-1.5 py-1 text-muted-foreground">
        <Search aria-hidden="true" className="size-4 shrink-0" strokeWidth={1.7} />
        <span className="min-w-0 truncate">{item.query}</span>
      </div>
      {item.results?.length ? (
        <div className="space-y-0.5 pl-4">
          <AnimatePresence initial mode="popLayout">
            {item.results.map((result) => (
              <motion.div
                layout="position"
                key={result.id}
                initial={enter}
                animate={visible}
                exit={exit}
                transition={transition}
              >
                <SearchResultRow result={result} />
              </motion.div>
            ))}
          </AnimatePresence>
        </div>
      ) : null}
      <AnimatePresence initial>
        {item.moreCount ? (
          <motion.div
            key="more-results"
            initial={enter}
            animate={visible}
            exit={exit}
            transition={transition}
            className="px-1.5 py-1 pl-8 text-muted-foreground/55"
          >
            {t("moreResults", { count: item.moreCount })}
          </motion.div>
        ) : null}
      </AnimatePresence>
    </div>
  );
}

function ActionIcon({ action }: { action: string }) {
  if (action === "read") return <FileText className="size-4" />;
  if (action === "edit" || action === "write") {
    return <PencilLine className="size-4" />;
  }
  if (action === "run") return <SquareTerminal className="size-4" />;
  return <Wrench className="size-4" />;
}

const KNOWN_ACTIONS = ["read", "edit", "write", "run"] as const;

function ToolRow({
  item,
  t,
}: {
  item: AgentActivityTool;
  t: AgentActivityTranslate;
}) {
  const known = KNOWN_ACTIONS.find((action) => action === item.action);
  const action = known
    ? t(known)
    : item.action.charAt(0).toUpperCase() + item.action.slice(1);

  return (
    <div className="flex min-h-8 min-w-0 items-center gap-2.5 rounded-md px-1.5 py-0.5 leading-5">
      <span
        aria-hidden="true"
        className="grid size-4 shrink-0 place-items-center text-muted-foreground/70"
      >
        <ActionIcon action={item.action} />
      </span>
      <span className="shrink-0 font-medium text-foreground/90">{action}</span>
      <span className="min-w-0 flex-1 truncate rounded-lg bg-muted/80 px-2.5 py-1 font-mono text-xs text-muted-foreground/70">
        {item.target}
      </span>
      {typeof item.additions === "number" || typeof item.deletions === "number" ? (
        <span className="flex shrink-0 items-center gap-2 font-mono tabular-nums">
          {typeof item.additions === "number" ? (
            <span className="text-emerald-500">+{item.additions}</span>
          ) : null}
          {typeof item.deletions === "number" ? (
            <span className="text-rose-500">−{item.deletions}</span>
          ) : null}
        </span>
      ) : null}
    </div>
  );
}

function TraceIcon({ kind }: { kind: AgentActivityTrace["kind"] }) {
  if (kind === "write") return <PencilLine className="size-4" />;
  if (kind === "run") return <SquareTerminal className="size-4" />;
  return <Wrench className="size-4" />;
}

/**
 * Trailing status icon for a tool trace row. Positioned at the far right of
 * every trace row (before the chevron) so it never shifts between rows.
 */
function TraceStatus({ item }: { item: AgentActivityTrace }) {
  const status = item.status ?? "complete";
  if (status === "failed") {
    return <XCircle aria-hidden="true" className="size-3.5 shrink-0 text-red-500" />;
  }
  if (status === "running") {
    return (
      <Loader2
        aria-hidden="true"
        className="size-3.5 shrink-0 animate-spin text-primary/70"
      />
    );
  }
  return (
    <CheckCircle2
      aria-hidden="true"
      className="size-3.5 shrink-0 text-green-500"
    />
  );
}

function TraceRow({
  item,
  onExpandedChange,
}: {
  item: AgentActivityTrace;
  onExpandedChange?: (expanded: boolean) => void;
}) {
  const [expanded, setExpanded] = useState(Boolean(item.defaultOpen));
  const expandable = Boolean(item.children);
  const narrative = item.kind === "thinking" || item.kind === "message";
  const text = narrative ? (item.detail ?? item.label) : item.detail;
  const label = narrative ? null : item.label;

  useLayoutEffect(() => {
    if (!expanded) return;
    onExpandedChange?.(true);
    return () => onExpandedChange?.(false);
  }, [expanded, onExpandedChange]);

  if (!expandable) {
    if (narrative) {
      return (
        <div className="min-w-0 px-1 py-0.5">
          <p className="truncate text-[13px] leading-5 text-muted-foreground">
            {text}
          </p>
        </div>
      );
    }

    return (
      <div className="flex min-h-6 min-w-0 items-center gap-1.5 px-1 py-0.5">
        <span
          aria-hidden="true"
          className="grid size-3.5 shrink-0 place-items-center text-muted-foreground/60"
        >
          {item.icon ?? <TraceIcon kind={item.kind} />}
        </span>
        <span className="shrink-0 text-[13px] font-medium text-foreground/90">
          {item.label}
        </span>
        {item.detail ? (
          <span className="min-w-0 flex-1 truncate text-[13px] text-muted-foreground">
            {item.detail}
          </span>
        ) : null}
        {item.status ? <TraceStatus item={item} /> : null}
      </div>
    );
  }

  return (
    <div className="min-w-0 px-1 py-0.5">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((open) => !open)}
        title={narrative ? undefined : "查看调用详情"}
        className="group flex min-h-6 w-full min-w-0 cursor-pointer items-center gap-1.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
      >
        {narrative ? (
          <span className="min-w-0 flex-1 truncate text-[13px] leading-5 text-muted-foreground">
            {text}
          </span>
        ) : (
          <>
            <span
              aria-hidden="true"
              className="grid size-3.5 shrink-0 place-items-center text-muted-foreground/60"
            >
              {item.icon ?? <TraceIcon kind={item.kind} />}
            </span>
            <span className="shrink-0 text-[13px] font-medium text-foreground/90">
              {label}
            </span>
            {item.detail ? (
              <span className="min-w-0 flex-1 truncate text-[13px] text-muted-foreground">
                {item.detail}
              </span>
            ) : (
              <span className="min-w-0 flex-1" />
            )}
          </>
        )}
        {!narrative && item.status ? (
          <span className="ml-auto flex shrink-0 items-center">
            <TraceStatus item={item} />
          </span>
        ) : null}
        <ChevronDown
          aria-hidden="true"
          className={cn(
            "size-3 shrink-0 text-muted-foreground/50 transition-transform duration-200",
            expanded ? "rotate-180" : "rotate-0",
            !narrative && item.status ? "" : "ml-auto",
          )}
        />
      </button>
      <AnimatePresence initial={false}>
        {expanded ? (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.22, ease: EASE_OUT }}
            className="overflow-hidden"
          >
            <div
              className={cn(
                "pb-1.5 pr-1 text-[13px] leading-5 text-muted-foreground",
                narrative ? "pl-0" : "pl-5",
              )}
            >
              {item.children}
            </div>
          </motion.div>
        ) : null}
      </AnimatePresence>
    </div>
  );
}

export function ActivityRow({
  item,
  t,
  onExpandedChange,
}: {
  item: AgentActivityItem;
  t: AgentActivityTranslate;
  onExpandedChange?: (expanded: boolean) => void;
}) {
  if (item.type === "text") return <TextRow item={item} />;
  if (item.type === "search") return <SearchRow item={item} t={t} />;
  if (item.type === "tool") return <ToolRow item={item} t={t} />;
  if (item.type === "trace") return <TraceRow item={item} onExpandedChange={onExpandedChange} />;
  return <StepRow item={item} />;
}
