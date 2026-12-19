from enum import IntEnum
from collections.abc import Collection


class PermissionLevel(IntEnum):
    READ = 1
    ORGANIZE = 2
    EXECUTE = 3
    SENSITIVE = 4


def permission_allows_automatic_run(
    level: int, tool_name: str, allowlist: Collection[str]
) -> bool:
    if level in (PermissionLevel.READ, PermissionLevel.ORGANIZE):
        return True
    if level == PermissionLevel.EXECUTE:
        return tool_name in allowlist
    return False
