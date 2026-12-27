// SPDX-License-Identifier: GPL-3.0-only
// SUEP Online - https://github.com/sueryet/suep-online
// Free open-source & anti-resale notice. Must not be removed or obscured to
// repackage or resell this project in violation of GNU GPL-3.0-only.

import { useState } from "react";
import { AlertTriangle, ExternalLink, ShieldCheck } from "lucide-react";

interface FirstRunNoticeModalProps {
  open: boolean;
  onAccept: () => void;
}

const REPO_URL = "https://github.com/sueryet/suep-online";

export default function FirstRunNoticeModal({ open, onAccept }: FirstRunNoticeModalProps) {
  const [checked, setChecked] = useState(false);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="first-run-notice-title"
    >
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-3">
          <img
            src="/icon.png"
            alt="SUEP Online"
            className="h-10 w-10 shrink-0 rounded-xl object-contain"
          />
          <div>
            <h2
              id="first-run-notice-title"
              className="text-base font-semibold text-slate-900 dark:text-slate-100"
            >
              SUEP Online · 开源免费与合规使用声明
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              首次启动提示 · 请仔细阅读并确认
            </p>
          </div>
        </div>

        <div className="mt-4 rounded-xl border border-amber-300/80 bg-amber-50/90 p-3.5 text-xs leading-relaxed text-amber-950 dark:border-amber-800/80 dark:bg-amber-950/40 dark:text-amber-200">
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
            <div className="space-y-1">
              <p>
                本软件基于 <strong>GNU GPL-3.0</strong> 协议<strong>永久免费开源</strong>
                ，官方仓库：
                <a
                  href={REPO_URL}
                  target="_blank"
                  rel="noreferrer"
                  className="ml-1 inline-flex items-center gap-0.5 font-mono underline decoration-amber-600/60 underline-offset-2 hover:text-amber-700 dark:hover:text-amber-100"
                >
                  github.com/sueryet/suep-online
                  <ExternalLink className="h-3 w-3" />
                </a>
              </p>
              <p className="font-semibold text-rose-700 dark:text-rose-300">
                如果你是通过付费购买获得本软件，请立刻申请退款并举报倒卖者。
              </p>
            </div>
          </div>
        </div>

        <ul className="mt-4 space-y-2 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
          <li className="flex items-start gap-2">
            <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-blue-600 dark:text-blue-400" />
            <span>
              <strong>非官方工具：</strong>
              个人开源学习项目，与上海电力大学官方及教务/信息部门无隶属、合作或授权关系。
            </span>
          </li>
          <li className="flex items-start gap-2">
            <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-blue-600 dark:text-blue-400" />
            <span>
              <strong>严禁代抢与压测：</strong>
              仅限个人单账号学习与日常便利使用；客户端已启用单实例防多开保护与{" "}
              <code className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[11px] dark:bg-slate-800">
                ≥1000ms
              </code>{" "}
              请求间隔下限。
            </span>
          </li>
          <li className="flex items-start gap-2">
            <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-blue-600 dark:text-blue-400" />
            <span>
              <strong>本地优先隐私：</strong>
              所有数据仅在本机处理，不向任何第三方上传账号、Cookie 或教务信息。
            </span>
          </li>
        </ul>

        <label className="mt-5 flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-xs text-slate-700 transition hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-200 dark:hover:bg-slate-800/70">
          <input
            type="checkbox"
            checked={checked}
            onChange={(e) => setChecked(e.target.checked)}
            className="rounded border-slate-300"
          />
          <span>我已知晓并同意上述条款（不再提示）</span>
        </label>

        <div className="mt-4 flex justify-end">
          <button
            type="button"
            disabled={!checked}
            onClick={onAccept}
            className="inline-flex items-center justify-center rounded-xl bg-blue-600 px-5 py-2 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-45"
          >
            开始使用
          </button>
        </div>
      </div>
    </div>
  );
}
