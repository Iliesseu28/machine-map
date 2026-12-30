# machine-map

**Everything that runs, sleeps or takes space on a computer or a server, on one page of rectangles, live.** Windows, macOS and Linux.

The bigger the rectangle, the more it takes. No list to scroll, no jargon: each thing has a plain name, a logo and one sentence that says what it is for.

![The map: every project of a server as a rectangle, with the free space on the right](docs/images/map.png)

*Every picture here is the invented server of `python3 -m machinemap demo`.* [En français](README.fr.md)

## Give it to your AI

This project is made to be handed to a coding agent (Claude Code, Codex, Cursor...). It installs the page, then writes the part no program can guess: what each script and container is **for you**.

> Clone https://github.com/Iliesseu28/machine-map, read AGENTS.md, and set up my dashboard on this machine from start to finish.

[AGENTS.md](AGENTS.md) tells the agent what to run, what to write, what to check, and what it must ask you first.

## Do it yourself

You need Python 3.9 or newer, and nothing else: no package to install, no account, no database.

```sh
git clone https://github.com/Iliesseu28/machine-map
cd machine-map
python3 -m machinemap demo       # an invented server, to look around: http://localhost:8098
python3 -m machinemap sizes      # measures the disks, one to several minutes
python3 -m machinemap check      # what the page would show, compared with what your machine holds
python3 -m machinemap icons      # the logos
python3 -m machinemap install    # starts with the machine: http://localhost:8099
```

On Windows, write `python` instead of `python3`. On a Linux server, run it as root (`sudo`): without it, the containers and the files of the other accounts stay hidden. `python3 -m machinemap uninstall` stops it for good and keeps your settings.

## What you see

| Page | The question it answers |
|---|---|
| **Home** | Is everything fine, and how much disk, memory and processor is left? One bar per disk, those plugged in from outside included |
| **Map** | What takes the space? By folder, by kind of file, by age, the biggest files, the duplicates, what could be had back |
| **Replay** | What was running when the machine slowed down? Play a day back, minute by minute |
| **Night** | Which planned tasks ran while you slept, and how long did they take? |
| **Alerts** | What is broken or about to be, why, and what to do |

![The home page: one bar per disk, the USB stick that was unplugged stays in grey](docs/images/home.png)
![Every disk at its true size, with what it holds and what is free](docs/images/disks.png)
![The biggest files, coloured by kind](docs/images/files.png)
![The replay of a day: the moment when the AI took half of the processor](docs/images/replay.png)

What it gathers:

- **Every system**: programs and apps (open or closed), services, planned tasks, folders, git projects.
- **Every disk**: the one inside, and the SSD, hard disks and USB sticks plugged in. Each has its own map. Unplugged, it stays in grey with what it held.
- **Docker** (and Podman): containers, volumes, images, build cache. Coolify and Compose projects are recognised.
- **n8n** workflows and **pg_cron** jobs (Supabase included), which the system itself knows nothing about.
- Anything else, with [a small Python file](examples/connectors/example.py).

## Private by design

- **It only reads.** It never stops, changes or deletes anything. There is no button for it, and "to have back" only counts.
- **It stays on the machine.** The page listens on `127.0.0.1`. No account, no statistics, no server of ours.
- **One command uses the network**: `icons` asks [Dashboard Icons](https://github.com/homarr-labs/dashboard-icons) (through the jsDelivr network) for the logos of the programs found, by their public name. `icons --offline` takes only what is on the machine. The demo fetches the logos of its invented programs in the same way, unless it is given `--offline`. Nothing else goes out, unless you connect n8n or another machine yourself.
- Your names, rules and history stay in `~/.machine-map`, never in this folder.

To open it from elsewhere, use an SSH tunnel or a private network such as Tailscale: see [the protocol](docs/PROTOCOL.md#opening-it-from-elsewhere). Do not put it on the open Internet: it says everything about your machine.

## Is it complete?

`check` counts the machine a second time, with the commands of the system itself, and compares:

```
my-server (Ubuntu 24.04): COMPLETE
  services: 58 shown out of 58
  timers: 19 shown out of 19
  containers: 31 shown out of 31
  memory: 100 % of what is used is on the page
  disk: 99 % of what is used is explained
```

What could not be read is shown as "Not measured", never hidden. On macOS, the folders that make the system ask for permission (Documents, Photos...) are left alone unless you say otherwise.

## Good to know

- It is light: about 30 MB of memory on a PC, 120 MB on a server of 800 elements. The disk is measured once a day, at low priority: about a minute for 2.4 million files on a Windows laptop.
- History starts the day you install it: 40 days by the hour, 8 days by the minute.
- Languages: English and French. Another one is a single file, [like this one](machinemap/lang/fr.json).
- On Linux, `check` relies on systemd.
- On Windows, a file that has two names (the system uses this for its own files) is counted under both: the sum can be a little above what is really used.

## More

[Settings, rules and connectors](docs/SETTINGS.md) · [Protocol](docs/PROTOCOL.md) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [MIT licence](LICENSE)
