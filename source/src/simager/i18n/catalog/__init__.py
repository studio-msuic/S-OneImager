"""English catalog, split by area so the parts can be maintained separately."""
from __future__ import annotations


def parts() -> list[tuple[str, dict[str, str]]]:
    from . import (core, device, engine_device, gui_main, gui_tabs, gui_widgets, jobs_logical_convert,
                   jobs_memory_rescue, passthrough, restore, review_1219, review_1220)
    return [(m.__name__.rsplit(".", 1)[-1], m.EN) for m in
            (core, gui_main, gui_tabs, gui_widgets, jobs_memory_rescue, jobs_logical_convert, engine_device, device,
             restore, passthrough, review_1219, review_1220)]


def merged() -> dict[str, str]:
    out: dict[str, str] = {}
    for _, en in parts():
        out.update(en)
    return out
