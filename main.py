import sys

from gui.app import run, self_check


if __name__ == "__main__":
    sys.exit(self_check() if "--self-check" in sys.argv[1:] else run())
