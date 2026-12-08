"""Per-app download/upload speed limiter built on the WinDivert packet driver.

How it works
------------
1. Every second the shaper reads the TCP/UDP connection table (psutil) and
   learns which local port belongs to which program.
2. Only the ports of programs that have a limit are diverted by WinDivert,
   so everything else (your game included) never passes through LagLock.
3. Each limited program gets a token bucket per direction. Packets that come
   in faster than the limit are held back for a moment and released on time;
   if the backlog gets too long they are dropped, which makes TCP slow down.
"""

import heapq
import itertools
import threading
import time

try:
    import psutil
except ImportError:
    psutil = None

try:
    import pydivert
    HAVE_WINDIVERT = True
except Exception:  # missing package or missing driver files
    pydivert = None
    HAVE_WINDIVERT = False

PORTS_PER_HANDLE = 50   # keeps every WinDivert filter well under its size limit
MAX_QUEUE_DELAY = 0.5   # seconds a packet may wait before it is dropped instead
BURST = 0.03            # seconds of traffic allowed to pass in one burst
REFRESH = 1.0           # seconds between connection-table scans


class Shaper:
    def __init__(self):
        self.limits = {}       # exe name (lower) -> (down bytes/s, up bytes/s)
        self.owner = {}        # (proto, local port) -> exe name
        self._buckets = {}     # (exe, "down"/"up") -> next free time
        self._bytes = {}       # (exe, "down"/"up") -> bytes since last read
        self._last_read = time.monotonic()
        self._names = {}       # pid -> exe name
        self._handles = []     # open WinDivert handles
        self._signature = None
        self._heap = []
        self._seq = itertools.count()
        self._cv = threading.Condition()
        self._lock = threading.Lock()
        self.running = False
        self.error = None if HAVE_WINDIVERT else "pydivert is not installed"

    # ------------------------------------------------------------ public

    def set_limits(self, limits_kbps):
        """limits_kbps: {exe name: {"down": KB/s, "up": KB/s}}; 0 = unlimited."""
        new = {}
        for name, lim in limits_kbps.items():
            down = max(0, int(lim.get("down", 0))) * 1024
            up = max(0, int(lim.get("up", 0))) * 1024
            if down or up:
                new[name.lower()] = (down, up)
        with self._lock:
            self.limits = new

    def start(self):
        if self.running or not HAVE_WINDIVERT or not psutil:
            return
        self.running = True
        threading.Thread(target=self._monitor, name="shaper-monitor", daemon=True).start()
        threading.Thread(target=self._scheduler, name="shaper-scheduler", daemon=True).start()

    def stop(self):
        self.running = False
        with self._cv:
            self._cv.notify_all()
        self._replace_handles([])

    def rates(self):
        """Current speed per limited app: {exe: (down bytes/s, up bytes/s)}."""
        with self._lock:
            now = time.monotonic()
            span = max(now - self._last_read, 0.001)
            counts, self._bytes, self._last_read = self._bytes, {}, now
        out = {}
        for (name, direction), n in counts.items():
            down, up = out.get(name, (0.0, 0.0))
            if direction == "down":
                down += n / span
            else:
                up += n / span
            out[name] = (down, up)
        return out

    # ----------------------------------------------------------- monitor

    def _exe_name(self, pid):
        name = self._names.get(pid)
        if name is None:
            try:
                name = psutil.Process(pid).name().lower()
            except (psutil.Error, OSError):
                name = ""
            self._names[pid] = name
        return name

    def _scan_ports(self):
        owner = {}
        alive = set()
        for c in psutil.net_connections(kind="inet"):
            if not c.laddr or not c.pid:
                continue
            alive.add(c.pid)
            proto = "tcp" if c.type == 1 else "udp"  # SOCK_STREAM == 1
            owner[(proto, c.laddr.port)] = self._exe_name(c.pid)
        self._names = {pid: n for pid, n in self._names.items() if pid in alive}
        return owner

    def _monitor(self):
        while self.running:
            try:
                owner = self._scan_ports()
                with self._lock:
                    self.owner = owner
                    limited = set(self.limits)
                keys = sorted(k for k, name in owner.items() if name in limited)
                signature = tuple(keys)
                if signature != self._signature:
                    self._signature = signature
                    self._replace_handles(keys)
                self.error = None
            except Exception as exc:  # keep running; show the problem in the UI
                self.error = str(exc)
            time.sleep(REFRESH)

    @staticmethod
    def _filter_for(keys):
        parts = [f"{p}.SrcPort == {port} or {p}.DstPort == {port}" for p, port in keys]
        return "not loopback and (" + " or ".join(parts) + ")"

    def _replace_handles(self, keys):
        new = []
        for i in range(0, len(keys), PORTS_PER_HANDLE):
            handle = pydivert.WinDivert(self._filter_for(keys[i:i + PORTS_PER_HANDLE]))
            handle.open()
            threading.Thread(target=self._receive, args=(handle,), daemon=True).start()
            new.append(handle)
        old, self._handles = self._handles, new
        for handle in old:
            try:
                handle.close()
            except Exception:
                pass

    # ---------------------------------------------------------- shaping

    def _receive(self, handle):
        while self.running:
            try:
                packet = handle.recv()
            except Exception:
                return  # handle closed
            try:
                self._handle_packet(handle, packet)
            except Exception:
                try:
                    handle.send(packet)
                except Exception:
                    return

    def _handle_packet(self, handle, packet):
        proto = "tcp" if packet.tcp else "udp"
        if packet.is_outbound:
            key, direction = (proto, packet.src_port), "up"
        else:
            key, direction = (proto, packet.dst_port), "down"
        with self._lock:
            name = self.owner.get(key)
            limit = self.limits.get(name)
        if not limit:
            handle.send(packet)
            return
        rate = limit[0] if direction == "down" else limit[1]
        size = len(packet.raw)
        bkey = (name, direction)
        now = time.monotonic()
        with self._lock:
            self._bytes[bkey] = self._bytes.get(bkey, 0) + size
            if rate <= 0:
                send_at = now
            else:
                start = max(now - BURST, self._buckets.get(bkey, now))
                send_at = start + size / rate
                if send_at - now > MAX_QUEUE_DELAY:
                    self._bytes[bkey] -= size
                    return  # drop: tells TCP to slow down
                self._buckets[bkey] = send_at
        if send_at <= now:
            handle.send(packet)
        else:
            with self._cv:
                heapq.heappush(self._heap, (send_at, next(self._seq), handle, packet))
                self._cv.notify()

    def _scheduler(self):
        while self.running:
            with self._cv:
                while self.running and not self._heap:
                    self._cv.wait()
                if not self.running:
                    return
                send_at = self._heap[0][0]
                wait = send_at - time.monotonic()
                if wait > 0:
                    self._cv.wait(wait)
                    continue
                _, _, handle, packet = heapq.heappop(self._heap)
            try:
                handle.send(packet)
            except Exception:
                pass  # handle was closed while the packet waited
