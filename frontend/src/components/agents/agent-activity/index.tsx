"use client";
// beui.dev/components/agents/agent-activity

import { ChevronDown } from "lucide-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { type ReactNode, useCallback, useId, useLayoutEffect, useRef, useState } from "react";
import { AgentDisclosure } from "@/components/agents/agent-disclosure";
import { ThinkingShimmer } from "@/components/agents/loading-states/thinking-shimmer";
import {
  EASE_OUT,
  SPRING_LAYOUT,
  SPRING_SWAP,
} from "@/lib/ease";
import { useStatusOpen } from "@/lib/hooks/use-status-open";
import { useMessages } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { ActivityRow } from "./activity-row";
import {
  type AgentActivityTranslate,
  agentActivityMessages,
} from "./messages";
import type {
  AgentActivityContentType,
  AgentActivityItem,
  AgentActivityProps,
} from "./types";

export {
  type AgentActivityMessages,
  agentActivityMessages,
} from "./messages";
export type {
  AgentActivityContentType,
  AgentActivityItem,
  AgentActivityProps,
  AgentActivitySearch,
  AgentActivityStatus,
  AgentActivityStep,
  AgentActivityText,
  AgentActivityTool,
  AgentActivityTrace,
  AgentTraceStatus,
  AgentSearchResult,
  AgentStepStatus,
  AgentTraceKind,
} from "./types";

function formatDuration(duration: number, t: AgentActivityTranslate) {
  const seconds = Math.max(0, Math.round(duration));
  if (seconds < 60) return t("seconds", { seconds });

  const minutes = Math.floor(seconds / 60);
  const remainder = seconds % 60;
  return remainder === 0
    ? t("minutes", { minutes })
    : t("minutesSeconds", { minutes, seconds: remainder });
}

function getContentType(items: AgentActivityItem[]): AgentActivityContentType {
  const first = items[0]?.type;
  return first && items.every((item) => item.type === first) ? first : "mixed";
}

function getActiveLabel(
  type: AgentActivityContentType,
  t: AgentActivityTranslate,
) {
  if (type === "search") return t("searching");
  if (type === "tool") return t("runningTools");
  if (type === "trace") return t("workingTrace");
  if (type === "mixed") return t("workingMixed");
  return t("thinking");
}

function getSummary(
  type: AgentActivityContentType,
  items: AgentActivityItem[],
  duration: number,
  t: AgentActivityTranslate,
): ReactNode {
  const count = items.length;
  if (type === "step" || type === "text") {
    // Raw template, split around the placeholder so the duration keeps its tabular figures.
    const [before, after = ""] = t("thoughtFor").split("{duration}");
    return (
      <>
        {before}
        <span className="tabular-nums">{formatDuration(duration, t)}</span>
        {after}
      </>
    );
  }
  if (type === "search") return t("searched");
  if (type === "tool") {
    if (count === 0) return null;
    return t(count === 1 ? "ranToolsOne" : "ranToolsOther", { count });
  }
  if (type === "trace") {
    const messages = items.filter(
      (item) =>
        item.type === "trace" &&
        (item.kind === "thinking" || item.kind === "message"),
    ).length;
    const tools = count - messages;
    // 计数为 0 的部分不渲染，只在有内容时拼接对应文本。
    const parts: string[] = [];
    if (tools > 0) {
      parts.push(
        t(tools === 1 ? "toolCallsOne" : "toolCallsOther", { count: tools }),
      );
    }
    if (messages > 0) {
      parts.push(
        t(messages === 1 ? "messagesOne" : "messagesOther", {
          count: messages,
        }),
      );
    }
    if (parts.length === 0) return null;
    if (parts.length === 1) return parts[0];
    return t("traceSummary", { toolCalls: parts[0], messages: parts[1] });
  }
  return t(count === 1 ? "completedStepsOne" : "completedStepsOther", {
    count,
  });
}

export function AgentActivity({
  items,
  contentType: initialContentType,
  status = "working",
  duration = 0,
  open,
  defaultOpen = false,
  onOpenChange,
  collapseOnComplete = true,
  activeLabel,
  summary,
  renderWorkingStatus,
  renderCompletedStatus,
  maxHeight = 208,
  labels,
  className,
  contentClassName,
}: AgentActivityProps) {
  const reduce = useReducedMotion() ?? false;
  const t = useMessages("agentActivity", agentActivityMessages, labels);
  const baseId = useId();
  const triggerId = `${baseId}-trigger`;
  const contentId = `${baseId}-content`;
  const contentRef = useRef<HTMLDivElement>(null);
  const viewportRef = useRef<HTMLDivElement>(null);
  const [contentHeight, setContentHeight] = useState(0);
  // When the work completes, the panel stays open or folds as asked.
  const [currentOpen, setOpen] = useStatusOpen({
    status,
    open,
    defaultOpen: defaultOpen || status === "working",
    onOpenChange,
    decide: (previous, next) =>
      previous === "working" && next === "complete" ? !collapseOnComplete : undefined,
  });
  const working = status === "working";
  const expanded = currentOpen;
  const contentType = items.length
    ? getContentType(items)
    : (initialContentType ?? "mixed");
  const cappedHeight = Math.min(contentHeight, Math.max(0, maxHeight));
  const viewportHeight = cappedHeight;
  const capped = contentHeight > maxHeight;
  // 工作中展开某一行时暂停贴底，避免行头被新增的详情推出视口；收起后恢复。
  const expandedRowsRef = useRef(0);
  const [expandedRows, setExpandedRows] = useState(0);
  const followingRef = useRef(true);
  const handleRowExpandedChange = useCallback((isExpanded: boolean) => {
    expandedRowsRef.current = Math.max(
      0,
      expandedRowsRef.current + (isExpanded ? 1 : -1),
    );
    setExpandedRows(expandedRowsRef.current);
  }, []);

  useLayoutEffect(() => {
    const node = contentRef.current;
    if (!node) return;

    const measure = () => setContentHeight(node.offsetHeight);
    measure();

    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  useLayoutEffect(() => {
    if (!working) return;
    const viewport = viewportRef.current;
    if (!viewport) return;
    if (!expanded || expandedRowsRef.current > 0 || !followingRef.current) return;
    viewport.scrollTop = viewport.scrollHeight;
  }, [working, expanded, contentHeight, expandedRows]);

  const toggle = () => {
    const next = !currentOpen;
    setOpen(next);
    if (next) {
      followingRef.current = true;
      requestAnimationFrame(() => {
        const viewport = viewportRef.current;
        if (!viewport) return;
        viewport.scrollTo?.({ top: working ? viewport.scrollHeight : 0 });
      });
    }
  };

  const handleViewportScroll = () => {
    if (!working) return;
    const viewport = viewportRef.current;
    if (!viewport) return;
    followingRef.current =
      viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight <= 8;
  };

  const liveLabel = activeLabel ?? getActiveLabel(contentType, t);
  const completedSummary = summary ?? getSummary(contentType, items, duration, t);
  const maskImage = capped
    ? working
      ? "linear-gradient(to bottom, transparent, black 12px)"
      : "linear-gradient(to bottom, transparent, black 12px, black calc(100% - 12px), transparent)"
    : undefined;

  return (
    <div
      data-state={working ? "working" : expanded ? "open" : "closed"}
      data-content={contentType}
      aria-busy={working}
      className={cn("w-full text-sm", className)}
    >
      <button
        id={triggerId}
        type="button"
        aria-expanded={expanded}
        aria-controls={contentId}
        onClick={toggle}
        className="group flex h-7 min-w-0 items-center gap-1.5 rounded-lg text-left font-medium text-muted-foreground outline-none transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
      >
        {working ? (
          <span role="status" className="min-w-0 truncate">
            {renderWorkingStatus
              ? renderWorkingStatus({ label: liveLabel, duration })
              : <ThinkingShimmer>{liveLabel}</ThinkingShimmer>}
          </span>
        ) : (
          <span className="truncate">
            {renderCompletedStatus
              ? renderCompletedStatus({ summary: completedSummary, duration })
              : completedSummary}
          </span>
        )}
        <motion.span
          aria-hidden="true"
          animate={{ rotate: expanded ? 180 : 0 }}
          transition={reduce ? { duration: 0 } : SPRING_SWAP}
          className="inline-flex shrink-0 text-muted-foreground/70 group-hover:text-foreground"
        >
          <ChevronDown className="size-3.5" />
        </motion.span>
      </button>

      <AgentDisclosure
        id={contentId}
        role="region"
        aria-labelledby={triggerId}
        open={expanded}
        openHeight={viewportHeight}
        push={!working}
      >
        <div
          ref={viewportRef}
          onScroll={handleViewportScroll}
          className={cn(
            "scrollbar-hide",
            capped && expanded ? "overflow-y-auto" : "overflow-y-hidden",
          )}
          style={{ height: viewportHeight, maskImage, WebkitMaskImage: maskImage }}
        >
          <div
            ref={contentRef}
            role="list"
            className={cn("space-y-0 pt-0.5", contentClassName)}
          >
            <AnimatePresence mode="popLayout">
              {items.map((item) => (
                <motion.div
                  layout="position"
                  key={item.id}
                  role="listitem"
                  initial={reduce ? { opacity: 1 } : { opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={reduce ? { opacity: 0 } : { opacity: 0, y: -3 }}
                  transition={
                    reduce
                      ? { duration: 0 }
                      : {
                          opacity: { duration: 0.18, ease: EASE_OUT },
                          y: SPRING_LAYOUT,
                          layout: SPRING_LAYOUT,
                        }
                  }
                >
                  <ActivityRow
                    item={item}
                    t={t}
                    onExpandedChange={handleRowExpandedChange}
                  />
                </motion.div>
              ))}
            </AnimatePresence>
          </div>
        </div>
      </AgentDisclosure>
    </div>
  );
}
