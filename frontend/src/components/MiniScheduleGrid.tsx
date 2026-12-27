import { useMemo } from "react";
import type { WishlistItem } from "@/services/api";

interface ScheduleSlot {
  weekDay: number;
  startUnit: number;
  endUnit: number;
  weekState?: string;
  rooms?: string;
}

interface PlacedEntry {
  item: WishlistItem;
  slot: ScheduleSlot;
  hasConflict: boolean;
}

const WEEKDAY_LABELS: Record<number, string> = {
  1: "周一",
  2: "周二",
  3: "周三",
  4: "周四",
  5: "周五",
  6: "周六",
  7: "周日",
};

const BINARY_WEEK_RE = /^[01]{10,}$/;

function weeksOverlap(wsA = "", wsB = ""): boolean {
  const a = wsA.trim();
  const b = wsB.trim();
  if (!BINARY_WEEK_RE.test(a) || !BINARY_WEEK_RE.test(b)) return true;
  const limit = Math.min(a.length, b.length);
  for (let i = 1; i < limit; i += 1) {
    if (a[i] === "1" && b[i] === "1") return true;
  }
  return false;
}

function parseSlots(raw: string): ScheduleSlot[] {
  try {
    const parsed = JSON.parse(raw) as unknown;
    return Array.isArray(parsed) ? (parsed as ScheduleSlot[]) : [];
  } catch {
    return [];
  }
}

export default function MiniScheduleGrid({ items }: { items: WishlistItem[] }) {
  const { days, maxUnit, cellMap } = useMemo(() => {
    const active = items.filter((item) => item.status !== "failed" && item.status !== "skipped");
    const parsedEntries: Array<{ item: WishlistItem; slot: ScheduleSlot }> = [];
    let hasWeekend = false;
    let highestUnit = 10;

    for (const item of active) {
      for (const slot of parseSlots(item.schedule_json)) {
        if (!slot.weekDay || !slot.startUnit) continue;
        const endUnit = Math.max(slot.startUnit, slot.endUnit || slot.startUnit);
        if (slot.weekDay >= 6) hasWeekend = true;
        if (endUnit > highestUnit) highestUnit = Math.min(13, endUnit);
        parsedEntries.push({
          item,
          slot: { ...slot, endUnit },
        });
      }
    }

    const dayList = hasWeekend ? [1, 2, 3, 4, 5, 6, 7] : [1, 2, 3, 4, 5];
    const map = new Map<string, PlacedEntry[]>();

    for (let u = 1; u <= highestUnit; u += 1) {
      for (const d of dayList) {
        const key = `${d}-${u}`;
        const matches = parsedEntries.filter(
          (e) => e.slot.weekDay === d && e.slot.startUnit <= u && e.slot.endUnit >= u,
        );
        if (matches.length === 0) continue;

        const placed: PlacedEntry[] = matches.map((entry, idx) => {
          const overlapsAnother = matches.some(
            (other, oIdx) =>
              oIdx !== idx &&
              other.item.id !== entry.item.id &&
              weeksOverlap(entry.slot.weekState, other.slot.weekState),
          );
          return {
            item: entry.item,
            slot: entry.slot,
            hasConflict: overlapsAnother,
          };
        });
        map.set(key, placed);
      }
    }

    return { days: dayList, maxUnit: highestUnit, cellMap: map };
  }, [items]);

  if (cellMap.size === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 px-3 py-4 text-center text-[11px] text-slate-500 dark:border-slate-700 dark:text-slate-400">
        当前心愿单暂无可绘制的上课时间段（时间「待定」的课程不会显示在课表网格中）。
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <div className="overflow-x-auto rounded-xl border border-slate-200/80 dark:border-slate-800">
        <table className="w-full min-w-[440px] table-fixed border-collapse text-[10px]">
          <thead>
            <tr className="bg-slate-50 text-slate-500 dark:bg-slate-950 dark:text-slate-400">
              <th className="w-9 border-b border-r border-slate-200/80 py-1.5 font-medium dark:border-slate-800">
                节次
              </th>
              {days.map((d) => (
                <th
                  key={d}
                  className="border-b border-r border-slate-200/80 py-1.5 font-medium last:border-r-0 dark:border-slate-800"
                >
                  {WEEKDAY_LABELS[d]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Array.from({ length: maxUnit }, (_, i) => i + 1).map((unit) => (
              <tr key={unit}>
                <td className="border-b border-r border-slate-200/60 bg-slate-50/60 py-1 text-center font-mono text-slate-400 dark:border-slate-800/80 dark:bg-slate-950/50 dark:text-slate-500">
                  {unit}
                </td>
                {days.map((d) => {
                  const entries = cellMap.get(`${d}-${unit}`) ?? [];
                  return (
                    <td
                      key={`${d}-${unit}`}
                      className="border-b border-r border-slate-200/60 p-0.5 align-top last:border-r-0 dark:border-slate-800/80"
                    >
                      {entries.length > 0 && (
                        <div className="space-y-0.5">
                          {entries.map((entry) => {
                            const colorCls = entry.hasConflict
                              ? "bg-amber-100 text-amber-900 border border-amber-300 dark:bg-amber-950/80 dark:text-amber-200 dark:border-amber-700"
                              : entry.item.status === "success"
                                ? "bg-emerald-100 text-emerald-800 border border-emerald-300 dark:bg-emerald-950/80 dark:text-emerald-200 dark:border-emerald-700"
                                : entry.item.group_name
                                  ? "bg-indigo-100 text-indigo-800 border border-indigo-200 dark:bg-indigo-950/80 dark:text-indigo-200 dark:border-indigo-700"
                                  : "bg-blue-100 text-blue-800 border border-blue-200 dark:bg-blue-950/80 dark:text-blue-200 dark:border-blue-800";
                            return (
                              <div
                                key={`${entry.item.id}-${unit}`}
                                title={`${entry.item.course_name}${entry.item.group_name ? ` [${entry.item.group_name}]` : ""} · ${entry.item.teacher} · ${entry.item.schedule_text}`}
                                className={`truncate rounded px-1 py-0.5 font-medium leading-tight ${colorCls}`}
                              >
                                {entry.item.course_name}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-center gap-3 text-[10px] text-slate-500 dark:text-slate-400">
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-xs border border-blue-300 bg-blue-100 dark:border-blue-700 dark:bg-blue-950" />
          待抢课程
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-xs border border-indigo-300 bg-indigo-100 dark:border-indigo-700 dark:bg-indigo-950" />
          互斥备选组
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-xs border border-emerald-300 bg-emerald-100 dark:border-emerald-700 dark:bg-emerald-950" />
          已选上
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-xs border border-amber-300 bg-amber-100 dark:border-amber-700 dark:bg-amber-950" />
          时间重叠冲突
        </span>
      </div>
    </div>
  );
}
