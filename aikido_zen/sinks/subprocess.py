"""
Sink module for `subprocess`
"""

import os
from collections.abc import Iterable

import aikido_zen.vulnerabilities as vulns
from aikido_zen.helpers.get_argument import get_argument
from aikido_zen.helpers.register_call import register_call
from aikido_zen.sinks import on_import, patch_function, before


def try_join_iterable(iterable):
    if not isinstance(iterable, Iterable):
        return None
    return " ".join(os.fsdecode(part) for part in iterable)


def shell_command(shell_arguments):
    """Returns the command string that a shell started by name runs with -c"""
    if not isinstance(shell_arguments, (list, tuple)) or len(shell_arguments) < 3:
        return None
    if os.path.basename(os.fsdecode(shell_arguments[0])) not in ("sh", "bash", "zsh"):
        return None
    # The shell runs only the argument after -c as code. Later ones become $0, $1, ...
    for option, command in zip(shell_arguments[1:], shell_arguments[2:]):
        option = os.fsdecode(option)
        if option.startswith("-") and not option.startswith("--") and "c" in option:
            return os.fsdecode(command)
    return None


@before
def _subprocess_init(func, instance, args, kwargs):
    shell_arguments = get_argument(args, kwargs, 0, "args")
    shell_enabled = get_argument(args, kwargs, 8, "shell")
    if not shell_enabled:
        command = shell_command(shell_arguments)
    elif isinstance(shell_arguments, (str, bytes)):
        command = os.fsdecode(shell_arguments)
    else:
        command = try_join_iterable(shell_arguments)
    if not command:
        return

    op = "subprocess.Popen"
    register_call(op, "exec_op")

    vulns.run_vulnerability_scan(
        kind="shell_injection",
        op=op,
        args=(command,),
    )


@on_import("subprocess")
def patch(m):
    """
    patching subprocess module
    - patches Popen.__init__ constructor
    - does not patch: check_output, check_call, call, and run (call Popen class)
    """
    patch_function(m, "Popen.__init__", _subprocess_init)
