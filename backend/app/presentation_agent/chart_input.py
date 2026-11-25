import re

from pydantic import ValidationError

from app.presentation_agent.models import Message, Outline, PresentationDocument
from app.presentation_agent.template_types import ChartData


CHART = re.compile(r"第\s*(\d{1,2})\s*页\s*(?:图表(?:数据)?|数据)\s*[:：]\s*([^\r\n。！？]+)")
PAIR = re.compile(r"\s*([^=:：]{1,20}?)\s*[=:：]\s*([+\-−]?\d{1,13}(?:\.\d{1,6})?)\s*(%|％)?\s*")


def charts_from_history(history: list[Message], last_page: int) -> dict[int, ChartData]:
    charts: dict[int, ChartData] = {}
    for message in history:
        if message.role != "user":
            continue
        for match in CHART.finditer(message.content):
            page = int(match[1])
            if not 3 <= page <= last_page:
                continue
            pairs = [PAIR.fullmatch(value) for value in re.split(r"[,，、;；]", match[2])]
            if not all(pairs) or len({bool(pair[3]) for pair in pairs}) != 1:
                continue
            try:
                charts[page] = ChartData(
                    labels=[pair[1] for pair in pairs],
                    values=[float(pair[2].replace("−", "-")) for pair in pairs],
                    unit="%" if pairs[0][3] else "",
                )
            except ValidationError:
                continue
    return charts


def preserve_charts(previous: PresentationDocument | None, outline: Outline) -> dict[int, ChartData]:
    if previous is None or not previous.charts:
        return {}
    old_topics = [(section.title, topic) for section in previous.outline.sections for topic in section.topics]
    new_topics = [(section.title, topic) for section in outline.sections for topic in section.topics]
    carried = {}
    for page, chart in previous.charts.items():
        old = old_topics[page - 3]
        matches = [index + 3 for index, topic in enumerate(new_topics) if old == topic]
        if not matches:
            matches = [index + 3 for index, (_, topic) in enumerate(new_topics) if old[1] == topic]
        if page in matches:
            carried[page] = chart
        elif len(matches) == 1 and old_topics.count(old) == 1:
            carried[matches[0]] = chart
    return carried


def describe_chart(chart: ChartData) -> list[str]:
    def value_at(index: int) -> str:
        value = f"{chart.values[index]:,.6f}".rstrip("0").rstrip(".")
        return value + chart.unit

    low = min(range(len(chart.values)), key=chart.values.__getitem__)
    high = max(range(len(chart.values)), key=chart.values.__getitem__)
    if chart.values[low] == chart.values[high]:
        return [f"共 {len(chart.labels)} 组数据。", f"各组数值一致，均为 {value_at(low)}。"]
    return [f"「{chart.labels[high]}」最高，为 {value_at(high)}。", f"「{chart.labels[low]}」最低，为 {value_at(low)}。"]
