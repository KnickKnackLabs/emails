"""Loopback SMTP fixture: deliver DATA into the isolated inbox without relaying."""

import socketserver
import sys
import tempfile
from pathlib import Path


class MailSink(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(5)
        self.wfile.write(b"220 localhost test sink\r\n")
        while command := self.rfile.readline():
            verb = command.split(maxsplit=1)[0].upper()
            if verb == b"DATA":
                self.receive_message()
            elif verb == b"QUIT":
                self.wfile.write(b"221 goodbye\r\n")
                return
            elif verb in (b"EHLO", b"HELO", b"MAIL", b"RCPT", b"RSET"):
                self.wfile.write(b"250 localhost\r\n")
            else:
                self.wfile.write(b"502 not implemented\r\n")

    def receive_message(self):
        self.wfile.write(b"354 Finish with a dot\r\n")
        message = bytearray()
        while (line := self.rfile.readline()) != b".\r\n":
            if not line:
                return
            message.extend(line[1:] if line.startswith(b"..") else line)
        with tempfile.NamedTemporaryFile(dir=self.server.inbox / "tmp", delete=False) as target:
            target.write(message)
        path = Path(target.name)
        path.rename(self.server.inbox / "new" / path.name)
        self.wfile.write(b"250 captured locally\r\n")


if __name__ == "__main__":
    inbox, port_file = map(Path, sys.argv[1:])
    with socketserver.TCPServer(("127.0.0.1", 0), MailSink) as server:
        server.inbox = inbox
        temporary = port_file.with_suffix(".tmp")
        temporary.write_text(str(server.server_address[1]))
        temporary.rename(port_file)
        server.serve_forever()
