"""Record attitude CSV from a serial port or plot a saved recording."""

import argparse
import csv
import math
from pathlib import Path
import time

HEADER = ("t_us", "roll_deg", "pitch_deg")


def parse_sample(fields):
    t_us, roll, pitch = fields
    sample = int(t_us), float(roll), float(pitch)
    if sample[0] < 0 or not all(math.isfinite(angle) for angle in sample[1:]):
        raise ValueError("invalid timestamp or angle")
    return sample


def serial_lines(port, deadline):
    pending = b""
    while deadline is None or time.monotonic() < deadline:
        chunk = port.read(port.in_waiting or 1)
        if not chunk:
            continue
        *lines, pending = (pending + chunk).split(b"\n")
        yield from lines


def record(args):
    import serial

    count = 0
    last_us = -1
    interrupted = False
    reset_detected = False
    try:
        with serial.Serial(args.port, args.baud, timeout=0.2) as port:
            with args.output.open("x", newline="", encoding="utf-8") as output:
                writer = csv.writer(output)
                writer.writerow(HEADER)
                output.flush()
                deadline = time.monotonic() + args.seconds if args.seconds is not None else None
                lines = serial_lines(port, deadline)
                next(lines, None)  # Opening mid-stream may start inside a CSV row.
                for line in lines:
                    if count and line.strip() == ",".join(HEADER).encode("ascii"):
                        reset_detected = True
                        break
                    try:
                        t_us, roll, pitch = parse_sample(line.decode("ascii").split(","))
                    except ValueError:
                        continue
                    if t_us < last_us:
                        reset_detected = True
                        break
                    if t_us == last_us:
                        continue
                    writer.writerow((t_us, roll, pitch))
                    output.flush()
                    last_us = t_us
                    count += 1
    except KeyboardInterrupt:
        interrupted = True

    print(f"Saved {count} sample(s) to {args.output}")
    if reset_detected:
        print("Detected a device restart. Capture stopped to keep one boot session per CSV.")
    if not count and not interrupted:
        print("No attitude rows received. Check the port and let the board finish calibration.")
    return 0 if count and not reset_detected else 1


def load_samples(path):
    with path.open(newline="", encoding="utf-8-sig") as source:
        reader = csv.reader(source)
        if tuple(next(reader, ())) != HEADER:
            raise ValueError(f"{path} must start with {','.join(HEADER)}")
        samples = []
        for fields in reader:
            try:
                sample = parse_sample(fields)
                if samples and sample[0] <= samples[-1][0]:
                    raise ValueError("timestamps must increase within one boot session")
            except ValueError as error:
                raise ValueError(f"{path}, line {reader.line_num}. {error}") from error
            samples.append(sample)
    if not samples:
        raise ValueError(f"{path} contains no attitude samples")
    return samples


def plot(args):
    import matplotlib

    if args.output:
        matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    samples = load_samples(args.input)
    first_us = samples[0][0]
    time_s = [(t_us - first_us) / 1_000_000 for t_us, _, _ in samples]
    fig, ax = plt.subplots(figsize=(10, 4.5), layout="constrained")
    ax.plot(time_s, [roll for _, roll, _ in samples], label="Roll (+ right side down)")
    ax.plot(time_s, [pitch for _, _, pitch in samples], label="Pitch (+ nose up)")
    ax.axhline(0, linewidth=0.8, color="gray")
    ax.grid(alpha=0.25)
    ax.set(xlabel="Time since first sample (s)", ylabel="Angle (deg)", title=args.title)
    ax.legend()
    if args.output:
        fig.savefig(args.output, dpi=150)
        print(f"Plotted {len(samples)} sample(s) to {args.output}")
    else:
        plt.show()
    plt.close(fig)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    capture = subcommands.add_parser("record", help="save serial data to a new CSV")
    capture.add_argument("--port", required=True, help="serial port, e.g. COM5")
    capture.add_argument("--baud", type=int, default=115200)
    capture.add_argument("--seconds", type=float, help="capture duration (default: until Ctrl+C)")
    capture.add_argument("--output", required=True, type=Path)
    capture.set_defaults(run=record)

    graph = subcommands.add_parser("plot", help="draw roll and pitch from a saved CSV")
    graph.add_argument("input", type=Path)
    graph.add_argument("--output", type=Path, help="save an image instead of opening a window")
    graph.add_argument("--title", default="Roll and pitch")
    graph.set_defaults(run=plot)

    args = parser.parse_args()
    if args.command == "record":
        if args.baud <= 0:
            parser.error("--baud must be positive")
        if args.seconds is not None and (not math.isfinite(args.seconds) or args.seconds <= 0):
            parser.error("--seconds must be finite and positive")
    try:
        return args.run(args)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
