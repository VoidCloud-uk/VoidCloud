"""Many programs listen on a port written in their code, such as 5000. Here each app has its own, in PORT, so the first
port such an app asks for becomes that one. Only used for apps that don't read PORT themselves (see launch.py)."""
import os
if os.environ.get("VOIDCLOUD_SHIM") and os.environ.get("PORT", "").isdigit():
    import _socket, socket, sys
    mine, plain, state = int(os.environ["PORT"]), _socket.socket.bind, {"free": True}
    def bind(self, address):
        if state["free"] and self.family in (_socket.AF_INET, _socket.AF_INET6) and self.type & 0xF == _socket.SOCK_STREAM and isinstance(address, tuple) and len(address) > 1 and isinstance(address[1], int) and address[1] > 0:
            asked = address[1]
            if asked != mine: address = (address[0], mine, *address[2:])
            out = plain(self, address); state["free"] = False
            if asked != mine: print(f"This app asked for port {asked}. VoidCloud connects it for you, so its page opens as usual.", file=sys.stderr, flush=True)
            return out
        return plain(self, address)
    socket.socket.bind = bind
