# Plugins and recipes

## Install a plugin

```sh
./deck plugin install examples/health
./deck plugin list
./deck plugin enable health
./deck plugin run health report
```

The example works on PowerShell using `.\deck.ps1` and on Linux or WSL
using `./deck`. Installation accepts a directory or ZIP whose top level
contains `plugin.toml` and the entry point. It copies the plugin into the
controller's user configuration, disabled until explicitly enabled.
Use `plugin disable ID` to prevent runs and `plugin remove ID` to delete
the installed copy. Installation and listing do not execute plugin code.

## Plugin API v1

```toml
id = "health"
api = 1
entry = "main.py"

[commands]
report = "Print Deck status and installed Steam apps."
```

IDs and command names are lowercase ASCII letters, digits and hyphens.
The entry is a relative Python file inside the package. It runs locally with
the current Python interpreter and the installed plugin directory as its
working directory. The first script argument is the selected command, and
the remaining arguments are forwarded as given. Plugin stdout, stderr and
exit status are passed through. There are no automatic hooks.

`DECK_BRIDGE_PROFILE` contains the selected profile name and
`DECK_BRIDGE_CLI` the absolute path to the Python launcher. An explicit address override is available
as `DECK_BRIDGE_IP`. Invoke built-in
commands with an argument list beginning with
`[sys.executable, os.environ["DECK_BRIDGE_CLI"], "--profile", os.environ["DECK_BRIDGE_PROFILE"]]`.
Plugins run with the controller user's access and have no process sandbox.
Review their code and dependencies before enabling them. They receive no
administrator API. If they modify files directly, record and handle their
effects separately from the bridge's transfer journal.

## Compose a recipe

Place this in the selected `profile.toml`.

```toml
[recipes.check]
steps = [["doctor"], ["games"], ["plugin", "run", "health", "report"]]
```

`deck recipe run check` previews the argument lists.
`deck recipe run check --apply` runs the steps in order, stopping on the
first failure. Recipes accept regular Deck commands and explicit plugin runs.
They cannot install or enable plugins, run nested recipes, or interpolate
shell expressions. A raw `exec` step still requires `allow_exec = true`.
