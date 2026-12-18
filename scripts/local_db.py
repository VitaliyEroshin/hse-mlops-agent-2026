# /// script
# requires-python = "==3.12.*"
# dependencies = ["pgserver==0.1.4"]
# ///
from pathlib import Path

import pgserver

directory = Path(".local/pg").resolve()
directory.mkdir(parents=True, exist_ok=True)
server = pgserver.get_server(directory, cleanup_mode=None)
print(server.get_uri())
