from cf.model import SpendReport


def format_spend_lines(report: SpendReport, task_ids: list[str]) -> list[str]:
    lines = [f"today ({report.time_zone}): ${report.day_usd:.2f}"]
    lines += [f"  {task_id}  ${report.task_usd[task_id]:.2f}" for task_id in task_ids]
    if report.unknown_models:
        models = ", ".join(report.unknown_models)
        lines.append(f"unpriced models counted at the dearest known price: {models}")
    return lines
