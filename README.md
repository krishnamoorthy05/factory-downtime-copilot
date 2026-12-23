# factory-downtime-copilot

Turns a machine downtime log and sensor readings into a one-page shift summary: what stopped the machines, how long it cost, which readings looked odd beforehand, and which part keeps failing. It can post the summary to a Microsoft Teams channel.

[![CI](https://github.com/krishnamoorthy05/factory-downtime-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/krishnamoorthy05/factory-downtime-copilot/actions/workflows/ci.yml)

All data in this repository is made up. The tool has not been used in a real factory.

## What it does

A supervisor at the end of a shift has a log full of notes like "gearbox vibrating, stopped for repair" and a sensor history that nobody has time to read. This tool does four things with them:

1. **Reads each note** and groups the stops by cause and part. When it isn't sure, it says so and leaves the note for a person.
2. **Adds up the time** for each cause and machine, with availability and mean repair time.
3. **Checks the sensors** for readings that left their own usual range before a breakdown, or that are odd right now.
4. **Writes the summary** as text, as a web page, and as a Teams message.

Here is the sample plant's night shift, exactly as the tool prints it:

```text
Sample plant: Night shift, 04 Jun 2026 22:00 to 06:00
1 h 48 min of unplanned downtime. The most went to Press 1: Mechanical, gearbox (1 h 30 min).

Lost time by cause
    1 h 30 min  Press 1: Mechanical, gearbox, 1 stop
        18 min  Packer: Needs a person to read it, 1 stop
                "carton jam at infeed"

Machines
  Press 1         81.2% available, 1 breakdown, mean repair 1 h 30 min
  Press 2        100.0% available, 0 breakdowns
  Filler         100.0% available, 0 breakdowns
  Packer          96.2% available, 0 breakdowns

Signs before a stop (these came first, which does not prove the cause)
  Press 1: vibration mm/s rose 103%, 9 h 56 min before the stop at 02:41 (gearbox vibrating, stopped for repair)
```

## Try it

You need Python 3.11 or newer. Nothing here needs an account or a network connection after the install.

```bash
git clone https://github.com/krishnamoorthy05/factory-downtime-copilot
cd factory-downtime-copilot
python -m pip install -e .
downtime report samples/plant --at 2026-06-05T02:00 --html out/shift.html
```

Leave out `--at` and it reports on the last finished shift.

## How well it works

`downtime evaluate` prints these numbers, and CI runs it on every change.

| Check | Result |
|---|---|
| Breakdowns that built up slowly and were flagged before the stop | 160 of 184 (87%) |
| Typical (median) warning time | 4.2 hours |
| False alarms | 0.34 for each machine each week |
| Notes that the rules read correctly | 53 of 100 |
| Notes that the rules left for a person | 43 of 100 |
| Notes that the rules got wrong | 4 of 100 |

**Sensor checks.** The limits were chosen on 12 made-up plants and then scored once on 30 others. The same program made both sets, so a real machine will be harder. One alarm in four was false. All of those were on motor current, which also moves when a machine changes to another product.

**Cause rules.** The 100 notes in [`blind_notes.csv`](src/downtime/blind_notes.csv) were made up by an AI model that was not shown the rules, with the typos and shorthand of a real log. The rules have not been tuned on them since. On the 60 notes that the rules were written with, the score is 59, and that gap is why the blind score is the one in the table. The rules are careful more than clever: they rarely guess wrong, but they give up on almost half the notes. Two things raise that: your plant's own words in `plant.toml`, or the AI option below, which has not been scored yet.

## Use your own data

Put three files in a folder, in the same form as [`samples/plant`](samples/plant):

| File | Holds |
|---|---|
| `plant.toml` | the plant's name, machines, shifts, and any words only your plant uses |
| `stops.csv` | `id, machine, start, end, note`. Leave `end` empty while the machine is still down |
| `sensors.csv` | `time, machine, sensor, value`. Optional |

Times are plant local time. A row that can't be read stops the run with its line number, so that a bad export doesn't turn into a wrong total.

### Read the notes with an AI model

```bash
python -m pip install -e ".[ai]"
export DOWNTIME_AI_MODEL=your-model OPENAI_API_KEY=...
downtime report your-folder --ai
```

For Azure OpenAI, set `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_API_KEY` instead of `OPENAI_API_KEY`, and use the deployment name as the model. The model must support structured outputs.

Only the text of the notes is sent, and the model can only answer with a cause from the fixed list. It never does the arithmetic. If the service fails or skips a note, the rules read it and the report says so.

### Post to Teams

In Teams, add the workflow "Send webhook alerts to a channel" and copy its address.

```bash
downtime report your-folder --dry-run      # prints the message and posts nothing
export DOWNTIME_TEAMS_WEBHOOK=https://...
downtime report your-folder --teams
```

Treat that address as a password, because anyone who has it can post to the channel. The tool never prints it.

## How the sensor check decides

Each reading is compared with the median of the day before it, and must stay well outside the usual spread for three readings in a row. Three choices matter most:

- **A stopped or just restarted machine is left out**, because a cold motor is not a fault.
- **The last two hours stay out of the comparison**, or a slow drift would hide inside its own baseline.
- **A change that lasts 12 hours becomes the new normal**, so a new product doesn't raise an alarm for ever.

A sign before a stop only means that it came first. The report says so, because it doesn't prove the cause.

## What it does not do

- **Not tested live:** the AI option and the Teams post are tested against stand-ins, not against the real services.
- **Sudden failures:** a breakdown with no build-up in the readings gives no warning.
- **Availability** is the share of scheduled time that wasn't lost to unplanned stops. Changeovers count as planned here, which some plants do differently.
- **Clock changes:** a shift during a daylight saving change comes out an hour long or short.
- **Safety:** it is a summary for people. Don't use it to control a machine or to decide that one is safe.

## Development

```bash
python -m pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy
pytest -n auto --cov --cov-fail-under=90
```

CI runs this on Python 3.11, 3.12 and 3.13 on Linux, and on 3.12 on Windows.

## License

[MIT](LICENSE)
