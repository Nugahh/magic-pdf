"""Terminal review loop: show candidates, pick ids, type new values.

The HTML contact sheet is the visual surface; this is the control surface.
Selection is by stable id, so it matches the ids in the HTML exactly.
"""

from __future__ import annotations

import re
from typing import List, Optional

import questionary
from rich.console import Console
from rich.table import Table

from .models import Candidate, EditPlan

_VALUE_RE = re.compile(r"^\d+(?:[.,/\-]\d+)*$")


def value_is_valid(value: str) -> bool:
    return bool(_VALUE_RE.match(value.strip()))


def render_table(plan: EditPlan, console: Optional[Console] = None) -> None:
    console = console or Console()
    table = Table(title="Detected numbers", show_lines=False)
    table.add_column("#", justify="right", style="bold")
    table.add_column("page", justify="right")
    table.add_column("route")
    table.add_column("conf", justify="right")
    table.add_column("value")
    for c in plan.candidates:
        style = "yellow" if c.confidence < 0.75 else None
        table.add_row(
            str(c.id), str(c.page + 1), c.route.value, f"{c.confidence:.2f}", c.text,
            style=style,
        )
    console.print(table)


def interactive_review(plan: EditPlan, console: Optional[Console] = None) -> List[Candidate]:
    """Let the user select candidates and enter new values. Mutates the plan."""
    console = console or Console()
    render_table(plan, console)
    if not len(plan):
        console.print("[yellow]No numbers detected.[/]")
        return []

    choices = [
        questionary.Choice(title=f"#{c.id}  p{c.page + 1}  {c.route.value}  '{c.text}'", value=c.id)
        for c in plan.candidates
    ]
    selected_ids = questionary.checkbox("Select numbers to change:", choices=choices).ask()
    if not selected_ids:
        return []

    edited: List[Candidate] = []
    for cid in selected_ids:
        cand = plan.get(cid)
        new = questionary.text(
            f"#{cid} new value for '{cand.text}':",
            validate=lambda v: value_is_valid(v) or "digits and . , / - only",
        ).ask()
        if new is None:
            continue
        cand.set_new_value(new.strip())
        edited.append(cand)

    if not edited:
        return []
    for c in edited:
        console.print(f"  #{c.id}: [red]{c.text}[/] → [green]{c.new_value}[/]")
    if not questionary.confirm(f"Apply {len(edited)} edit(s)?").ask():
        for c in edited:
            c.new_value = None
        return []
    return edited
