from __future__ import annotations

import logging
import sys

from dotenv import load_dotenv

from stackroom.bot import StackroomBot
from stackroom.config import Settings


def main() -> None:
    load_dotenv()
    settings = Settings.from_environment()

    logging.basicConfig(
        level=getattr(logging, settings.log_level),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )

    bot = StackroomBot(settings)
    bot.run(settings.token, log_handler=None)


if __name__ == "__main__":
    main()
