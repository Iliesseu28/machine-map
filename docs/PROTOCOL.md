# Protocol

What goes between the program and the page. Useful to write a connector, another page, or a program for a system that is not covered. One rule: a missing field means "nothing to say".

## Addresses

| Address | Answer |
|---|---|
| `/` | the page, one single file |
| `/health` | `{"ok", "pieces", "sources", "coverage"}`: is everything read, and since when |
| `/flux` | the live channel (server-sent events) |
| `/api/state` | everything at once, the same as the `state` event |
| `/api/run?key=ID` | the past of a piece: 30 days of runs for a task, 7 days by the hour for the rest |
| `/api/night?n=0` | one night, `n` nights ago |
| `/api/replay`, `/api/replay?day=2026-01-31` | the days available, then one day minute by minute |
| `/api/inside?id=ID` | what runs in a piece: `[[name, MB, % of the machine]]` |
| `/api/disk` | biggest files, duplicates, space to have back, kinds and ages |
| `/api/disk?id=ID` | one of the disks plugged in from outside: `{"vols": [{"n", "i", "mb", "path", "k": [{"n", "r", "i", "mb", "k": [[name, MB]]}]}]}` |
| `/icon/FILE` | a logo |
| `/api/machines` | what the chooser at the top left shows |
| `/api/views` (POST) | saves the projects made on the page: the only thing that can be written |

All of them exist under `/m/<machine>/` too, where `self` is this machine.

## Live channel

| Event | Content |
|---|---|
| `state` | first event: `v`, `name`, `os`, `lang`, `pieces`, `measures`, `machine`, `summary`, `alerts`, `icons`, `sources`, `count`, `log`, `routine`, `groups`, `disks` |
| `pieces` | `{"new": [piece], "gone": [id], "icons", "count"}` |
| `measures` | `{"m": {id: [MB of memory, % of the processor] or null}, "machine"}`, every 2 seconds while a page is open, every 30 otherwise |
| `summary` | `r`: usual use by key, `st`: MB on the disk by piece, `inside`, `grow`, `since`, `on`: MB by piece for each disk when the machine has several inside |
| `disks` | a list: `id`, `n`, `hw`, `i`, `main`, `on` (plugged in), `seen`, `total`, `used` (MB), `at` (last measure), `parts`: `[[name, MB, icon, volume]]` |
| `alerts` | `a`: list, `top`: the five that work the most, `disk`: free space and pace |
| `event` | one fact: `{"t", "id", "who", "x", "tone"}` |
| `sources` | who answers and who is silent |
| `alive` | every 10 seconds |

`machine`: `{"cpu": %, "cores", "ram", "ram_total" (MB), "disk", "disk_total" (GB), "t"}`.

## A piece

| Field | Meaning |
|---|---|
| `id` | stable name. By habit: `a:` app, `s:` service, `t:` task, `c:` container, `vol:` volume, `d:` folder, `x:` script, `v:` disk, `sys:` the system |
| `g` | `app`, `service`, `task`, `container`, `folder`, `program`, `system` |
| `p`, `b`, `n`, `r` | project, block, name, what it is for |
| `s` | `on`, `busy`, `quiet` (waiting), `off`, `warn`, `ko` (broken) |
| `say` | why it is not fine |
| `i` | `f:file` for a logo, `i-name` for a drawing |
| `known` | `false` when nothing explains it yet |
| `when`, `last`, `since` | schedule in words, last run, running since |
| `tech`, `image`, `where`, `holds`, `restarts`, `url`, `admin`, `backup` | details of the panel |

## An alert

`{"key": stable name, "s": "ko" or "warn", "t": title, "d": why, "f": what to do, "id": piece or ""}`

## Another system

A system is one class in `machinemap/systems/`, described at the top of [systems/\_\_init\_\_.py](../machinemap/systems/__init__.py). [demo.py](../machinemap/demo.py) is the shortest complete one: an invented machine.

## Opening it from elsewhere

The page only answers on the machine itself, and only under the names it knows (`localhost`, `127.0.0.1` and those in `"hosts"`): another website cannot read it through your browser.

**SSH tunnel**, nothing to change:

```sh
ssh -L 8099:localhost:8099 user@server
```

then open http://localhost:8099.

**Tailscale**, for every device of your private network. Give the full name of the machine in `config.json`, run `install` again, then:

```json
{"hosts": ["my-server.my-network.ts.net"]}
```

```sh
tailscale serve --bg --set-path /machine http://127.0.0.1:8099
```

The page is at `https://my-server.my-network.ts.net/machine`. Everyone allowed on that network can read it. Never use `tailscale funnel`, which publishes to the whole Internet, and look at `tailscale serve status` first so as not to replace an address already in use.

## Several machines in one page

Off by default: each machine has its own page. To see others from one page, on the machine that shows them, set `"group": true` in `config.json` and write `machines.json`:

```json
[{"id": "server", "name": "Server", "os": "linux", "agent": "https://my-server.my-network.ts.net/machine"}]
```

`"open": "https://..."` without `agent` is a simple link. A machine reached by its network address rather than through a tunnel asks for a password: `python3 -m machinemap token` creates it there, and `"token_file"` names the file that holds a copy here.
