import socket
import threading
import time

import uvicorn
from fastapi import FastAPI

from app.modules.academic.parser import (
    build_exams_ics,
    filter_grades_by_semester,
    parse_exams_html,
    parse_exams_tables,
    parse_grades_html,
    parse_grades_rows,
    parse_grades_tables,
    parse_plan_html,
    parse_plan_rows,
    parse_semester,
    semester_hint,
)
from app.modules.academic.service import AcademicService
from app.modules.course_selector.mock_eams import mock_eams_router, mock_eams_state


def test_semester_conversion() -> None:
    # Academic-year format
    assert parse_semester("2025-2026-2") == "404"
    assert parse_semester("2026-2027-1") == "424"
    assert parse_semester("2025-2026-1") == "384"
    assert parse_semester("2024-2025-2") == "364"
    assert parse_semester("2025-2026 第2学期") == "404"
    assert parse_semester("2025-2026学年 第2学期") == "404"
    # Legacy half-year format
    assert parse_semester("26-1") == "404"
    assert parse_semester("26-2") == "424"
    assert parse_semester("2026-1") == "404"
    assert parse_semester("2027-1") == "444"
    # Passthrough / empty
    assert parse_semester("404") == "404"
    assert parse_semester("") == ""
    # Inverse hints
    assert semester_hint("404") == "2025-2026学年 第2学期（ID=404）"
    assert semester_hint("424") == "2026-2027学年 第1学期（ID=424）"
    assert semester_hint("384") == "2025-2026学年 第1学期（ID=384）"
    assert semester_hint("364") == "2024-2025学年 第2学期（ID=364）"


def test_parse_grades_9col_retake_and_failed() -> None:
    grades_html = """
    <table>
      <tr><th>学年学期</th><th>课程代码</th><th>课程序号</th><th>课程名称</th><th>课程类别</th><th>学分</th><th>总评成绩</th><th>最终成绩</th><th>绩点</th></tr>
      <tr><td>2025-2026 第2学期</td><td>CS101</td><td>CS101.01</td><td>程序设计</td><td>必修</td><td>4.0</td><td>90</td><td>90</td><td>4.0</td></tr>
      <tr><td>2025-2026 第2学期</td><td>EE104</td><td>EE104.02</td><td>电路原理</td><td>必修</td><td>3.0</td><td>48</td><td>60</td><td>1.0</td></tr>
      <tr><td>2025-2026 第2学期</td><td>MA101</td><td>MA101.01</td><td>高等数学</td><td>必修</td><td>2.0</td><td>52</td><td>52</td><td>0</td></tr>
    </table>
    """
    grades = parse_grades_html(grades_html)
    assert grades["summary"]["total_courses"] == 3
    assert grades["summary"]["total_credits"] == 9.0
    assert grades["summary"]["failed_count"] == 1
    assert grades["summary"]["retake_count"] == 1
    assert grades["summary"]["weighted_gpa"] == round(
        (4.0 * 4.0 + 3.0 * 1.0 + 2.0 * 0.0) / 9.0, 3
    )

    retake_item = grades["items"][1]
    assert retake_item["score"] == "48→60"
    assert retake_item["score_initial"] == "48"
    assert retake_item["score_final"] == "60"
    assert retake_item["retake_passed"] is True
    assert retake_item["failed"] is False

    # Positional 9-column Playwright rows without header
    row_grades = parse_grades_rows(
        [
            ["2025-2026 第2学期", "EE104", "EE104.02", "电路原理", "必修", "3.0", "45", "60", "1.0"],
        ]
    )
    assert row_grades["summary"]["total_courses"] == 1
    assert row_grades["items"][0]["retake_passed"] is True
    assert row_grades["items"][0]["score"] == "45→60"


def test_parse_plan_hierarchy_7col_shiep() -> None:
    plan_html = """
    <table>
      <tr><th>序号</th><th>课程代码</th><th>课程名称</th><th>学分</th><th>已获学分</th><th>成绩</th><th>是否完成</th></tr>
      <tr><td>（一）通识必修课程</td><td>42.0</td><td>38.0</td><td>缺4.0学分</td></tr>
      <tr><td>1</td><td>MA101</td><td>高等数学(上)</td><td>5.0</td><td>5.0</td><td>86</td><td>是</td></tr>
      <tr><td>2</td><td>MA102</td><td>线性代数</td><td>2.5</td><td>0.0</td><td>54</td><td>否</td></tr>
      <tr><td>（二）专业核心课程</td><td>56.0</td><td>44.0</td><td>缺12.0学分</td></tr>
      <tr><td>3</td><td>CS305</td><td>操作系统原理</td><td>3.0</td><td>0.0</td><td>在读</td><td>否</td></tr>
      <tr><td>4</td><td>CS401</td><td>编译原理</td><td>3.0</td><td>0.0</td><td>--</td><td>否</td></tr>
      <tr><td>（三）通识选修课程</td><td>10.0</td><td>10.0</td><td>已完成</td></tr>
      <tr><td>5</td><td>GE108</td><td>科技伦理</td><td>2.0</td><td>2.0</td><td>88</td><td>是</td></tr>
    </table>
    """
    plan = parse_plan_html(plan_html)
    assert plan["total_categories"] == 3
    assert plan["deficit_categories"] == 2
    assert plan["completed_categories"] == 1
    assert plan["pending_count"] == 3
    assert plan["in_progress_count"] == 1
    assert plan["retake_count"] == 1
    assert plan["uncompleted_count"] == 1

    cat1 = plan["categories"][0]
    assert cat1["name"] == "（一）通识必修课程"
    assert cat1["has_deficit"] is True
    assert cat1["status"] == "deficit"
    assert len(cat1["courses"]) == 2
    assert cat1["courses"][0]["course_name"] == "高等数学(上)"
    assert cat1["courses"][0]["credits"] == 5.0
    assert cat1["courses"][0]["status"] == "passed"
    assert cat1["courses"][1]["course_name"] == "线性代数"
    assert cat1["courses"][1]["credits"] == 2.5
    assert cat1["courses"][1]["score_raw"] == "54"
    assert cat1["courses"][1]["status"] == "retake"

    cat2 = plan["categories"][1]
    assert [c["status"] for c in cat2["courses"]] == ["in_progress", "uncompleted"]

    # Ensure cells[4] earned-credit placeholder ("0.0") is NEVER mistaken for score!
    rows_plan = parse_plan_rows(
        [
            ["（一）专业必修", "10.0", "5.0", "缺5.0学分"],
            ["1", "CS499", "毕业设计", "4.0", "0.0", "--", "否"],
            ["2", "CS399", "软件工程", "2.0", "2.0", "60", "是"],
            ["3", "CS299", "离散数学", "3.0", "0.0", "59", "否"],
        ]
    )
    assert [c["status"] for c in rows_plan["categories"][0]["courses"]] == [
        "uncompleted",
        "passed",
        "retake",
    ]
    assert rows_plan["categories"][0]["courses"][0]["score_raw"] == "--"


def test_parse_multitable_grades_and_semester_filter() -> None:
    tables = [
        # Table 1: GPA summary table (no course_name -> must be skipped!)
        [
            ["学年", "学期", "门数", "总学分", "平均绩点"],
            ["2025-2026", "2", "3", "9.0", "2.5"],
        ],
        # Table 2: Real-style 11-column EAMS grades table with sub-score columns
        [
            [
                "学年学期",
                "课程代码",
                "课程序号",
                "课程名称",
                "课程类别",
                "学分",
                "平时成绩",
                "期末成绩",
                "总评成绩",
                "补考成绩",
                "最终",
                "绩点",
            ],
            [
                "2025-2026 2",
                "CS201",
                "CS201.01",
                "数据结构",
                "专业必修",
                "4.0",
                "85",
                "91",
                "89",
                "--",
                "89",
                "3.9",
            ],
            [
                "2025-2026 2",
                "EE104",
                "EE104.02",
                "电路原理",
                "专业必修",
                "3.0",
                "40",
                "45",
                "44",
                "62",
                "60",
                "1.0",
            ],
            [
                "2025-2026 2",
                "MA102",
                "MA102.01",
                "线性代数",
                "通识必修",
                "2.0",
                "50",
                "52",
                "51",
                "--",
                "51",
                "0",
            ],
            [
                "2026-2027 第1学期",
                "CS305",
                "CS305.01",
                "操作系统",
                "专业核心",
                "3.0",
                "88",
                "90",
                "89",
                "--",
                "--",
                "3.8",
            ],
        ],
        # Table 3: Duplicate failed-courses table -> must be deduplicated
        [
            ["学年学期", "课程代码", "课程序号", "课程名称", "课程类别", "学分", "最终成绩", "绩点"],
            ["2025-2026 2", "MA102", "MA102.01", "线性代数", "通识必修", "2.0", "51", "0"],
        ],
    ]

    parsed = parse_grades_tables(tables)
    assert parsed["summary"]["total_courses"] == 4
    assert parsed["summary"]["failed_count"] == 1
    assert parsed["summary"]["retake_count"] == 1

    ds, circuit, la, os_course = parsed["items"]
    assert ds["score"] == "89"
    assert ds["failed"] is False
    assert circuit["score"] == "44→60"
    assert circuit["retake_passed"] is True
    assert circuit["failed"] is False
    assert la["score"] == "51"
    assert la["failed"] is True
    # "--" in 最终 should fall back to 总评 ("89")
    assert os_course["score"] == "89"
    assert os_course["failed"] is False

    # Filter historyCourseGrade down to 2025-2026-2
    filtered = filter_grades_by_semester(parsed, "2025-2026-2")
    assert filtered["summary"]["total_courses"] == 3
    assert filtered["summary"]["total_credits"] == 9.0
    assert filtered["summary"]["failed_count"] == 1
    assert filtered["summary"]["retake_count"] == 1
    assert filtered["summary"]["weighted_gpa"] == round(
        (4.0 * 3.9 + 3.0 * 1.0 + 2.0 * 0.0) / 9.0, 3
    )


def test_real_shiep_dom_edge_cases() -> None:
    # 1. Grades: "数学分析(1)" + "学科基础课程(专业基础课必修)" contains "课程" and "学分",
    #    must NEVER be mistaken for a header row; "未发布" must NOT be flagged failed!
    grade_tables = [
        [
            [
                "学年学期",
                "课程代码",
                "课程序号",
                "课程名称",
                "课程类别",
                "学分",
                "正考总评成绩",
                "最终",
                "绩点",
                "比对类型",
            ],
            [
                "2025-2026 1",
                "2812001",
                "2812001.01",
                "数学分析(1)",
                "学科基础课程(专业基础课必修)",
                "6",
                "86",
                "86",
                "3.7",
                "",
            ],
            [
                "2025-2026 2",
                "2812068",
                "2812068.01",
                "数学分析(2)",
                "学科基础课程(专业基础课必修)",
                "6",
                "77",
                "77",
                "2.7",
                "",
            ],
            [
                "2026-2027 1",
                "2900232",
                "2900232.01",
                "中日文化交流史",
                "通识选修课程",
                "2",
                "",
                "未发布",
                "未发布",
                "",
            ],
        ]
    ]
    grades = parse_grades_tables(grade_tables)
    assert grades["summary"]["total_courses"] == 3
    assert grades["summary"]["failed_count"] == 0
    assert grades["items"][2]["pending"] is True
    assert grades["items"][2]["failed"] is False

    # 2. Exams: Table 0 calendar & Table 2 course list skipped;
    #    Table 1 has 4-cell colspan notes and 8-cell scheduled exams using "考试安排".
    exam_tables = [
        [
            ["2025-2026", "2026-2027", "", ""],
            ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
            ["29", "30", "1", "2", "3", "4", "5"],
        ],
        [
            ["课程序号", "课程名称", "考试类型", "考试日期", "考试安排", "考试地点", "考试情况", "其它说明"],
            ["2700224.01", "电力经济管理导论", "期末考试", "具体安排请咨询任课教师。"],
            [
                "2800022.61",
                "大学物理B(2)",
                "期末考试",
                "2027-01-04",
                "13:00~15:00",
                "(临港)三教106",
                "正常",
                "",
            ],
            [
                "2505003.01",
                "数据结构",
                "期末考试",
                "2027-01-06",
                "13:00~15:00",
                "(临港)二教110",
                "正常",
                "",
            ],
        ],
        [
            ["课程序号", "课程名称", "课程类别", "开课院系", "学分"],
            ["2505003.01", "数据结构", "学科基础课程", "人工智能学部", "5"],
        ],
    ]
    exams = parse_exams_tables(exam_tables)
    assert exams["total"] == 3
    assert exams["items"][0]["course_name"] == "大学物理B(2)"
    assert exams["items"][0]["exam_date"] == "2027-01-04"
    assert exams["items"][0]["exam_time"] == "13:00~15:00"
    assert exams["items"][0]["status"] == "正常"
    assert exams["items"][2]["course_name"] == "电力经济管理导论"
    assert exams["items"][2]["exam_date"] == ""
    assert exams["items"][2]["status"] == "具体安排请咨询任课教师。"

    ics = build_exams_ics(exams["items"])
    assert ics.count("BEGIN:VEVENT") == 2
    assert "DTSTART;TZID=Asia/Shanghai:20270104T130000" in ics

    # 3. Study Plan: 9-col 计划外 shifted columns + 7-col calendar week rows filtered out
    plan_rows = [
        ["十二 任意选修类", "2", "0", "", "缺2分", ""],
        ["1", "2812003", "高等代数(1)", "学科基础课(必修)", "4", "4", "94", "是", "计划外"],
        ["2", "2500144", "人工智能基础", "通识必修课程", "0", "0", "90", "是", "计划外"],
        ["29", "30", "1", "2", "3", "4", "5"],
        ["6", "7", "8", "9", "10", "11", "12"],
    ]
    plan = parse_plan_rows(plan_rows)
    assert plan["retake_count"] == 0
    assert plan["pending_count"] == 0
    assert plan["total_categories"] == 2
    extra = plan["categories"][1]
    assert extra["name"] == "计划外已修课程"
    assert len(extra["courses"]) == 2
    assert extra["courses"][0]["credits"] == 4.0
    assert extra["courses"][0]["score_raw"] == "94"
    assert extra["courses"][0]["status"] == "passed"


def test_parse_exams_and_ics() -> None:
    exams_html = """
    <table>
      <tr><th>课程序号</th><th>课程名称</th><th>考试类型</th><th>考试日期</th><th>考试时间</th><th>考试地点</th><th>座位号</th><th>状态</th></tr>
      <tr><td>CS305.01</td><td>操作系统原理</td><td>期末考试</td><td>2027-01-08</td><td>09:00-11:00</td><td>(临港)一教203</td><td>18</td><td>正常</td></tr>
      <tr><td>CS310.01</td><td>数据库原理</td><td>期末考试</td><td>2027-01-11 14:00-16:00</td><td></td><td>(临港)二教307</td><td>42</td><td>正常</td></tr>
    </table>
    """
    exams = parse_exams_html(exams_html)
    assert exams["total"] == 2
    assert exams["items"][1]["exam_date"] == "2027-01-11"
    assert exams["items"][1]["exam_time"] == "14:00-16:00"

    ics = build_exams_ics(exams["items"])
    assert "BEGIN:VCALENDAR" in ics
    assert "BEGIN:VEVENT" in ics
    assert "DTSTART;TZID=Asia/Shanghai:20270108T090000" in ics
    assert "DTSTART;TZID=Asia/Shanghai:20270111T140000" in ics
    assert "操作系统原理" in ics


async def test_academic_service_against_mock_eams() -> None:
    mock_eams_state.reset()
    mock_app = FastAPI()
    mock_app.include_router(mock_eams_router)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    config = uvicorn.Config(mock_app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 5.0
    while not server.started and time.time() < deadline:
        await __import__("asyncio").sleep(0.05)

    try:
        base_url = f"http://127.0.0.1:{port}/api/mock/eams"
        cookies = {"JSESSIONID": "MOCK_ACADEMIC"}
        service = AcademicService()

        all_grades = await service.fetch_grades(base_url, cookies)
        assert all_grades["summary"]["total_courses"] == 6
        assert all_grades["summary"]["failed_count"] == 1
        assert all_grades["summary"]["retake_count"] == 1

        sem_grades = await service.fetch_grades(base_url, cookies, semester="2025-2026-2")
        assert sem_grades["summary"]["total_courses"] == 3
        assert sem_grades["semester_id"] == "404"
        assert sem_grades["semester_hint"] == "2025-2026学年 第2学期（ID=404）"

        plan = await service.fetch_plan(base_url, cookies)
        assert plan["total_categories"] == 3
        assert plan["deficit_categories"] == 2
        assert plan["pending_count"] == 4

        exams = await service.fetch_exams(base_url, cookies)
        assert exams["total"] == 3
    finally:
        server.should_exit = True
        thread.join(timeout=3.0)
        mock_eams_state.reset()
