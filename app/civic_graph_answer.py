"""Format free answers from validated graph evidence without calling a model."""

import calendar
from datetime import date


def _occurrence_line(occurrence, *, show_sources):
    day = date.fromisoformat(occurrence["meeting_date"])
    details = []
    if show_sources:
        details.append("saved agenda item")
        if len(occurrence["citation_ids"]) > 2:
            details.append("dated agenda evidence")
    if stage := occurrence["agenda_stage"]:
        details.append(stage)
    if number := occurrence["agenda_number"]:
        details.append("item " + number)
    footnote = f" ({', '.join(details)})" if details else ""
    return f"• {calendar.month_name[day.month]} {day.day}, {day.year}{footnote}"


def compose(packet, occurrences, *, show_sources):
    """Describe the requested ordinance's selected saved links and their limits."""
    file_number = packet["file_number"]
    lead = (
        f"These saved sources link to ordinance {file_number}."
        if show_sources
        else f"The saved agendas list ordinance {file_number} at these meetings."
    )
    lines = [_occurrence_line(row, show_sources=show_sources) for row in occurrences]
    note = "Coverage is partial. Agenda listings do not establish a vote or passage."
    if packet["truncated"]:
        note = "This answer shows a limited set of matches. " + note
    return "\n".join([lead, *lines, note])
