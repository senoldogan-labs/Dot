"""Random cron fields cannot define a stable schedule. Calendar names such as MAR and FRI can."""

from dotagent.core.errors import ToolInputError


def has_random_field(cron: str) -> bool:
    """A random cron field starts with R (alone, with a range or a step). MAR and FRI are ordinary names."""
    return any(field.lower().startswith("r") for field in cron.split())


def reject_random_cron(cron: str | None) -> None:
    if cron is not None and has_random_field(cron):
        raise ToolInputError("use a fixed cron expression instead of a random R field", {"cron": cron})
