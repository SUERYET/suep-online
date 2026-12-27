import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any

# Verified SHIEP anchor from Reference/SHIEP-PreSelection-Script/README.md & main.py:
# 2025-2026学年 第2学期 (2026上 / 26-1) = 404
# 2026-2027学年 第1学期 (2026下 / 26-2) = 424 (+20 per semester, +40 per academic year).
_BASE_START_YEAR = 2025
_BASE_TERM = 2
_BASE_YEAR_HALF = 2026
_BASE_HALF = 1
_BASE_ID = 404

_CN_NUMS = (
    "一",
    "二",
    "三",
    "四",
    "五",
    "六",
    "七",
    "八",
    "九",
    "十",
    "十一",
    "十二",
    "十三",
    "十四",
    "十五",
)
_CN_PREFIX_RE = re.compile(r"^[（(][一二三四五六七八九十百]+[）)]")
_ACADEMIC_YEAR_RE = re.compile(
    r"^(\d{4})\s*-\s*(\d{4})\s*(?:学年)?\s*(?:-|第)?\s*([12])\s*(?:学期)?$"
)
_DATE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_TIME_SPAN_RE = re.compile(r"(\d{1,2}):(\d{2})\s*[~至\-]\s*(\d{1,2}):(\d{2})")
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
_FAILED_TOKENS = ("不及格", "缺考", "缓考", "旷考")
_EMPTY_MARKERS = ("没有找到", "暂无", "无记录", "无数据")


def parse_semester(raw: str) -> str:
    """Convert academic-year ('2025-2026-2') or legacy ('26-1') strings to EAMS semesterId."""
    text = raw.strip()
    if not text:
        return ""
    if text.isdigit():
        return text

    ay_match = _ACADEMIC_YEAR_RE.match(text)
    if ay_match:
        start_year = int(ay_match.group(1))
        term = int(ay_match.group(3))
        return str(_BASE_ID + (start_year - _BASE_START_YEAR) * 40 + (term - _BASE_TERM) * 20)

    if "-" in text:
        try:
            year_str, half_str = text.split("-", 1)
            year = int(year_str.strip())
            if year < 100:
                year += 2000
            half = int(half_str.strip())
            if half not in (1, 2):
                return text
            return str(_BASE_ID + (year - _BASE_YEAR_HALF) * 40 + (half - _BASE_HALF) * 20)
        except ValueError:
            return text

    return text


def semester_hint(sid: str) -> str:
    """Return academic-year human-readable label for a numeric EAMS semesterId."""
    try:
        num = int(sid.strip())
    except ValueError:
        return ""
    diff = num - _BASE_ID
    if diff % 20 != 0:
        return f"学期 ID={num}"
    steps = diff // 20
    abs_term = _BASE_START_YEAR * 2 + 1 + steps
    start_year = abs_term // 2
    term = (abs_term % 2) + 1
    return f"{start_year}-{start_year + 1}学年 第{term}学期（ID={num}）"


class _TableParser(HTMLParser):
    """Pure-Python HTML table extractor returning tables -> rows -> cell texts."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._table_depth = 0
        self._current_table: list[list[str]] | None = None
        self._current_row: list[str] | None = None
        self._current_cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        t = tag.lower()
        if t == "table":
            if self._table_depth == 0:
                self._current_table = []
            self._table_depth += 1
        elif t == "tr" and self._table_depth >= 1 and self._current_table is not None:
            self._current_row = []
        elif t in ("td", "th") and self._current_row is not None:
            self._current_cell = []
        elif t == "br" and self._current_cell is not None:
            self._current_cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th") and self._current_cell is not None and self._current_row is not None:
            text = re.sub(r"\s+", " ", "".join(self._current_cell)).strip()
            self._current_row.append(text)
            self._current_cell = None
        elif t == "tr" and self._current_row is not None and self._current_table is not None:
            if any(cell for cell in self._current_row):
                self._current_table.append(self._current_row)
            self._current_row = None
        elif t == "table" and self._table_depth > 0:
            self._table_depth -= 1
            if self._table_depth == 0 and self._current_table is not None:
                if self._current_table:
                    self.tables.append(self._current_table)
                self._current_table = None

    def handle_data(self, data: str) -> None:
        if self._current_cell is not None:
            self._current_cell.append(data)


def extract_html_tables(html: str) -> list[list[list[str]]]:
    parser = _TableParser()
    parser.feed(html)
    parser.close()
    return parser.tables


def _to_float_or_none(value: str) -> float | None:
    match = _NUMBER_RE.search(value.replace(",", ""))
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def _is_header_row(row: list[str], keywords: tuple[str, ...]) -> bool:
    joined = " ".join(row)
    return sum(1 for kw in keywords if kw in joined) >= 2


def _clean_row(row: list[str]) -> list[str]:
    return [re.sub(r"\s+", " ", str(cell)).strip() for cell in row]


def _build_grade_col_map(row: list[str]) -> dict[str, int]:
    col_map: dict[str, int] = {}
    skip_score_tokens = ("平时", "期中", "期末", "实验", "补考", "重修")
    for idx, h in enumerate(row):
        if "学年" in h or "学期" in h:
            col_map.setdefault("semester", idx)
        elif "课程代码" in h:
            col_map.setdefault("course_code", idx)
        elif "课程序号" in h:
            col_map.setdefault("course_no", idx)
        elif "课程名称" in h or "课程名" in h:
            col_map.setdefault("course_name", idx)
        elif "类别" in h or "性质" in h:
            col_map.setdefault("course_type", idx)
        elif "学分" in h:
            col_map.setdefault("credits", idx)
        elif "绩点" in h:
            col_map.setdefault("gpa", idx)
        elif "最终" in h:
            col_map["score_final"] = idx
        elif "总评" in h or "初修" in h:
            col_map["score_initial"] = idx
        elif "成绩" in h and not any(tok in h for tok in skip_score_tokens):
            if "score_initial" not in col_map:
                col_map["score_initial"] = idx
            elif "score_final" not in col_map:
                col_map["score_final"] = idx
    if "course_name" not in col_map:
        return {}
    return col_map


def _summarize_grades(items: list[dict[str, Any]]) -> dict[str, Any]:
    total_credits = 0.0
    gpa_credits = 0.0
    gpa_weighted_sum = 0.0
    failed_count = 0
    retake_count = 0

    for item in items:
        c = item["credits"]
        g = item["gpa"]
        if item["failed"]:
            failed_count += 1
        if item["retake_passed"]:
            retake_count += 1
        if c is not None and c > 0:
            total_credits += c
            if g is not None:
                gpa_credits += c
                gpa_weighted_sum += c * g

    weighted_gpa = round(gpa_weighted_sum / gpa_credits, 3) if gpa_credits > 0 else None
    return {
        "total_courses": len(items),
        "total_credits": round(total_credits, 2),
        "weighted_gpa": weighted_gpa,
        "failed_count": failed_count,
        "retake_count": retake_count,
    }


_GRADE_HEADER_LABELS = frozenset(
    {
        "学年学期",
        "学年度",
        "学年",
        "学期",
        "课程代码",
        "课程序号",
        "课程名称",
        "课程名",
        "课程类别",
        "课程性质",
        "学分",
        "总学分",
        "正考总评成绩",
        "总评成绩",
        "总评",
        "最终",
        "最终成绩",
        "绩点",
        "平均绩点",
        "门数",
        "比对类型",
        "成绩",
    }
)
_EXAM_HEADER_LABELS = frozenset(
    {
        "课程序号",
        "序号",
        "课程名称",
        "课程名",
        "考试类型",
        "考试日期",
        "考试安排",
        "考试时间",
        "考试地点",
        "考场",
        "教室",
        "座位",
        "座位号",
        "考试情况",
        "其它说明",
        "备注",
        "状态",
    }
)


def _is_grade_header_row(row: list[str]) -> bool:
    if not row or re.match(r"^\d{4}", row[0]):
        return False
    hits = [cell for cell in row if len(cell) <= 12 and cell in _GRADE_HEADER_LABELS]
    if len(hits) >= 3:
        return True
    return len(hits) >= 2 and ("课程名称" in hits or "学年度" in hits)


def _is_exam_header_row(row: list[str]) -> bool:
    if not row or re.match(r"^\d+\.", row[0]):
        return False
    hits = [cell for cell in row if len(cell) <= 12 and cell in _EXAM_HEADER_LABELS]
    return len(hits) >= 2


def _parse_grade_tables(tables: list[list[list[str]]]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    seen_items: set[tuple[str, ...]] = set()

    for table in tables:
        col_map: dict[str, int] | None = None
        skip_table = False
        for raw_row in table:
            row = _clean_row(raw_row)
            if len(row) < 4 or not any(row):
                continue
            joined = " ".join(row)
            if any(tok in joined for tok in _EMPTY_MARKERS):
                continue
            if _is_grade_header_row(row):
                mapped = _build_grade_col_map(row)
                if mapped:
                    col_map = mapped
                    skip_table = False
                elif col_map is None:
                    skip_table = True
                continue
            if skip_table:
                continue
            if row[0] in ("学年学期", "学期", "序号") or "课程名称" in row:
                continue

            row_key = tuple(row)

            if col_map:

                def _get(
                    key: str,
                    default: str = "",
                    _row: list[str] = row,
                    _map: dict[str, int] = col_map,
                ) -> str:
                    pos = _map.get(key)
                    if pos is not None and pos < len(_row):
                        return _row[pos]
                    return default

                name = _get("course_name")
                if not name:
                    continue
                semester_val = _get("semester")
                course_code = _get("course_code")
                course_no = _get("course_no")
                course_type = _get("course_type")
                credits_raw = _get("credits")
                raw_initial = _get("score_initial")
                raw_final = _get("score_final")
                score_initial = "" if raw_initial == "--" else raw_initial
                score_final = "" if raw_final == "--" else raw_final
                if not score_final and score_initial:
                    score_final = score_initial
                elif not score_initial and score_final:
                    score_initial = score_final
                gpa_raw = _get("gpa")
            else:
                # Positional fallback matching real SHIEP EAMS 9-column grade table:
                # [0] semester | [1] course_code | [2] course_no | [3] course_name
                # [4] course_type | [5] credits | [6] score1 | [7] score2 | [8] gpa
                if len(row) < 8:
                    continue
                semester_val = row[0]
                course_code = row[1]
                course_no = row[2]
                name = row[3]
                course_type = row[4]
                credits_raw = row[5]
                if len(row) >= 9:
                    raw_initial = row[6]
                    raw_final = row[7]
                    gpa_raw = row[8]
                else:
                    raw_initial = row[6]
                    raw_final = row[6]
                    gpa_raw = row[7]
                score_initial = "" if raw_initial == "--" else raw_initial
                score_final = "" if raw_final == "--" else raw_final
                if not score_final and score_initial:
                    score_final = score_initial
                elif not score_initial and score_final:
                    score_initial = score_final
                if not name:
                    continue

            dedup_key = (
                (semester_val, course_code, course_no, name)
                if (course_code or course_no)
                else row_key
            )
            if dedup_key in seen_items:
                continue
            seen_items.add(dedup_key)

            credits = _to_float_or_none(credits_raw)
            gpa = _to_float_or_none(gpa_raw)
            final_text = score_final or score_initial
            final_num = _to_float_or_none(final_text)
            pending = ("未发布" in final_text) or ("暂未发布" in final_text)

            retake_diff = (
                (not pending)
                and bool(score_initial and score_final and score_initial != score_final)
            )
            final_passed = (not pending) and (
                (final_num is not None and final_num >= 60.0)
                or (gpa is not None and gpa > 0.0)
                or (
                    bool(final_text)
                    and final_num is None
                    and not any(tok in final_text for tok in _FAILED_TOKENS)
                )
            )
            retake_passed = retake_diff and final_passed
            failed = (not pending) and (not retake_passed) and (
                (gpa is not None and gpa == 0.0)
                or (final_num is not None and final_num < 60.0)
                or any(tok in final_text for tok in _FAILED_TOKENS)
            )
            score_display = (
                f"{score_initial}→{score_final}" if retake_diff else final_text
            )

            items.append(
                {
                    "semester": semester_val,
                    "course_code": course_code,
                    "course_no": course_no,
                    "course_name": name,
                    "course_type": course_type,
                    "credits": credits,
                    "score": score_display,
                    "score_initial": score_initial,
                    "score_final": score_final,
                    "gpa": gpa,
                    "pending": pending,
                    "retake_passed": retake_passed,
                    "failed": failed,
                }
            )

    return {
        "items": items,
        "summary": _summarize_grades(items),
    }


def filter_grades_by_semester(parsed: dict[str, Any], raw_semester: str) -> dict[str, Any]:
    """Filter parsed grades to a specific semester and recompute summary."""
    sid = parse_semester(raw_semester)
    if not sid:
        return parsed
    try:
        num = int(sid)
    except ValueError:
        return parsed

    diff = num - _BASE_ID
    if diff % 20 != 0:
        return parsed
    steps = diff // 20
    abs_term = _BASE_START_YEAR * 2 + 1 + steps
    start_year = abs_term // 2
    term = (abs_term % 2) + 1
    year_span = f"{start_year}-{start_year + 1}"
    term_pattern = re.compile(rf"{re.escape(year_span)}\D*{term}(?!\d)")

    filtered = [
        item
        for item in parsed.get("items", [])
        if term_pattern.search(str(item.get("semester") or ""))
    ]
    return {
        **parsed,
        "items": filtered,
        "summary": _summarize_grades(filtered),
    }


def parse_grades_tables(tables: list[list[list[str]]]) -> dict[str, Any]:
    """Parse per-table grade rows (preserving independent headers per table)."""
    return _parse_grade_tables(tables)


def parse_grades_rows(rows: list[list[str]]) -> dict[str, Any]:
    """Parse extracted grade rows (e.g. from Playwright DOM evaluation)."""
    return _parse_grade_tables([rows]) if rows else _parse_grade_tables([])


def parse_grades_html(html: str) -> dict[str, Any]:
    """Parse EAMS grades HTML table and compute credit-weighted GPA summary."""
    return _parse_grade_tables(extract_html_tables(html))


def _is_category_row(first_cell: str) -> bool:
    return (
        bool(_CN_PREFIX_RE.match(first_cell))
        or any(first_cell.startswith(prefix) for prefix in _CN_NUMS)
        or "学分" in first_cell
        or "GPA" in first_cell.upper()
    )


def _classify_plan_course(
    row: list[str],
    score_raw: str,
    completion_flag: str,
) -> tuple[str, str]:
    if any("在读" in cell for cell in row):
        return "in_progress", "在读"

    cleaned_score = score_raw.strip()
    if not cleaned_score or cleaned_score == "--":
        if "是" in completion_flag and "否" not in completion_flag:
            return "passed", "已通过"
        return "uncompleted", "未修"

    score_num = _to_float_or_none(cleaned_score)
    if score_num is None:
        if cleaned_score in ("不及格", "差") or "不及格" in cleaned_score:
            return "retake", "重修"
        if "否" in row:
            return "grade_label", cleaned_score
        return "passed", cleaned_score

    if score_num < 60.0:
        return "retake", f"重修 ({cleaned_score})"
    return "passed", cleaned_score


_CALENDAR_TOKENS = frozenset(
    {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "日", "一", "二", "三", "四", "五", "六"}
)


def _is_calendar_row(row: list[str]) -> bool:
    non_empty = [cell for cell in row if cell]
    return bool(non_empty) and all(
        re.fullmatch(r"\d{1,2}", cell) or cell in _CALENDAR_TOKENS for cell in non_empty
    )


def _get_or_create_category(
    categories: list[dict[str, Any]],
    name: str,
) -> dict[str, Any]:
    for cat in categories:
        if cat["name"] == name:
            return cat
    category: dict[str, Any] = {
        "name": name,
        "cells": [],
        "required_credits": None,
        "completed_credits": None,
        "deficit_credits": None,
        "deficit_text": "",
        "has_deficit": False,
        "status": "normal",
        "pending_count": 0,
        "courses": [],
    }
    categories.append(category)
    return category


def _parse_plan_tables(tables: list[list[list[str]]]) -> dict[str, Any]:
    categories: list[dict[str, Any]] = []
    pending_courses: list[dict[str, Any]] = []
    raw_rows: list[list[str]] = []
    current_category: dict[str, Any] | None = None
    seen_course_keys: set[tuple[str, str, str]] = set()
    seen_category_names: set[str] = set()

    for table in tables:
        for raw_row in table:
            row = _clean_row(raw_row)
            if not row or not any(row):
                continue
            first = row[0]
            if _is_category_row(first):
                if first in seen_category_names and len(row) == 1:
                    continue
                seen_category_names.add(first)

                nums: list[float] = []
                deficit_text = ""
                for cell in row[1:]:
                    if "缺" in cell:
                        deficit_text = cell
                    else:
                        try:
                            nums.append(float(cell.replace(",", "")))
                        except ValueError:
                            continue

                required_credits = nums[0] if len(nums) >= 1 else None
                completed_credits = nums[1] if len(nums) >= 2 else None
                if required_credits is not None and completed_credits is not None:
                    deficit_credits: float | None = round(
                        max(0.0, required_credits - completed_credits), 2
                    )
                elif deficit_text:
                    deficit_credits = _to_float_or_none(deficit_text)
                else:
                    deficit_credits = None

                has_deficit = bool(deficit_text) or (
                    deficit_credits is not None and deficit_credits > 0
                )
                is_completed = (
                    (not has_deficit)
                    and (
                        (
                            required_credits is not None
                            and completed_credits is not None
                            and completed_credits >= required_credits
                        )
                        or any(tok in cell for cell in row for tok in ("已完成", "已修满"))
                    )
                )
                status = "deficit" if has_deficit else ("completed" if is_completed else "normal")

                category: dict[str, Any] = {
                    "name": first,
                    "cells": row[1:],
                    "required_credits": required_credits,
                    "completed_credits": completed_credits,
                    "deficit_credits": deficit_credits,
                    "deficit_text": deficit_text,
                    "has_deficit": has_deficit,
                    "status": status,
                    "pending_count": 0,
                    "courses": [],
                }
                categories.append(category)
                current_category = category
                raw_rows.append(row)
            elif re.match(r"^\d", first):
                if _is_calendar_row(row):
                    continue

                is_extra_plan = "计划外" in row
                # Real SHIEP EAMS 9-column 计划外 row:
                # [0] index | [1] course_code | [2] course_name | [3] course_type
                # [4] credits | [5] earned_credit | [6] score_raw | [7] passed | [8] "计划外"
                if (
                    len(row) >= 9
                    and _to_float_or_none(row[3]) is None
                    and _to_float_or_none(row[4]) is not None
                ):
                    course_code = row[1] or first
                    course_name = row[2]
                    credits = _to_float_or_none(row[4])
                    score_raw = row[6].strip()
                    completion_flag = " ".join(row[7:])
                elif len(row) >= 6:
                    # Standard SHIEP EAMS 8-column plan course row:
                    # [0] index | [1] course_code | [2] course_name | [3] credits
                    # [4] earned_credit placeholder (NOT score!) | [5] score_raw | [6+] status
                    course_code = row[1] or first
                    course_name = row[2]
                    credits = _to_float_or_none(row[3])
                    score_raw = row[5].strip()
                    completion_flag = " ".join(row[6:])
                else:
                    course_code = first
                    course_name = row[1] if len(row) > 1 else ""
                    credits = _to_float_or_none(row[2]) if len(row) > 2 else None
                    score_raw = ""
                    completion_flag = row[3] if len(row) > 3 else ""

                if not course_name or course_name.isdigit():
                    continue

                if is_extra_plan:
                    target_category = _get_or_create_category(categories, "计划外已修课程")
                else:
                    if current_category is None:
                        current_category = _get_or_create_category(categories, "其他课程")
                    target_category = current_category

                dedup_key = (target_category["name"], course_code, course_name)
                if dedup_key in seen_course_keys:
                    continue
                seen_course_keys.add(dedup_key)

                course_status, status_label = _classify_plan_course(
                    row=row,
                    score_raw=score_raw,
                    completion_flag=completion_flag,
                )
                course_obj = {
                    "course_code": course_code,
                    "course_name": course_name,
                    "credits": credits,
                    "score_raw": score_raw,
                    "status": course_status,
                    "status_label": status_label,
                    "category": target_category["name"],
                }
                target_category["courses"].append(course_obj)
                if course_status != "passed":
                    target_category["pending_count"] += 1
                    pending_courses.append(course_obj)
                raw_rows.append(row)

    return {
        "categories": categories,
        "pending_courses": pending_courses,
        "raw_rows": raw_rows,
        "total_categories": len(categories),
        "deficit_categories": sum(1 for c in categories if c["has_deficit"]),
        "completed_categories": sum(1 for c in categories if c["status"] == "completed"),
        "pending_count": len(pending_courses),
        "in_progress_count": sum(1 for c in pending_courses if c["status"] == "in_progress"),
        "retake_count": sum(1 for c in pending_courses if c["status"] == "retake"),
        "uncompleted_count": sum(1 for c in pending_courses if c["status"] == "uncompleted"),
    }


def parse_plan_rows(rows: list[list[str]]) -> dict[str, Any]:
    """Parse extracted study plan rows (e.g. from Playwright DOM evaluation)."""
    return _parse_plan_tables([rows]) if rows else _parse_plan_tables([])


def parse_plan_html(html: str) -> dict[str, Any]:
    """Parse EAMS study plan completion HTML table with category -> course hierarchy."""
    return _parse_plan_tables(extract_html_tables(html))


def _normalize_exam_date_time(date_text: str, time_text: str) -> tuple[str, str]:
    clean_date = date_text.strip()
    clean_time = time_text.strip()
    date_match = _DATE_RE.search(clean_date)
    if date_match and _TIME_SPAN_RE.search(clean_date) and not _TIME_SPAN_RE.search(clean_time):
        time_match = _TIME_SPAN_RE.search(clean_date)
        if time_match:
            clean_time = time_match.group(0)
            clean_date = date_match.group(0)
    return clean_date, clean_time


def _build_exam_col_map(row: list[str]) -> dict[str, int]:
    col_map: dict[str, int] = {}
    for idx, h in enumerate(row):
        if "序号" in h:
            col_map.setdefault("course_no", idx)
        elif "课程名称" in h or "课程名" in h:
            col_map.setdefault("course_name", idx)
        elif "考试类型" in h:
            col_map.setdefault("exam_type", idx)
        elif "日期" in h:
            col_map.setdefault("exam_date", idx)
        elif "考试安排" in h or "时间" in h:
            col_map.setdefault("exam_time", idx)
        elif "教室" in h or "地点" in h or "考场" in h:
            col_map.setdefault("room", idx)
        elif "座位" in h:
            col_map.setdefault("seat", idx)
        elif "考试情况" in h or "其它说明" in h or "状态" in h or "备注" in h:
            col_map.setdefault("status", idx)
    if "course_name" not in col_map or not any(
        k in col_map for k in ("exam_type", "exam_date", "exam_time", "room")
    ):
        return {}
    return col_map


def _parse_exam_tables(tables: list[list[list[str]]]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    seen_rows: set[tuple[str, ...]] = set()

    for table in tables:
        col_map: dict[str, int] | None = None
        skip_table = False
        for raw_row in table:
            row = _clean_row(raw_row)
            if len(row) < 4 or not any(row) or _is_calendar_row(row):
                continue
            joined = " ".join(row)
            if any(tok in joined for tok in _EMPTY_MARKERS):
                continue
            if _is_exam_header_row(row):
                mapped = _build_exam_col_map(row)
                if mapped:
                    col_map = mapped
                    skip_table = False
                elif col_map is None:
                    skip_table = True
                continue
            if skip_table:
                continue
            if row[0] in ("课程序号", "序号") or "课程名称" in row:
                continue

            row_key = tuple(row)
            if row_key in seen_rows:
                continue

            if col_map:

                def _get(
                    key: str,
                    _row: list[str] = row,
                    _map: dict[str, int] = col_map,
                ) -> str:
                    pos = _map.get(key)
                    if pos is not None and pos < len(_row):
                        return _row[pos]
                    return ""

                name = _get("course_name")
                if not name:
                    continue
                if len(row) == 4 and _DATE_RE.search(row[3]) is None:
                    seen_rows.add(row_key)
                    items.append(
                        {
                            "course_no": _get("course_no"),
                            "course_name": name,
                            "exam_type": _get("exam_type"),
                            "exam_date": "",
                            "exam_time": "",
                            "room": "",
                            "seat": "",
                            "status": row[3],
                        }
                    )
                    continue

                exam_date, exam_time = _normalize_exam_date_time(
                    _get("exam_date"),
                    _get("exam_time"),
                )
                seen_rows.add(row_key)
                items.append(
                    {
                        "course_no": _get("course_no"),
                        "course_name": name,
                        "exam_type": _get("exam_type"),
                        "exam_date": exam_date,
                        "exam_time": exam_time,
                        "room": _get("room"),
                        "seat": _get("seat"),
                        "status": _get("status"),
                    }
                )
            else:
                if len(row) < 5:
                    continue
                exam_date, exam_time = _normalize_exam_date_time(
                    row[3],
                    row[4] if len(row) > 4 else "",
                )
                seen_rows.add(row_key)
                items.append(
                    {
                        "course_no": row[0],
                        "course_name": row[1],
                        "exam_type": row[2],
                        "exam_date": exam_date,
                        "exam_time": exam_time,
                        "room": row[5] if len(row) > 5 else "",
                        "seat": row[6] if len(row) > 6 else "",
                        "status": row[7] if len(row) > 7 else "",
                    }
                )

    items.sort(
        key=lambda item: (
            0 if item["exam_date"] else 1,
            item["exam_date"],
            item["exam_time"],
            item["course_no"],
        )
    )
    return {"items": items, "total": len(items)}


def parse_exams_tables(tables: list[list[list[str]]]) -> dict[str, Any]:
    """Parse per-table exam rows (preserving independent headers per table)."""
    return _parse_exam_tables(tables)


def parse_exams_rows(rows: list[list[str]]) -> dict[str, Any]:
    """Parse extracted exam rows (e.g. from Playwright DOM evaluation)."""
    return _parse_exam_tables([rows]) if rows else _parse_exam_tables([])


def parse_exams_html(html: str) -> dict[str, Any]:
    """Parse EAMS exam schedule HTML table."""
    return _parse_exam_tables(extract_html_tables(html))


def _ics_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def build_exams_ics(exams: list[dict[str, Any]]) -> str:
    """Build RFC 5545 .ics calendar file for exams with parseable date and time."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//SUEP Online//Exam Calendar//ZH",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:上海电力大学期末考试",
        "X-WR-TIMEZONE:Asia/Shanghai",
    ]

    for idx, exam in enumerate(exams, start=1):
        date_text = str(exam.get("exam_date") or "")
        time_text = str(exam.get("exam_time") or "")
        date_match = _DATE_RE.search(date_text) or _DATE_RE.search(time_text)
        time_match = _TIME_SPAN_RE.search(time_text) or _TIME_SPAN_RE.search(date_text)
        if not date_match or not time_match:
            continue

        ymd = f"{date_match.group(1)}{date_match.group(2)}{date_match.group(3)}"
        sh, sm, eh, em = (
            int(time_match.group(1)),
            int(time_match.group(2)),
            int(time_match.group(3)),
            int(time_match.group(4)),
        )
        dt_start = f"{ymd}T{sh:02d}{sm:02d}00"
        dt_end = f"{ymd}T{eh:02d}{em:02d}00"
        summary = _ics_escape(f"考试：{exam.get('course_name', '未命名课程')}")
        location = _ics_escape(str(exam.get("room") or ""))
        desc_parts = []
        if exam.get("exam_type"):
            desc_parts.append(f"类型：{exam['exam_type']}")
        if exam.get("seat"):
            desc_parts.append(f"座位号：{exam['seat']}")
        if exam.get("course_no"):
            desc_parts.append(f"课序号：{exam['course_no']}")
        description = _ics_escape(" | ".join(desc_parts))

        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:suep-exam-{ymd}-{idx}@suep-online.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART;TZID=Asia/Shanghai:{dt_start}",
                f"DTEND;TZID=Asia/Shanghai:{dt_end}",
                f"SUMMARY:{summary}",
                f"LOCATION:{location}",
                f"DESCRIPTION:{description}",
                "END:VEVENT",
            ]
        )

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
