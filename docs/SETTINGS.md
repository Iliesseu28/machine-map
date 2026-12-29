# Settings, rules and connectors

Everything is in `~/.machine-map` (another folder: `--dir`, or the variable `MACHINE_MAP_DIR`). Nothing is required: without any file, the page works.

| File | Written by | What it holds |
|---|---|---|
| `config.json` | you | the settings below |
| `rules.json` | you or your AI | names, projects, explanations |
| `catalog.txt` | you, rarely | more known programs, in the format of [catalog.txt](../machinemap/catalog.txt) |
| `icons/` | `machinemap icons`, and you | one file per logo: `name.webp`, `.png` or `.svg` |
| `connectors/` | you or your AI | your own sources |
| `views.json` | the page | the projects made with "New project", top left |
| `history.db`, `sizes.json` | the program | the past, and the last measure of the disk |

## config.json

| Setting | Default | What it does |
|---|---|---|
| `name` | name of the computer | shown at the top left |
| `lang` | `"en"` | `"en"` or `"fr"` |
| `port` | `8099` | |
| `system_name` | name of the system | the project that holds the system itself, for example `"Server"` |
| `icons` | `{}` | logo of a project or of a block: `{"Shop": "my-shop", "Shop/Emails": "lucide:mail"}` |
| `hosts` | `[]` | other names under which the page may be opened: see [the protocol](PROTOCOL.md#opening-it-from-elsewhere) |
| `bind` | `"127.0.0.1"` | leave it: the page is made to stay on the machine |
| `walk` | `[]` | more folders to measure, for example an external disk |
| `skip` | `[]` | folders never opened by the measure of the disk |
| `protected_folders` | `false` | macOS: also measure Documents, Photos... The system will ask for permission |
| `disk_walk` | `true` | `false`: no daily measure of the disk |
| `docker` | found by itself | `{"command": "podman"}`, or `false` |
| `n8n` | none | see below |
| `databases` | found by itself | pg_cron jobs in the PostgreSQL containers; `{"users": ["postgres"]}`, or `false` |
| `group` | `false` | shows other machines in the same page: see [the protocol](PROTOCOL.md#several-machines-in-one-page) |

After a change in this file, run `python3 -m machinemap install` again.

### n8n

On the same machine, with its usual SQLite file, no key is needed (the file is opened read only):

```json
{"n8n": {"url": "https://n8n.example.com", "database": "/path/to/database.sqlite"}}
```

Otherwise, through its API. Put the key alone in a file that only you can read, never in `config.json`:

```json
{"n8n": {"url": "https://n8n.example.com", "key_file": "~/.machine-map/n8n.key"}}
```

`"key_env": "N8N_API_KEY"` reads it from the environment instead, which suits commands run by hand: a program started by the system does not see the variables of your terminal.

## rules.json

A list of rules, read again within seconds. Example: [examples/rules.json](../examples/rules.json).

| Field | Meaning |
|---|---|
| `match` | one pattern or a list, `*` and `?` allowed, compared with the id, technical name, path, name, project, image and command |
| `p`, `b`, `n` | project, block, name |
| `r` | what it is for, in one sentence |
| `icon` | file name in `icons/` without its extension, or `"lucide:name"` |
| `url`, `admin` | address to open, address of its settings |
| `backup` | where its data is copied, shown in its panel |
| `hide` | `true` to leave it out |

For each field, the first rule that gives it wins. `python3 -m machinemap scan` shows the ids and the result.

## Connectors

A connector is one Python file in `~/.machine-map/connectors/`, with one class called `Connector`. Every method is optional: `items`, `measures`, `runs`, `sizes`, `inside`, `alerts`. The full description is at the top of [connectors/\_\_init\_\_.py](../machinemap/connectors/__init__.py), and [example.py](../examples/connectors/example.py) is a working one to copy.

The block of the same name in `config.json` is given to it. When it fails, its last known elements stay on the page, which says that this source is silent.
