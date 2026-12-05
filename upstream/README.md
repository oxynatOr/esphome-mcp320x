# Upstream contribution

One fix from this repository applies cleanly to ESPHome's own `mcp3204`
component: reading a conversion in a single SPI transaction instead of three.
Nothing else in here belongs upstream — the sequencer, `settle_time`,
`channels:`/`defaults:` and the status codes are features of this component,
not bugs in that one.

| File | What it is |
| --- | --- |
| `mcp3204-single-transaction.patch` | Unified diff against `esphome/esphome` `dev` |
| `PR.md` | Title and body, ready to paste |

## Opening the pull request

The change touches one file and about a dozen lines, so the browser is the
short path — GitHub creates the fork, the branch and the pull request in one
step. No clone, no token, no `gh`.

1. Open
   <https://github.com/esphome/esphome/blob/dev/esphome/components/mcp3204/mcp3204.cpp>
2. Click the pencil icon. GitHub offers to fork the repository; accept.
3. Apply the change from `mcp3204-single-transaction.patch` — replace the body
   of `read_data()` with the `+` side of the diff.
4. Below the editor choose **Create a new branch for this commit and start a
   pull request**. Name the branch something like
   `mcp3204-single-spi-transaction`.
5. Take the title and body from `PR.md`. **Check that the base branch is `dev`**
   — ESPHome does not take pull requests against `main`.

`@rsumner` is the component's code owner and will be requested automatically.

### If you would rather work from a clone

```bash
git clone https://github.com/<your-fork>/esphome.git
cd esphome
git checkout -b mcp3204-single-spi-transaction dev
git apply /path/to/mcp3204-single-transaction.patch
```

The patch is stored with LF endings (see `.gitattributes`), so it applies on
Linux and Windows alike.

## Verified here

- The patch applies cleanly to the current `dev` file (`git apply --check`).
- `esphome compile` passes before and after on `esp32-c3-devkitm-1` /
  `esp-idf`, with `mcp3204` feeding a `ct_clamp` sensor.
- The generated build contains one `transfer_array()` and no `transfer_byte()`.

Full measurement series behind the numbers in `PR.md`: [`../BENCHMARK.md`](../BENCHMARK.md).
