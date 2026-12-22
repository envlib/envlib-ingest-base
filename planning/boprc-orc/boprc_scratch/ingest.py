"""The scratch BOPRC council's entry point (plan step 4.3): ``python ingest.py create|update --local DIR``."""

import sys

from envlib_ingest_base import hilltop_council, runner

import config


def make_adapter():
    return hilltop_council.make_adapter(config)


if __name__ == '__main__':
    sys.exit(runner.main(config, make_adapter))
