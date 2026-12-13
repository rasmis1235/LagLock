"""Stream mode: keep streaming apps online, drive OBS, and run free YouTube alerts.

Three parts, all optional:

* **Streaming apps in gaming modes** - OBS, Streamlabs, XSplit, Twitch Studio (and LagLock
  itself, which runs the alert bot) are added to the allow list of Squad and Focus mode.
* **OBS** - talks to OBS Studio's built-in obs-websocket server (OBS 28+). LagLock can switch it
  on, build a scene collection (Starting Soon / Live Game / BRB / Ending), switch scenes when the
  game starts or closes, and show stream health.
* **Alerts + chat bot** - a small local web server shows animated overlays as OBS Browser Sources
  and polls the YouTube Data API for the live broadcast: new subscribers, Super Chats and Super
  Stickers (name, amount, message), new members, like milestones and chat. It can thank people in
  chat. It signs in with the streamer's own Google OAuth client (client_secret.json), so it costs
  nothing; it uses the free daily API quota of that Google Cloud project.

Copyright 2026 Rasmi Ranjan Sahoo. Licensed under the Apache License 2.0.
"""

import base64
import hashlib
import http.server
import json
import os
import queue
import random
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from .config import CONFIG_DIR
from .games import LOCAL, PF, PF86, collect_exes, running_exes

try:
    import obsws_python
except ImportError:  # OBS control is optional
    obsws_python = None

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "stream")
if getattr(sys, "frozen", False):  # PyInstaller one-file: assets unpacked to _MEIPASS
    ASSETS = os.path.join(getattr(sys, "_MEIPASS", ""), "laglock", "assets", "stream")
TOKEN_PATH = os.path.join(CONFIG_DIR, "stream", "youtube_token.json")
STATE_PATH = os.path.join(CONFIG_DIR, "stream", "state.json")
OBS_WS_CONFIG = os.path.join(os.environ.get("APPDATA", ""), "obs-studio", "plugin_config", "obs-websocket",
                             "config.json")

SCENES = ("Starting Soon", "Live Game", "BRB", "Ending")
COLLECTION = "LagLock Stream"

DEFAULTS = {
    "allow_apps": True,      # keep streaming apps online in gaming modes
    "auto_scenes": True,     # game starts -> Live Game, game closes -> BRB (only while streaming)
    "port": 7790,            # local overlay server
    "client_secret": "",     # path to the Google OAuth client_secret.json
    "thank": True,           # thank subscribers / Super Chats in live chat
    "promo_min": 15,         # minutes between like/subscribe reminders in chat (0 = off)
    "like_step": 10,         # alert every N likes
    "sub_goal": 0,           # 0 = next round 50
    "clips": "",             # folder of .mp4 highlight clips for the Starting/BRB screens
    "theme": "fire",         # fire, purple, ice, green
    "fps": 30,
    "bitrate": 6000,
    "vertical": False,       # also stream a vertical 1080x1920 copy (YouTube Shorts feed), needs Aitum Vertical
    "vertical_privacy": "public",
    "live_privacy": "public",
    "texts": {
        "tagline": "Gaming",
        "starting": "Stream starts in a moment - enjoy some highlights 🔥",
        "brb": "Short break - back in a minute! ⏳",
        "loading": "Queue / agent select - one second! 🎯",
        "ending": "GG! See you next stream - don't forget to subscribe 🙏",
        "marquee": "🔔 SUBSCRIBE   •   👍 LIKE   •   💬 COMMENT   •   💸 Super Chats show on stream",
        "ticker": "Subscribe for more",
        "msg_sub": "Welcome to the family {name}! Thanks for subscribing 🔥",
        "msg_superchat": "{name} thank you for the {amount} Super Chat! ❤️",
        "msg_member": "Welcome {name} to the membership! 🙌",
        "msg_likes": "{likes} likes! 👍 Thank you all, keep it coming!",
        "msg_promo": "Enjoying the stream? 👍 Like and subscribe - it really helps!",
        "vertical_title": "🔴 LIVE #shorts",
        "live_title": "🔴 LIVE",
    },
}


def settings(cfg_section):
    """Stream settings with defaults filled in (texts merged key by key)."""
    s = json.loads(json.dumps(DEFAULTS))
    for k, v in (cfg_section or {}).items():
        if k == "texts" and isinstance(v, dict):
            s["texts"].update({tk: tv for tk, tv in v.items() if isinstance(tv, str)})
        elif k in s:
            s[k] = v
    return s


# ------------------------------------------------------------------ streaming apps

STREAM_DIRS = [
    os.path.join(PF, "obs-studio"),
    os.path.join(PF86, "obs-studio"),
    os.path.join(PF, "Streamlabs OBS"),
    os.path.join(LOCAL, "Programs", "streamlabs-obs"),
    os.path.join(PF, "XSplit"),
    os.path.join(PF86, "XSplit"),
    os.path.join(LOCAL, "Programs", "twitch-studio"),
    os.path.join(PF, "Twitch Studio"),
]
STREAM_PROCS = {"obs64.exe", "obs32.exe", "obs-browser-page.exe", "obs-ffmpeg-mux.exe", "streamlabs obs.exe",
                "xsplit.core.exe", "twitchstudio.exe", "meld studio.exe", "prismlivestudio.exe"}


def streaming_app_paths(running=None):
    """Every exe of the streaming apps found on this PC, plus LagLock itself (it runs the
    alert bot and talks to YouTube)."""
    paths = collect_exes([d for d in STREAM_DIRS if os.path.isdir(d)], limit=3000)
    for exe in (running_exes() if running is None else running):
        if os.path.basename(exe).lower() in STREAM_PROCS:
            paths.append(exe)
    paths.append(sys.executable)
    seen, out = set(), []
    for p in paths:
        k = os.path.normcase(os.path.normpath(p))
        if k not in seen:
            seen.add(k)
            out.append(os.path.normpath(p))
    return out


def installed_streaming_apps():
    """Names of streaming apps found, for the UI."""
    names = {"obs-studio": "OBS Studio", "streamlabs": "Streamlabs", "xsplit": "XSplit", "twitch": "Twitch Studio"}
    found = []
    for d in STREAM_DIRS:
        if os.path.isdir(d):
            for key, name in names.items():
                if key in d.lower() and name not in found:
                    found.append(name)
    return found


# ------------------------------------------------------------------ OBS

def obs_ws_settings():
    """obs-websocket's own settings from OBS's config folder, or None if OBS never ran."""
    try:
        with open(OBS_WS_CONFIG, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return {"enabled": bool(d.get("server_enabled")), "port": int(d.get("server_port") or 4455),
            "password": d.get("server_password") or "", "auth": bool(d.get("auth_required", True))}


def obs_running():
    return any(os.path.basename(e).lower() in ("obs64.exe", "obs32.exe") for e in running_exes())


def enable_obs_ws():
    """Switch on OBS's WebSocket server with a password. OBS must be closed (it rewrites the
    file on exit). Returns the settings."""
    if obs_running():
        raise RuntimeError("Close OBS first, then try again (OBS saves its settings when it exits).")
    try:
        with open(OBS_WS_CONFIG, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {"server_port": 4455, "alerts_enabled": False, "first_load": False}
    if not d.get("server_password"):
        d["server_password"] = secrets.token_urlsafe(12)
    d["server_enabled"] = True
    d["auth_required"] = True
    os.makedirs(os.path.dirname(OBS_WS_CONFIG), exist_ok=True)
    with open(OBS_WS_CONFIG, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=4)
    return obs_ws_settings()


# ------------------------------------------------------------------ vertical (Shorts) stream
# The free Aitum Vertical plugin adds a 1080x1920 canvas with its own stream output to OBS.
VERTICAL_REPO = "Aitum/obs-vertical-canvas"
VERTICAL_VENDOR = "aitum-vertical-canvas"
VERTICAL_CANVAS = "Aitum Vertical"
VERTICAL_ASSET = "vertical-canvas-windows-programdata.zip"
VERTICAL_PLUGINS = os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "obs-studio", "plugins")
VERTICAL_CONFIG = os.path.join(os.environ.get("APPDATA", ""), "obs-studio", "plugin_config",
                               "vertical-canvas", "config.json")


def vertical_plugin_installed():
    if os.path.isfile(os.path.join(VERTICAL_PLUGINS, "vertical-canvas", "bin", "64bit", "vertical-canvas.dll")):
        return True
    obs = find_obs_exe()
    if obs:
        root = os.path.dirname(os.path.dirname(os.path.dirname(obs)))
        return os.path.isfile(os.path.join(root, "obs-plugins", "64bit", "vertical-canvas.dll"))
    return False


def install_vertical_plugin(log=lambda *_: None):
    """Download Aitum Vertical's latest official release from GitHub, check its SHA-256 against
    the digest GitHub publishes, and unpack it into %PROGRAMDATA%\\obs-studio\\plugins.
    OBS loads it on its next start. Returns the version."""
    import hashlib
    import io
    import zipfile
    req = urllib.request.Request(f"https://api.github.com/repos/{VERTICAL_REPO}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "LagLock"})
    with urllib.request.urlopen(req, timeout=30) as r:
        rel = json.load(r)
    asset = next((a for a in rel.get("assets", []) if a["name"] == VERTICAL_ASSET), None)
    if not asset:
        raise RuntimeError("The latest Aitum Vertical release has no Windows package.")
    digest = (asset.get("digest") or "").replace("sha256:", "")
    log(f"Downloading Aitum Vertical {rel.get('tag_name', '')}…")
    with urllib.request.urlopen(urllib.request.Request(asset["browser_download_url"],
                                                       headers={"User-Agent": "LagLock"}), timeout=120) as r:
        data = r.read()
    if not digest or hashlib.sha256(data).hexdigest() != digest.lower():
        raise RuntimeError("The download did not match GitHub's checksum, so it was not installed.")
    os.makedirs(VERTICAL_PLUGINS, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            dest = os.path.normpath(os.path.join(VERTICAL_PLUGINS, name))
            if not dest.startswith(os.path.normpath(VERTICAL_PLUGINS) + os.sep):
                raise RuntimeError("Unexpected file in the plugin package.")
        z.extractall(VERTICAL_PLUGINS)
    return rel.get("tag_name", "")


def set_vertical_key(server, key):
    """Give the vertical canvas its stream server and key. OBS must be closed (the plugin
    rewrites its settings on exit and only reads them on start)."""
    if obs_running():
        raise RuntimeError("Close OBS first, then try again.")
    try:
        with open(VERTICAL_CONFIG, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    canvases = d.get("canvas") or [{"width": 1080, "height": 1920}]
    c = next((x for x in canvases if x.get("height", 1920) > x.get("width", 1080)), canvases[0])
    c["stream_outputs"] = [{"name": "YouTube vertical", "stream_server": server, "stream_key": key, "enabled": True}]
    c["backtrack"] = False  # the plugin's replay buffer is on by default and costs memory
    d["canvas"] = canvases
    os.makedirs(os.path.dirname(VERTICAL_CONFIG), exist_ok=True)
    with open(VERTICAL_CONFIG, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    _private(VERTICAL_CONFIG)


def match_scene(name, names):
    """'Live Game' also finds '2 Live Game' or 'V Live Game' (scenes made by other setups)."""
    low = name.lower()
    for n in names:
        if n.lower() == low:
            return n
    for n in names:
        if n.lower().endswith(" " + low):
            return n
    return None


def find_obs_exe():
    for d in (os.path.join(PF, "obs-studio"), os.path.join(PF86, "obs-studio")):
        exe = os.path.join(d, "bin", "64bit", "obs64.exe")
        if os.path.isfile(exe):
            return exe
    return None


def start_obs():
    exe = find_obs_exe()
    if not exe:
        raise RuntimeError("OBS Studio is not installed. Get it free from obsproject.com.")
    subprocess.Popen([exe, "--disable-shutdown-check"], cwd=os.path.dirname(exe))


class OBS:
    """Small wrapper over obsws-python; every call reconnects once if OBS restarted."""

    def __init__(self):
        self._cl = None
        self._lock = threading.Lock()

    def _client(self):
        if obsws_python is None:
            raise RuntimeError("obsws-python is not installed (pip install obsws-python).")
        if self._cl is None:
            ws = obs_ws_settings()
            if not ws or not ws["enabled"]:
                raise RuntimeError("OBS remote control is off. Click 'Set up OBS connection'.")
            self._cl = obsws_python.ReqClient(host="localhost", port=ws["port"],
                                              password=ws["password"] if ws["auth"] else None, timeout=5)
        return self._cl

    def call(self, name, *args, **kw):
        with self._lock:
            for attempt in (1, 2):
                try:
                    return getattr(self._client(), name)(*args, **kw)
                except (ConnectionError, OSError, socket.error):
                    self._cl = None
                    if attempt == 2:
                        raise
                except Exception as e:  # obsws errors: reset on websocket trouble
                    if "socket" in str(e).lower() or "connection" in str(e).lower():
                        self._cl = None
                        if attempt == 1:
                            continue
                    raise

    def status(self):
        """{"connected", "streaming", "scene", "dropped_pct", "time", "kbps"} - never raises."""
        try:
            st = self.call("get_stream_status")
            scene = self.call("get_current_program_scene").scene_name
            pct = 100.0 * st.output_skipped_frames / st.output_total_frames if st.output_total_frames else 0.0
            out = {"connected": True, "streaming": bool(st.output_active), "scene": scene,
                   "dropped_pct": round(pct, 1), "time": (st.output_timecode or "")[:8],
                   "reconnecting": bool(st.output_reconnecting), "vertical": None}
            try:
                v = self.vertical("status")
                if v.get("success"):
                    out["vertical"] = {"streaming": bool(v.get("streaming")),
                                       "scene": self.vertical("current_scene").get("scene", "")}
            except Exception:  # noqa: BLE001  (plugin not installed)
                pass
            return out
        except Exception as e:  # noqa: BLE001
            self._cl = None
            return {"connected": False, "error": str(e)[:160]}

    def send(self, request, data=None):
        return self.call("send", request, data or {}, raw=True) or {}

    def vertical(self, request, data=None):
        """Call the Aitum Vertical plugin (raises if it is not installed)."""
        r = self.send("CallVendorRequest", {"vendorName": VERTICAL_VENDOR, "requestType": request,
                                            "requestData": data or {}})
        return r.get("responseData") or {}

    def vertical_canvas(self):
        try:
            for c in self.send("GetCanvasList").get("canvases", []):
                if c["canvasName"] == VERTICAL_CANVAS:
                    return c["canvasUuid"]
        except Exception:  # noqa: BLE001  (OBS older than 31)
            pass
        return None

    def scene(self, name, vertical=True):
        """Switch to `name` (or 'N name'), and the vertical canvas to its 'V name' scene."""
        names = [s["sceneName"] for s in self.call("get_scene_list").scenes]
        real = match_scene(name, names)
        if not real:
            raise RuntimeError(f"OBS has no '{name}' scene. Click 'Build stream scenes' first.")
        self.call("set_current_program_scene", real)
        if vertical:
            try:
                vs = [x["name"] for x in self.vertical("get_scenes").get("scenes", [])]
                vreal = match_scene(name, vs)
                if vreal:
                    self.vertical("switch_scene", {"scene": vreal})
            except Exception:  # noqa: BLE001
                pass

    def stream_key(self):
        """The stream key in OBS's Stream settings ('' if none). Never log or show it."""
        try:
            return self.call("get_stream_service_settings").stream_service_settings.get("key") or ""
        except Exception:  # noqa: BLE001
            return ""

    def start_stream(self, vertical=False):
        if not self.call("get_stream_status").output_active:
            self.call("start_stream")
        if vertical:
            self.vertical("start_streaming")

    def stop_stream(self):
        self.call("stop_stream")
        try:
            if self.vertical("status").get("streaming"):
                self.vertical("stop_streaming")
        except Exception:  # noqa: BLE001
            pass

    def setup_vertical(self, port):
        """Build 'V Starting Soon / V Live Game / V BRB / V Ending' in the vertical canvas:
        the game cropped to the middle 1080x1080, the vertical overlay around it."""
        canvas = self.vertical_canvas()
        if not canvas:
            return None
        url = f"http://localhost:{port}/vertical.html"
        have = {x["sceneName"]: x["sceneUuid"] for x in self.send("GetSceneList", {"canvasUuid": canvas})["scenes"]}

        def scene(name):
            if name not in have:
                have[name] = self.send("CreateScene", {"sceneName": name, "canvasUuid": canvas})["sceneUuid"]
            return have[name]

        def items(su):
            return [i["sourceName"] for i in self.send("GetSceneItemList", {"sceneUuid": su})["sceneItems"]]

        def browser(su, name, query=""):
            sets = {"url": url + query, "width": 1080, "height": 1920, "fps": 30, "fps_custom": True,
                    "shutdown": True, "css": "body { background-color: rgba(0,0,0,0); margin: 0; overflow: hidden; }"}
            if name in items(su):
                self.send("SetInputSettings", {"inputName": name, "inputSettings": sets, "overlay": True})
                return
            try:
                self.send("CreateInput", {"sceneUuid": su, "inputName": name, "inputKind": "browser_source",
                                          "inputSettings": sets})
            except Exception:  # noqa: BLE001  (source exists in another scene)
                self.send("SetInputSettings", {"inputName": name, "inputSettings": sets, "overlay": True})
                self.send("CreateSceneItem", {"sceneUuid": su, "sourceName": name})

        browser(scene("V Starting Soon"), "LagLock Vertical Starting", "?mode=starting&min=5")
        browser(scene("V BRB"), "LagLock Vertical BRB", "?mode=brb")
        browser(scene("V Ending"), "LagLock Vertical Ending", "?mode=ending")
        game = scene("V Live Game")
        browser(game, "LagLock Vertical Loading", "?mode=loading")
        inputs = self.call("get_input_list").inputs
        cap = next((i["inputName"] for i in inputs if i["inputName"] == "LagLock Game Capture"), None) or \
            next((i["inputName"] for i in inputs if i["inputKind"] == "game_capture"), None)
        if cap and cap not in items(game):
            iid = self.send("CreateSceneItem", {"sceneUuid": game, "sourceName": cap})["sceneItemId"]
            self.send("SetSceneItemTransform", {"sceneUuid": game, "sceneItemId": iid, "sceneItemTransform": {
                "positionX": 0, "positionY": 420, "cropLeft": 420, "cropRight": 420, "scaleX": 1.0, "scaleY": 1.0}})
        browser(game, "LagLock Vertical Overlay")
        for extra in ("Vertical Scene",):  # the plugin's empty first scene
            if extra in have and len(have) > 1:
                try:
                    self.send("RemoveScene", {"sceneUuid": have[extra]})
                except Exception:  # noqa: BLE001
                    pass
        try:
            self.vertical("switch_scene", {"scene": "V Starting Soon"})
            self.vertical("stop_backtrack")
        except Exception:  # noqa: BLE001
            pass
        return "vertical scenes ready"

    def setup(self, port, game_exe=None, fps=30, bitrate=6000):
        """Create (or refresh) the LagLock scene collection. Returns a short report."""
        cl = self._client()
        url = f"http://localhost:{port}"
        if COLLECTION not in cl.get_scene_collection_list().scene_collections:
            cl.create_scene_collection(COLLECTION)
        else:
            cl.set_current_scene_collection(COLLECTION)
        time.sleep(1.5)
        cl.set_video_settings(numerator=int(fps), denominator=1, base_width=1920, base_height=1080,
                              out_width=1920, out_height=1080)
        enc = "nvenc" if _has_nvidia() else "x264"
        set_encoder(cl, enc, bitrate)
        scenes = {s["sceneName"] for s in cl.get_scene_list().scenes}
        inputs = {i["inputName"] for i in cl.get_input_list().inputs}

        def browser(path, fps_=30):
            return {"url": url + path, "width": 1920, "height": 1080, "fps": fps_, "fps_custom": True,
                    "reroute_audio": True, "shutdown": True,
                    "css": "body { background-color: rgba(0,0,0,0); margin: 0; overflow: hidden; }"}

        def add(scene, name, kind, sets, bottom=False):
            if scene not in scenes:
                cl.create_scene(scene)
                scenes.add(scene)
            if name in inputs:
                cl.set_input_settings(name, sets, True)
                if name not in {i["sourceName"] for i in cl.get_scene_item_list(scene).scene_items}:
                    cl.create_scene_item(scene, name, True)
            else:
                cl.create_input(scene, name, kind, sets, True)
                inputs.add(name)
            item = cl.get_scene_item_id(scene, name).scene_item_id
            cl.set_scene_item_transform(scene, item, {"positionX": 0, "positionY": 0,
                                                      "boundsType": "OBS_BOUNDS_STRETCH",
                                                      "boundsWidth": 1920, "boundsHeight": 1080})
            if bottom:
                cl.set_scene_item_index(scene, item, 0)
            if kind == "browser_source":
                cl.set_input_audio_monitor_type(name, "OBS_MONITORING_TYPE_MONITOR_AND_OUTPUT")
            return item

        add("Starting Soon", "LagLock Starting", "browser_source", browser("/screen.html?mode=starting&min=5"))
        cap = {"capture_mode": "any_fullscreen", "capture_cursor": False, "anti_cheat_hook": True}
        if game_exe:
            title = os.path.splitext(os.path.basename(game_exe))[0]
            cap = {"capture_mode": "window", "window": f"{title}::{os.path.basename(game_exe)}",
                   "priority": 2, "capture_cursor": False, "anti_cheat_hook": True}
        add("Live Game", "LagLock Game Capture", "game_capture", cap)
        add("Live Game", "LagLock Overlay", "browser_source", browser("/game.html"))
        add("Live Game", "LagLock Loading", "browser_source", browser("/screen.html?mode=loading", 30), bottom=True)
        add("BRB", "LagLock BRB", "browser_source", browser("/screen.html?mode=brb"))
        add("Ending", "LagLock Ending", "browser_source", browser("/screen.html?mode=ending"))
        for extra in ("Scene",):  # the empty scene of a new collection
            if extra in scenes:
                try:
                    cl.remove_scene(extra)
                except Exception:  # noqa: BLE001
                    pass
        cl.set_current_program_scene("Starting Soon")
        extra = ""
        try:
            if self.setup_vertical(port):
                extra = " Vertical (Shorts) scenes ready too."
        except Exception as e:  # noqa: BLE001
            extra = f" Vertical scenes failed: {str(e)[:80]}"
        return f"Scene collection '{COLLECTION}' ready: 1080p {fps} fps, {enc.upper()} {bitrate} kbps.{extra}"


def set_encoder(cl, enc, bitrate):
    """Advanced output with a 2-second keyframe interval: YouTube flags longer GOPs
    ('gopSizeLong'), and the Aitum Vertical canvas reads the same streamEncoder.json."""
    prof = cl.get_profile_list().current_profile_name
    folder = os.path.join(os.environ.get("APPDATA", ""), "obs-studio", "basic", "profiles", prof)
    if enc == "nvenc":
        enc_id = "obs_nvenc_h264_tex"
        sets = {"rate_control": "CBR", "bitrate": int(bitrate), "keyint_sec": 2, "preset2": "p4", "tune": "hq",
                "multipass": "qres", "profile": "high", "bf": 2}
    else:
        enc_id = "obs_x264"
        sets = {"rate_control": "CBR", "bitrate": int(bitrate), "keyint_sec": 2, "preset": "veryfast",
                "profile": "high"}
    if os.path.isdir(folder):
        with open(os.path.join(folder, "streamEncoder.json"), "w", encoding="utf-8") as f:
            json.dump(sets, f)
    for cat, key, val in (("Output", "Mode", "Advanced"), ("AdvOut", "Encoder", enc_id),
                          ("AdvOut", "TrackIndex", "1"), ("AdvOut", "RecEncoder", "none"),
                          ("AdvOut", "ApplyServiceSettings", "true"), ("AdvOut", "Rescale", "false"),
                          ("SimpleOutput", "ABitrate", "160")):
        cl.set_profile_parameter(cat, key, val)
    try:  # OBS rebuilds its outputs (and reads streamEncoder.json) when a profile loads
        svc = cl.get_stream_service_settings()
        cl.create_profile("LagLock Reload")
        time.sleep(1.5)
        cl.set_current_profile(prof)
        time.sleep(1.5)
        cl.remove_profile("LagLock Reload")
        cl.set_stream_service_settings(svc.stream_service_type, svc.stream_service_settings)
    except Exception:  # noqa: BLE001
        pass


def _has_nvidia():
    """True if an NVIDIA GPU is present. wmic is gone from current Windows 11, so try
    nvidia-smi first, then PowerShell's CIM query, then wmic for older systems."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for cmd in (["nvidia-smi", "-L"],
                ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController).Name"],
                ["wmic", "path", "win32_VideoController", "get", "name"]):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=15, creationflags=flags).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        if "nvidia" in out.lower():
            return True
    return False


# ------------------------------------------------------------------ YouTube (no extra libraries)

YT_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
YT_API = "https://www.googleapis.com/youtube/v3/"


class QuotaError(RuntimeError):
    pass


class YouTube:
    """OAuth 2.0 for installed apps (loopback + PKCE) and plain REST calls with urllib."""

    def __init__(self, client_secret_path, token_path=TOKEN_PATH):
        self.secret_path = client_secret_path
        self.token_path = token_path
        self.units = 0
        self._tok = None

    def _client(self):
        try:
            with open(self.secret_path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError, TypeError):
            raise RuntimeError("Pick your Google OAuth client file (client_secret.json) first.")
        c = d.get("installed") or d.get("web")
        if not c or "client_id" not in c:
            raise RuntimeError("That file is not an OAuth client. Create a 'Desktop app' client in Google Cloud.")
        return c

    def signed_in(self):
        return os.path.isfile(self.token_path)

    def sign_out(self):
        try:
            os.remove(self.token_path)
        except OSError:
            pass
        self._tok = None

    def sign_in(self, timeout=300):
        """Open Google's consent page in the browser and wait for the redirect."""
        c = self._client()
        verifier = base64.urlsafe_b64encode(os.urandom(40)).rstrip(b"=").decode()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        got = {}

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if q.get("state", [""])[0] == state:
                    got.update({k: v[0] for k, v in q.items()})
                ok = "code" in got
                body = ("<h2>LagLock is signed in to YouTube. You can close this tab.</h2>" if ok else
                        "<h2>Sign-in did not finish. Go back to LagLock and try again.</h2>").encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        redirect = f"http://127.0.0.1:{srv.server_port}"
        url = c.get("auth_uri", "https://accounts.google.com/o/oauth2/auth") + "?" + urllib.parse.urlencode({
            "client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": YT_SCOPE,
            "access_type": "offline", "prompt": "consent select_account", "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256"})
        webbrowser.open(url)
        srv.timeout = 2
        end = time.time() + timeout
        while "code" not in got and "error" not in got and time.time() < end:
            srv.handle_request()
        srv.server_close()
        if "code" not in got:
            raise RuntimeError("Sign-in cancelled or timed out." + (f" ({got['error']})" if "error" in got else ""))
        tok = self._post_token({"code": got["code"], "client_id": c["client_id"],
                                "client_secret": c.get("client_secret", ""), "redirect_uri": redirect,
                                "grant_type": "authorization_code", "code_verifier": verifier})
        self._save(tok)
        return self.channel()

    def _post_token(self, fields):
        c = self._client()
        req = urllib.request.Request(c.get("token_uri", "https://oauth2.googleapis.com/token"),
                                     data=urllib.parse.urlencode(fields).encode(), method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                tok = json.load(r)
        except urllib.error.HTTPError as e:
            raise RuntimeError("Google refused the sign-in: " + e.read().decode(errors="replace")[:200])
        tok["expires_at"] = time.time() + int(tok.get("expires_in", 3600)) - 60
        return tok

    def _save(self, tok):
        old = self._load() or {}
        if "refresh_token" not in tok and "refresh_token" in old:
            tok["refresh_token"] = old["refresh_token"]
        os.makedirs(os.path.dirname(self.token_path), exist_ok=True)
        with open(self.token_path, "w", encoding="utf-8") as f:
            json.dump(tok, f)
        _private(self.token_path)
        self._tok = tok

    def _load(self):
        if self._tok:
            return self._tok
        try:
            with open(self.token_path, encoding="utf-8") as f:
                self._tok = json.load(f)
        except (OSError, ValueError):
            self._tok = None
        return self._tok

    def _access_token(self):
        tok = self._load()
        if not tok:
            raise RuntimeError("Not signed in to YouTube.")
        if time.time() >= tok.get("expires_at", 0):
            if "refresh_token" not in tok:
                raise RuntimeError("YouTube sign-in expired. Sign in again.")
            c = self._client()
            try:
                new = self._post_token({"refresh_token": tok["refresh_token"], "client_id": c["client_id"],
                                        "client_secret": c.get("client_secret", ""), "grant_type": "refresh_token"})
            except RuntimeError:
                raise RuntimeError("YouTube sign-in expired (Google ends test-app sign-ins after 7 days). "
                                   "Sign in again.")
            self._save(new)
            tok = new
        return tok["access_token"]

    def api(self, method, resource, params, body=None, units=1):
        self.units += units
        url = YT_API + resource + "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": "Bearer " + self._access_token(), "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors="replace")
            if "quotaExceeded" in text or "rateLimitExceeded" in text:
                raise QuotaError("YouTube API quota used up for today (resets at midnight Pacific time).")
            raise RuntimeError(f"YouTube {e.code}: {text[:300]}")

    def vertical_stream(self):
        """The reusable 'LagLock Vertical' stream key: (stream_id, rtmp_server, key)."""
        items = self.api("GET", "liveStreams", {"part": "id,snippet,cdn", "mine": "true", "maxResults": 50})["items"]
        st = next((x for x in items if x["snippet"]["title"] == "LagLock Vertical"), None)
        if not st:
            st = self.api("POST", "liveStreams", {"part": "snippet,cdn,contentDetails"}, {
                "snippet": {"title": "LagLock Vertical"}, "contentDetails": {"isReusable": True},
                "cdn": {"ingestionType": "rtmp", "resolution": "variable", "frameRate": "variable"}}, units=50)
        ing = st["cdn"]["ingestionInfo"]
        return st["id"], ing["ingestionAddress"], ing["streamName"]

    def main_broadcast(self, key, title, privacy="public"):
        """A live broadcast for the main stream: the YouTube stream whose key is the one in OBS.
        Returns None when OBS's key is not one of this channel's YouTube keys (another platform)."""
        if not key:
            return None
        items = self.api("GET", "liveStreams", {"part": "id,cdn", "mine": "true", "maxResults": 50})["items"]
        sid = next((x["id"] for x in items if x.get("cdn", {}).get("ingestionInfo", {}).get("streamName") == key), None)
        return self._broadcast_for(sid, title, privacy) if sid else None

    def vertical_broadcast(self, title, privacy="public"):
        """A live broadcast bound to the vertical stream key (makes one if none is waiting)."""
        return self._broadcast_for(self.vertical_stream()[0], title, privacy)

    def _broadcast_for(self, sid, title, privacy):
        """An active or upcoming broadcast bound to stream sid; creates and binds one if there is none.
        Must run before OBS starts sending: YouTube only auto-starts a broadcast that was bound first."""
        for status in ("active", "upcoming"):
            r = self.api("GET", "liveBroadcasts", {"part": "id,contentDetails", "broadcastStatus": status,
                                                   "broadcastType": "all", "maxResults": 50})
            for b in r.get("items", []):
                if b.get("contentDetails", {}).get("boundStreamId") == sid:
                    return b["id"]
        import datetime as _dt
        start = (_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(minutes=1)).isoformat()
        b = self.api("POST", "liveBroadcasts", {"part": "snippet,status,contentDetails"}, {
            "snippet": {"title": title[:100], "scheduledStartTime": start},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
            "contentDetails": {"enableAutoStart": True, "enableAutoStop": True, "enableDvr": True,
                               "latencyPreference": "low"}}, units=50)
        self.api("POST", "liveBroadcasts/bind", {"part": "id", "id": b["id"], "streamId": sid}, units=50)
        return b["id"]

    def channel(self):
        ch = self.api("GET", "channels", {"part": "snippet,statistics", "mine": "true"})["items"][0]
        th = ch["snippet"]["thumbnails"]
        return {"title": ch["snippet"]["title"], "avatar": (th.get("high") or th["default"])["url"],
                "subs": int(ch["statistics"].get("subscriberCount", 0) or 0)}


def _private(path):
    """Readable only by the current user, administrators and SYSTEM (like tunnel keys)."""
    try:
        subprocess.run(["icacls", path, "/inheritance:r", "/grant:r", f"{os.environ.get('USERNAME', '')}:F",
                        "*S-1-5-32-544:F", "*S-1-5-18:F"], capture_output=True, timeout=15,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        pass


# ------------------------------------------------------------------ overlay server + bot

def money_tier(amount_micros):
    """1-5 colour tier for a Super Chat, by amount (in the payer's currency, roughly)."""
    v = amount_micros / 1e6
    return 1 if v < 50 else 2 if v < 100 else 3 if v < 500 else 4 if v < 1000 else 5


def clip_files(folder):
    out = []
    if folder and os.path.isdir(folder):
        for root, _dirs, files in os.walk(folder):
            out += [os.path.join(root, f) for f in files if f.lower().endswith((".mp4", ".webm"))]
            if len(out) > 300:
                break
    return sorted(out)


FAKE_NAMES = ["NightOwl", "AimBot Ankit", "Priya OP", "SageMain", "JettDiff", "Kabir", "PixelPanda"]
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".mp4": "video/mp4",
        ".webm": "video/webm", ".png": "image/png", ".svg": "image/svg+xml", ".json": "application/json"}


class StreamKit:
    """Overlay web server + event bus + YouTube watcher, all on daemon threads."""

    def __init__(self, get_settings, obs=None, log=print):
        self.get_settings = get_settings  # callable -> current settings dict
        self.obs = obs or OBS()
        self.log = log
        self.lock = threading.Lock()
        self.clients = []
        self.server = None
        self.watcher = None
        self._stop = threading.Event()
        self.yt = None
        self.state = {"channel": "", "avatar": "", "subs": 0, "sub_goal": 0, "likes": 0, "viewers": 0,
                      "latest_sub": "", "latest_superchat": "", "top": {}, "chat": [], "live": False,
                      "video_id": "", "quota_used": 0, "watching": False, "error": ""}

    # ---- events
    def snapshot(self):
        s = self.get_settings()
        with self.lock:
            snap = dict(self.state)
            snap["top"] = sorted(self.state["top"].items(), key=lambda x: -len(x[1]))[:5]
            snap["chat"] = list(self.state["chat"])
        snap["texts"] = s["texts"]
        snap["theme"] = s["theme"]
        return snap

    def emit(self, kind, **data):
        ev = {"type": kind, "t": time.time(), **data}
        with self.lock:
            if kind == "chat":
                self.state["chat"] = (self.state["chat"] + [data])[-12:]
            elif kind == "sub":
                self.state["latest_sub"] = data["name"]
            elif kind in ("superchat", "sticker"):
                self.state["latest_superchat"] = f'{data["name"]} {data["amount"]}'
                self.state["top"].setdefault(data["name"], []).append(data["amount"])
            for q in list(self.clients):
                q.put(ev)
        if kind not in ("chat", "state"):
            self.log(f"Stream alert: {kind} {data.get('name', data.get('count', ''))}")

    def push_state(self):
        self.emit("state", **self.snapshot())

    def fake(self, kind):
        n = random.choice(FAKE_NAMES)
        if kind == "sub":
            self.emit("sub", name=n, avatar="")
        elif kind == "superchat":
            self.emit("superchat", name=n, amount=random.choice(["$2.00", "$5.00", "$20.00", "₹100.00"]),
                      message="GG! One more match?", tier=random.randint(1, 5), avatar="")
        elif kind == "sticker":
            self.emit("sticker", name=n, amount="$3.00", message="", tier=2, avatar="")
        elif kind == "member":
            self.emit("member", name=n, level="Member", avatar="")
        elif kind == "like":
            with self.lock:
                self.state["likes"] += max(1, int(self.get_settings()["like_step"]))
            self.emit("likes", count=self.state["likes"])
        else:
            self.emit("chat", name=n, text=random.choice(["gg", "nice shot 🔥", "what rank?", "clutch!"]),
                      owner=False, mod=False, member=False)

    # ---- web server
    def start_server(self):
        if self.server:
            return
        kit = self
        port = int(self.get_settings()["port"])

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, body, ctype="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                q = urllib.parse.parse_qs(u.query)
                try:
                    if u.path == "/events":
                        return self.sse()
                    if u.path == "/state":
                        return self.send(200, json.dumps(kit.snapshot(), ensure_ascii=False).encode())
                    if u.path == "/clips":
                        n = len(clip_files(kit.get_settings()["clips"]))
                        return self.send(200, json.dumps([str(i) for i in range(n)]).encode())
                    if u.path.startswith("/clip/"):
                        files = clip_files(kit.get_settings()["clips"])
                        i = int(u.path.rsplit("/", 1)[1])
                        return self.file(files[i]) if 0 <= i < len(files) else self.send(404, b"{}")
                    if u.path == "/test":
                        kit.fake(q.get("type", ["sub"])[0])
                        return self.send(200, b'{"ok":true}')
                    if u.path == "/scene":
                        kit.obs.scene(q["name"][0])
                        return self.send(200, b'{"ok":true}')
                    if u.path == "/obs":
                        st = kit.obs.status()
                        st.update(quota=kit.state["quota_used"], live=kit.state["live"])
                        if st.get("connected"):
                            st["dropped"], st["frames"] = st["dropped_pct"], 100
                        return self.send(200, json.dumps(st).encode())
                    name = u.path.lstrip("/") or "control.html"
                    p = os.path.realpath(os.path.join(ASSETS, name))
                    if not p.startswith(os.path.realpath(ASSETS) + os.sep) or not os.path.isfile(p):
                        return self.send(404, b"not found", "text/plain")
                    return self.file(p)
                except (BrokenPipeError, ConnectionError):
                    pass
                except Exception as e:  # noqa: BLE001
                    try:
                        self.send(500, json.dumps({"error": str(e)[:200]}).encode())
                    except OSError:
                        pass

            def file(self, path):
                size = os.path.getsize(path)
                ctype = MIME.get(os.path.splitext(path)[1].lower(), "application/octet-stream")
                rng = self.headers.get("Range", "")
                a, b = 0, size - 1
                if rng.startswith("bytes="):
                    s1, _, s2 = rng[6:].partition("-")
                    a = int(s1 or 0)
                    b = min(int(s2) if s2 else size - 1, size - 1)
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
                else:
                    self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(b - a + 1))
                self.end_headers()
                with open(path, "rb") as f:
                    f.seek(a)
                    left = b - a + 1
                    while left > 0:
                        chunk = f.read(min(65536, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)

            def sse(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                q = queue.Queue()
                with kit.lock:
                    kit.clients.append(q)
                try:
                    first = {"type": "state", **kit.snapshot()}
                    self.wfile.write(f"data: {json.dumps(first, ensure_ascii=False)}\n\n".encode())
                    self.wfile.flush()
                    while not kit._stop.is_set():
                        try:
                            ev = q.get(timeout=15)
                            self.wfile.write(f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode())
                        except queue.Empty:
                            self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                except OSError:
                    pass
                finally:
                    with kit.lock:
                        if q in kit.clients:
                            kit.clients.remove(q)

        class Server(http.server.ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = False

        self.server = Server(("127.0.0.1", port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True, name="stream-overlay").start()
        self.log(f"Stream overlays on http://localhost:{port}/")

    def stop_server(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def url(self, path=""):
        return f"http://localhost:{int(self.get_settings()['port'])}/{path}"

    # ---- YouTube watcher
    def start_bot(self, youtube):
        if self.watcher and self.watcher.is_alive():
            return
        self.yt = youtube
        self._stop.clear()
        self.watcher = threading.Thread(target=self._watch_forever, daemon=True, name="stream-bot")
        self.watcher.start()

    def stop_bot(self):
        self._stop.set()
        with self.lock:
            self.state.update(watching=False, live=False)

    def bot_running(self):
        return bool(self.watcher and self.watcher.is_alive() and not self._stop.is_set())

    def _sleep(self, secs):
        return self._stop.wait(secs)

    def _watch_forever(self):
        with self.lock:
            self.state["watching"] = True
        while not self._stop.is_set():
            try:
                self._watch_once()
            except QuotaError as e:
                self._error(str(e))
                self._sleep(900)
            except Exception as e:  # noqa: BLE001
                self._error(str(e))
                self._sleep(30)
        with self.lock:
            self.state["watching"] = False

    def _error(self, text):
        self.log("Stream bot: " + text)
        with self.lock:
            self.state["error"] = text[:200]

    def _watch_once(self):
        yt, s = self.yt, self.get_settings()
        ch = yt.channel()
        with self.lock:
            self.state.update(channel=ch["title"], avatar=ch["avatar"], subs=ch["subs"], error="")
            self.state["sub_goal"] = int(s["sub_goal"]) or (ch["subs"] // 50 + 1) * 50
            self.state["quota_used"] = yt.units
        self.push_state()

        seen_subs = set()
        r = yt.api("GET", "subscriptions", {"part": "subscriberSnippet", "myRecentSubscribers": "true",
                                            "maxResults": 50})
        for it in r.get("items", []):
            seen_subs.add(it["subscriberSnippet"].get("channelId", it["id"]))

        chat_id = None
        while not chat_id and not self._stop.is_set():
            r = yt.api("GET", "liveBroadcasts", {"part": "snippet,status", "broadcastStatus": "active",
                                                  "broadcastType": "all", "maxResults": 5})
            items = r.get("items", [])
            if items:
                b = sorted(items, key=lambda x: "#shorts" in x["snippet"]["title"].lower())[0]
                chat_id = b["snippet"].get("liveChatId")
                with self.lock:
                    self.state.update(live=True, video_id=b["id"])
                self.log(f"Stream bot: watching live broadcast {b['id']}")
                self.push_state()
            else:
                with self.lock:
                    self.state["quota_used"] = yt.units
                self._sleep(30)
        if not chat_id:
            return

        page, first = None, True
        next_chat = next_subs = next_stats = 0.0
        promo_at = time.time() + max(1, int(s["promo_min"] or 0)) * 60
        last_step = None
        seen_msgs = set()
        while not self._stop.is_set():
            s = self.get_settings()
            now = time.time()
            slow = 2.0 if yt.units > 8000 else 1.0
            if now >= next_chat:
                r = yt.api("GET", "liveChat/messages", {"liveChatId": chat_id, "part": "snippet,authorDetails",
                                                        "pageToken": page, "maxResults": 200}, units=5)
                page = r.get("nextPageToken")
                next_chat = now + max(12.0, r.get("pollingIntervalMillis", 5000) / 1000) * slow
                for m in r.get("items", []):
                    if m["id"] in seen_msgs:
                        continue
                    seen_msgs.add(m["id"])
                    if not first:
                        self._message(m, chat_id, s)
                first = False
                if r.get("offlineAt"):
                    break
            if now >= next_subs:
                next_subs = now + 30 * slow
                r = yt.api("GET", "subscriptions", {"part": "subscriberSnippet", "myRecentSubscribers": "true",
                                                    "maxResults": 10})
                new = []
                for it in r.get("items", []):
                    key = it["subscriberSnippet"].get("channelId", it["id"])
                    if key not in seen_subs:
                        seen_subs.add(key)
                        new.append(it["subscriberSnippet"])
                for sub in reversed(new):
                    name = sub.get("title", "Someone")
                    self.emit("sub", name=name, avatar=sub.get("thumbnails", {}).get("default", {}).get("url", ""))
                    self._say(chat_id, s, "msg_sub", name=name)
            if now >= next_stats:
                next_stats = now + 45 * slow
                v = yt.api("GET", "videos", {"part": "statistics,liveStreamingDetails", "id": self.state["video_id"]})
                if v.get("items"):
                    it = v["items"][0]
                    likes = int(it["statistics"].get("likeCount", 0) or 0)
                    step = likes // max(1, int(s["like_step"]))
                    with self.lock:
                        self.state["likes"] = likes
                        self.state["viewers"] = int(it.get("liveStreamingDetails", {}).get("concurrentViewers", 0) or 0)
                    if last_step is not None and step > last_step and likes:
                        self.emit("likes", count=likes)
                        self._say(chat_id, s, "msg_likes", likes=likes)
                    last_step = step
                subs = yt.channel()["subs"]
                with self.lock:
                    self.state["subs"] = subs
                    if subs >= self.state["sub_goal"]:
                        self.state["sub_goal"] = (subs // 50 + 1) * 50
                    self.state["quota_used"] = yt.units
                self.push_state()
            if int(s["promo_min"] or 0) and now >= promo_at:
                promo_at = now + int(s["promo_min"]) * 60
                self._say(chat_id, s, "msg_promo")
            self._sleep(1)
        with self.lock:
            self.state.update(live=False, video_id="")
        self.push_state()
        self.log("Stream bot: broadcast ended, waiting for the next one.")

    def _say(self, chat_id, s, key, **fmt):
        if not s["thank"] or self.yt.units > 9000:
            return
        text = s["texts"].get(key, "")
        try:
            text = text.format(**fmt)
        except (KeyError, IndexError, ValueError):
            pass
        if not text.strip():
            return
        try:
            self.yt.api("POST", "liveChat/messages", {"part": "snippet"}, body={"snippet": {
                "liveChatId": chat_id, "type": "textMessageEvent",
                "textMessageDetails": {"messageText": text[:200]}}}, units=50)
        except Exception as e:  # noqa: BLE001
            self._error("could not post in chat: " + str(e)[:120])

    def _message(self, m, chat_id, s):
        sn, a = m["snippet"], m["authorDetails"]
        name, avatar = a.get("displayName", "Someone"), a.get("profileImageUrl", "")
        t = sn.get("type")
        if t == "textMessageEvent":
            self.emit("chat", name=name, text=sn.get("displayMessage", ""), owner=a.get("isChatOwner", False),
                      mod=a.get("isChatModerator", False), member=a.get("isChatSponsor", False))
        elif t == "superChatEvent":
            d = sn["superChatDetails"]
            amount = d.get("amountDisplayString", "")
            self.emit("superchat", name=name, amount=amount, message=d.get("userComment", ""),
                      tier=money_tier(int(d.get("amountMicros", 0))), avatar=avatar)
            self._say(chat_id, s, "msg_superchat", name=name, amount=amount)
        elif t == "superStickerEvent":
            d = sn["superStickerDetails"]
            amount = d.get("amountDisplayString", "")
            self.emit("sticker", name=name, amount=amount, message="",
                      tier=money_tier(int(d.get("amountMicros", 0))), avatar=avatar)
            self._say(chat_id, s, "msg_superchat", name=name, amount=amount)
        elif t in ("newSponsorEvent", "memberMilestoneChatEvent", "membershipGiftingEvent"):
            det = sn.get("newSponsorDetails") or sn.get("memberMilestoneChatDetails") or {}
            level = det.get("memberLevelName", "Member")
            if t == "membershipGiftingEvent":
                level = f"gifted {sn.get('membershipGiftingDetails', {}).get('giftMembershipsCount', 1)} memberships"
            self.emit("member", name=name, level=level, avatar=avatar)
            self._say(chat_id, s, "msg_member", name=name)
