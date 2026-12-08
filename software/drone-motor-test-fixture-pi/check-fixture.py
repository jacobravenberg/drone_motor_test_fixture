"""Check the installed Pi services and configured HAT identities without commanding GPIO."""
from pathlib import Path
import sys

from fixture.config import load


def main():
    from fixture.pigpio_service import connect
    from daqhats import HatIDs, hat_list

    path = Path(__file__).resolve().with_name("config.json")
    config = load(path)
    boards = {board.address: board for board in hat_list()}
    problems = []
    for key, board_id in (("mcc128", HatIDs.MCC_128), ("mcc134", HatIDs.MCC_134)):
        address = config[key]["address"]
        board = boards.get(address)
        print(f"{key.upper()} configured at {address}: {board.product_name if board else 'missing'}")
        if board is None or board.id != board_id:
            problems.append(f"Check {key} address {address}. Run daqhats_list_boards to see detected addresses.")
    pi = connect(config)
    try:
        if pi.connected:
            print(f"Local pigpiod responded, version {pi.get_pigpio_version()}.")
        else:
            problems.append("Local pigpiod unavailable. Check systemctl status pigpiod.")
    finally:
        pi.stop()
    print("Active configuration:", path)
    for key, settings in config["channels"].items():
        print(f"  {key}: CH{settings['channel']}")
    load(path, hardware=True)
    print("Main icon: hardware mode.")
    if problems:
        raise ValueError("\n".join(problems))


if __name__ == "__main__":
    try:
        main()
    except (ImportError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"Fixture setup check: {exc}")
