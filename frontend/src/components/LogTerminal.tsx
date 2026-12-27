import { useEffect, useRef, useState } from "react";
import { ArrowDownToLine, Terminal, Trash2 } from "lucide-react";
import type { EventChannel, EventRecord } from "@/services/api";

interface LogTerminalProps {
  events: EventRecord[];
  sseConnected: boolean;
  onClear: () => void;
  defaultFilter?: "all" | EventChannel;
}

const CHANNEL_OPTIONS: Array<{ value: "all" | EventChannel; label: string }> = [
  { value: "all", label: "全部" },
  { value: "selector", label: "选课" },
  { value: "vpn", label: "VPN" },
  { value: "network", label: "网络" },
  { value: "auth", label: "认证" },
  { value: "system", label: "系统" },
];

const LEVEL_CLASS: Record<EventRecord["level"], string> = {
  info: "text-slate-300",
  success: "text-emerald-400",
  warn: "text-amber-300",
  error: "text-rose-400",
};

const CHANNEL_TAG_CLASS: Record<EventChannel, string> = {
  vpn: "bg-indigo-500/20 text-indigo-300",
  network: "bg-sky-500/20 text-sky-300",
  auth: "bg-blue-500/20 text-blue-300",
  selector: "bg-emerald-500/20 text-emerald-300",
  system: "bg-slate-600/30 text-slate-300",
};

function formatTime(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString("zh-CN", { hour12: false });
  } catch {
    return iso;
  }
}

export default function LogTerminal({
  events,
  sseConnected,
  onClear,
  defaultFilter = "all",
}: LogTerminalProps) {
  const [filter, setFilter] = useState<"all" | EventChannel>(defaultFilter);
  const [autoScroll, setAutoScroll] = useState(true);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const visibleEvents =
    filter === "all" ? events : events.filter((item) => item.channel === filter);

  useEffect(() => {
    const el = containerRef.current;
    if (autoScroll && el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [visibleEvents.length, autoScroll]);

  return (
    <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-950 text-slate-100 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-4 py-2.5">
        <div className="flex items-center gap-2">
          <Terminal className="h-4 w-4 text-emerald-400" />
          <span className="text-xs font-semibold tracking-wide">实时事件日志（SSE）</span>
          <span
            className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
              sseConnected
                ? "bg-emerald-500/15 text-emerald-300"
                : "bg-rose-500/15 text-rose-300"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${sseConnected ? "bg-emerald-400" : "bg-rose-400"}`}
            />
            {sseConnected ? "已连接" : "重连中"}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {CHANNEL_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => setFilter(opt.value)}
              className={`rounded-md px-2 py-0.5 text-[11px] font-medium transition ${
                filter === opt.value
                  ? "bg-slate-700 text-white"
                  : "text-slate-400 hover:bg-slate-800 hover:text-slate-200"
              }`}
            >
              {opt.label}
            </button>
          ))}

          <button
            type="button"
            onClick={() => setAutoScroll((prev) => !prev)}
            className={`ml-1 inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] ${
              autoScroll
                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                : "border-slate-700 text-slate-400"
            }`}
            title="切换自动滚动到底部"
          >
            <ArrowDownToLine className="h-3 w-3" />
            滚底
          </button>

          <button
            type="button"
            onClick={onClear}
            className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-0.5 text-[11px] text-slate-400 hover:bg-slate-800 hover:text-slate-200"
            title="清空当前显示"
          >
            <Trash2 className="h-3 w-3" />
            清空
          </button>
        </div>
      </div>

      <div
        ref={containerRef}
        className="h-64 overflow-y-auto px-4 py-3 font-mono text-xs leading-relaxed"
      >
        {visibleEvents.length === 0 ? (
          <div className="flex h-full items-center justify-center text-slate-500">
            暂无日志事件。点击顶部「探测网络」、启动 VPN 或登录教务后将在此实时显示。
          </div>
        ) : (
          <ul className="space-y-1">
            {visibleEvents.map((event) => (
              <li key={event.id} className="flex items-start gap-2 break-all">
                <span className="shrink-0 text-slate-500">{formatTime(event.timestamp)}</span>
                <span
                  className={`shrink-0 rounded px-1.5 py-0 text-[10px] uppercase ${CHANNEL_TAG_CLASS[event.channel]}`}
                >
                  {event.channel}
                </span>
                <span className={LEVEL_CLASS[event.level]}>{event.message}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
