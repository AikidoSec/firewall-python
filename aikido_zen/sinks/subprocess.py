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
    arguments = [os.fsdecode(argument) for argument in shell_arguments]
    has_c_option = False
    for previous, argument in zip(arguments, arguments[1:]):
        if argument.startswith("-") and previous not in ("-", "--"):
            if "c" in argument and not argument.startswith("--"):
                has_c_option = True
        # In -o pipefail, pipefail is the value of -o and not the command.
        elif not previous.endswith(("o", "O")):
            return argument if has_c_option else None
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
