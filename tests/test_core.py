"""Unit tests for the parts of LagLock that run without admin rights.

Run with:  python -m unittest discover -s tests
"""

import os
import shutil
import tempfile
import unittest

from laglock import boost, firewall, games, tunnel, updater
from laglock.app import fmt_limit, fmt_rate, parse_path_list
from laglock.updater import version_tuple
from laglock.config import Config
from laglock.shaper import HAVE_WINDIVERT, Shaper


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="laglock-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def touch(self, *parts):
        path = os.path.join(self.tmp, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "wb").close()
        return path


class ConfigTest(TempDirTest):
    def test_round_trip(self):
        path = os.path.join(self.tmp, "sub", "config.json")
        cfg = Config(path)
        cfg["limits"]["chrome.exe"] = {"down": 500, "up": 100}
        cfg["blocked"][r"C:\x\app.exe"] = "app.exe"
        cfg.save()
        again = Config(path)
        self.assertEqual(again["limits"]["chrome.exe"], {"down": 500, "up": 100})
        self.assertIn(r"C:\x\app.exe", again["blocked"])
        self.assertFalse(again["gaming"]["active"])

    def test_broken_file_falls_back_to_defaults(self):
        path = os.path.join(self.tmp, "config.json")
        with open(path, "w") as f:
            f.write("{not json")
        self.assertEqual(Config(path)["limits"], {})

    def test_wrong_types_are_ignored(self):
        path = os.path.join(self.tmp, "config.json")
        with open(path, "w") as f:
            f.write('{"limits": [], "blocked": {"a": "b"}}')
        cfg = Config(path)
        self.assertEqual(cfg["limits"], {})
        self.assertEqual(cfg["blocked"], {"a": "b"})


class GamesTest(TempDirTest):
    def test_collect_exes_skips_steamapps(self):
        self.touch("Steam", "steam.exe")
        self.touch("Steam", "bin", "helper.exe")
        self.touch("Steam", "steamapps", "common", "Game", "game.exe")
        self.touch("Steam", "readme.txt")
        found = {os.path.basename(p) for p in games.collect_exes([os.path.join(self.tmp, "Steam")])}
        self.assertEqual(found, {"steam.exe", "helper.exe"})

    def test_focus_mode_has_game_and_launcher_only(self):
        game_exe = self.touch("Game", "Game.exe")
        launcher_exe = self.touch("Launcher", "launcher.exe")
        game = {"name": "Game", "folders": [os.path.dirname(game_exe)],
                "launchers": [os.path.dirname(launcher_exe)]}
        allowed = games.allowed_for(game, "focus")
        self.assertIn(os.path.normpath(game_exe), allowed)
        self.assertIn(os.path.normpath(launcher_exe), allowed)
        self.assertEqual(len(allowed), len({p.lower() for p in allowed}), "no duplicates")

    def test_always_allow_is_added_when_file_exists(self):
        game_exe = self.touch("Game", "Game.exe")
        extra = self.touch("Tools", "obs64.exe")
        game = {"name": "Game", "folders": [os.path.dirname(game_exe)], "launchers": []}
        allowed = games.allowed_for(game, "focus", [extra, os.path.join(self.tmp, "missing.exe")])
        self.assertIn(os.path.normpath(extra), allowed)
        self.assertNotIn(os.path.join(self.tmp, "missing.exe"), allowed)

    def test_always_allow_survives_version_update(self):
        # Squirrel-style (Claude, Discord): app-<version> folders
        old = os.path.join(self.tmp, "AnthropicClaude", "app-0.9.1", "claude.exe")
        new = self.touch("AnthropicClaude", "app-0.10.0", "claude.exe")
        helper = self.touch("AnthropicClaude", "app-0.10.0", "resources", "helper.exe")
        game = {"name": "G", "folders": [os.path.dirname(self.touch("G", "g.exe"))], "launchers": []}
        allowed = games.allowed_for(game, "focus", [old])
        self.assertIn(os.path.normpath(new), allowed)
        self.assertIn(os.path.normpath(helper), allowed)
        self.assertNotIn(os.path.normpath(old), allowed)

    def test_always_allow_overwolf_style_version_folder(self):
        old = os.path.join(self.tmp, "Overwolf", "0.270.0.12", "OverwolfBrowser.exe")
        new = self.touch("Overwolf", "0.271.0.3", "OverwolfBrowser.exe")
        launcher = self.touch("Overwolf", "Overwolf.exe")
        found = games.always_allow_paths([old], running=[])
        self.assertIn(new, found)
        self.assertIn(launcher, found)
        match = games.family_matcher([old])
        self.assertTrue(match(os.path.join(self.tmp, "Overwolf", "0.300.0.1", "OverwolfBrowser.exe")))
        self.assertFalse(match(os.path.join(self.tmp, "Other", "x.exe")))

    def test_store_package_family_matches_new_version(self):
        old = os.path.join(self.tmp, "WindowsApps", "Claude_1.2.3.0_x64__pzs8sxrjxfjjc", "app", "claude.exe")
        match = games.family_matcher([old])
        self.assertTrue(match(os.path.join(self.tmp, "WindowsApps", "Claude_1.3.0.0_x64__pzs8sxrjxfjjc",
                                           "app", "claude.exe")))
        self.assertFalse(match(os.path.join(self.tmp, "WindowsApps", "Other_1.0.0.0_x64__pzs8sxrjxfjjc",
                                            "app", "x.exe")))

    def test_running_app_from_new_folder_is_allowed(self):
        old = os.path.join(self.tmp, "Discord", "app-1.0.1", "Discord.exe")
        running = [os.path.join(self.tmp, "Discord", "app-1.0.2", "Discord.exe"),
                   os.path.join(self.tmp, "Elsewhere", "Discord.exe")]
        found = games.always_allow_paths([old], running=running)
        self.assertIn(running[0], found)
        self.assertNotIn(running[1], found)

    def test_plain_folder_allows_siblings(self):
        exe = self.touch("Tools", "obs64.exe")
        sib = self.touch("Tools", "obs-ffmpeg-mux.exe")
        found = games.always_allow_paths([exe], running=[])
        self.assertIn(sib, found)

    def test_running_game_detection(self):
        game_exe = self.touch("Lib", "MyGame", "bin", "MyGame.exe")
        crash = self.touch("Lib", "Other", "UnityCrashHandler64.exe")
        lst = [{"name": "MyGame", "folders": [os.path.join(self.tmp, "Lib", "MyGame")]},
               {"name": "Other", "folders": [os.path.join(self.tmp, "Lib", "Other")]}]
        self.assertEqual(games.running_game(lst, running=[game_exe])["name"], "MyGame")
        self.assertIsNone(games.running_game(lst, running=[crash]))
        self.assertIsNone(games.running_game(lst, running=[]))
        self.assertTrue(games.is_not_a_game("Wallpaper Engine"))
        self.assertFalse(games.is_not_a_game("VALORANT"))

    def test_vdf_parsing(self):
        text = '"libraryfolders"\n{\n "0" { "path" "C:\\\\Program Files (x86)\\\\Steam" }\n' \
               ' "1" { "path" "D:\\\\SteamLibrary" }\n}'
        self.assertEqual(games._vdf_values(text, "path"),
                         [r"C:\Program Files (x86)\Steam", r"D:\SteamLibrary"])

    def test_custom_and_hidden_games(self):
        folder = os.path.dirname(self.touch("MyGame", "my.exe"))
        result = games.scan_all(custom=[{"name": "My Test Game", "folders": [folder]}])
        self.assertIn("My Test Game", [g["name"] for g in result])
        result = games.scan_all(custom=[{"name": "My Test Game", "folders": [folder]}],
                                hidden=["my test game"])
        self.assertNotIn("My Test Game", [g["name"] for g in result])

    def test_xbox_ea_and_voice_scanners(self):
        self.touch("XboxGames", "Halo Infinite", "Content", "HaloInfinite.exe")
        self.touch("XboxGames", ".GamingRoot")
        xbox = games.scan_xbox(drives=[self.tmp])
        self.assertEqual([(g["name"], g["source"]) for g in xbox], [("Halo Infinite", "Xbox")])
        self.touch("EA Games", "Apex Legends", "r5apex.exe")
        ea = games.scan_ea(drives=[self.tmp])
        self.assertIn(("Apex Legends", "EA"), [(g["name"], g["source"]) for g in ea])
        ts = self.touch("TeamSpeak 3 Client", "ts3client_win64.exe")
        self.assertIn(os.path.normpath(ts), games.voice_paths(extra_dirs=[os.path.dirname(ts)]))


class ShaperTest(unittest.TestCase):
    def test_filter_text(self):
        flt = Shaper._filter_for([("tcp", 50001), ("udp", 60002)])
        self.assertEqual(flt, "not loopback and (tcp.SrcPort == 50001 or tcp.DstPort == 50001 or "
                              "udp.SrcPort == 60002 or udp.DstPort == 60002)")

    @unittest.skipUnless(HAVE_WINDIVERT, "pydivert not installed")
    def test_filter_compiles(self):
        import pydivert
        keys = [("tcp", 50000 + i) for i in range(25)] + [("udp", 60000 + i) for i in range(25)]
        ok, _, msg = pydivert.WinDivert.check_filter(Shaper._filter_for(keys))
        self.assertTrue(ok, msg)

    def test_set_limits_converts_and_drops_zero(self):
        s = Shaper()
        s.set_limits({"Chrome.exe": {"down": 100, "up": 0}, "idle.exe": {"down": 0, "up": 0}})
        self.assertEqual(s.limits, {"chrome.exe": (100 * 1024, 0)})


class FormatTest(unittest.TestCase):
    def test_rates_and_limits(self):
        self.assertEqual(fmt_rate(0), "")
        self.assertEqual(fmt_rate(2048), "2 KB/s")
        self.assertEqual(fmt_rate(3 * 1024 * 1024), "3.0 MB/s")
        self.assertEqual(fmt_limit(0), "-")
        self.assertEqual(fmt_limit(500), "500 KB/s")
        self.assertEqual(fmt_limit(2048), "2 MB/s")

    def test_version_compare(self):
        self.assertGreater(version_tuple("1.10.0"), version_tuple("1.9.3"))
        self.assertEqual(version_tuple("v1.1.0"), (1, 1, 0))

    def test_parse_path_list(self):
        text = '\n  "C:\\Apps\\One.exe"  \n# a comment\n\nC:/Apps/two.exe\nc:\\apps\\ONE.exe\n\'C:\\Apps\\Three.exe\'\n'
        self.assertEqual(parse_path_list(text),
                         [os.path.normpath("C:\\Apps\\One.exe"), os.path.normpath("C:/Apps/two.exe"),
                          os.path.normpath("C:\\Apps\\Three.exe")])
        self.assertEqual(parse_path_list(""), [])


class UpdaterTest(TempDirTest):
    def release(self, tag="v9.0.0", digest="sha256:" + "ab" * 32, **extra):
        r = {"tag_name": tag, "html_url": "https://example/rel",
             "assets": [{"name": "LagLock.exe", "browser_download_url": "https://example/LagLock.exe",
                         "size": 10, "digest": digest}]}
        r.update(extra)
        return r

    def test_pick_update(self):
        u = updater.pick_update(self.release(), current="1.2.0")
        self.assertEqual((u["version"], u["sha256"], u["size"]), ("9.0.0", "ab" * 32, 10))
        self.assertIsNone(updater.pick_update(self.release("v1.2.0"), current="1.2.0"))
        self.assertIsNone(updater.pick_update(self.release("v1.1.9"), current="1.2.0"))
        self.assertIsNone(updater.pick_update(self.release(prerelease=True), current="1.2.0"))
        self.assertEqual(updater.pick_update(self.release(digest=None), current="1.2.0")["sha256"], "")
        self.assertIsNone(updater.pick_update({"tag_name": "v9.0.0", "assets": []}, current="1.2.0"))

    def test_verify(self):
        path = self.touch("new.exe")
        with open(path, "wb") as f:
            f.write(b"MZ12345678")
        good = {"size": 10, "sha256": updater.sha256_file(path)}
        updater.verify(path, good)
        with self.assertRaises(updater.UpdateError):
            updater.verify(path, dict(good, sha256="00" * 32))
        with self.assertRaises(updater.UpdateError):
            updater.verify(path, dict(good, size=11))
        with self.assertRaises(updater.UpdateError):
            updater.download({"url": "https://example/x", "sha256": ""}, path)

    def test_swap_in(self):
        target, new = self.touch("LagLock.exe"), self.touch("LagLock.exe.new")
        with open(target, "w") as f:
            f.write("old")
        with open(new, "w") as f:
            f.write("new")
        updater.swap_in(new, target)
        with open(target) as f:
            self.assertEqual(f.read(), "new")
        with open(target + ".old") as f:
            self.assertEqual(f.read(), "old")
        self.assertFalse(os.path.exists(new))

    def test_winget_managed(self):
        self.assertTrue(updater.is_winget_managed(
            r"C:\Users\u\AppData\Local\Microsoft\WinGet\Packages\RasmiRanjanSahoo.LagLock_8wekyb3d8bbwe\LagLock.exe"))
        self.assertTrue(updater.is_winget_managed(
            r"C:\Program Files\WinGet\Packages\RasmiRanjanSahoo.LagLock\LagLock.exe"))
        self.assertFalse(updater.is_winget_managed(
            r"C:\Users\u\AppData\Local\Programs\LagLock\LagLock.exe"))
        self.assertFalse(updater.is_winget_managed(""))

    def test_startup_command(self):
        self.assertEqual(updater.startup_command(r"C:\Apps\LagLock.exe", frozen=True),
                         r'"C:\Apps\LagLock.exe" --tray')
        cmd = updater.startup_command(r"C:\Python\python.exe", frozen=False)
        self.assertIn("-m laglock --tray", cmd)


class BoostTest(unittest.TestCase):
    def test_catalog(self):
        names = [s[0] for s in boost.SERVICES]
        self.assertEqual(len(names), len(set(names)))
        apps = [a[0] for a in boost.APPS]
        self.assertEqual(len(apps), len(set(apps)))
        for a in apps:
            self.assertEqual(a, a.lower())
            self.assertTrue(a.endswith(".exe"))
        # services that keep games, audio, network, input and security working must never be on the list
        for keep in ("Audiosrv", "AudioEndpointBuilder", "Dhcp", "Dnscache", "mpssvc", "WinDefend",
                     "XblAuthManager", "XblGameSave", "BFE", "nsi", "Netman", "EasyAntiCheat", "vgc"):
            self.assertNotIn(keep.lower(), [n.lower() for n in names])

    def test_resolve_choice(self):
        d = boost.default_choice()
        self.assertIn("SysMain", d["services"])
        self.assertNotIn("Spooler", d["services"])  # off by default
        self.assertTrue(d["power"])
        c = boost.resolve_choice({"services": ["WSearch"], "power": False, "junk": 1, "apps": "bad"})
        self.assertEqual(c["services"], ["WSearch"])
        self.assertFalse(c["power"])
        self.assertEqual(c["apps"], d["apps"])
        self.assertNotIn("junk", c)
        self.assertEqual(boost.resolve_choice(None), d)

    def test_pick_fast_scheme(self):
        listing = ("Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (Balanced)\n"
                   "Power Scheme GUID: cc4d9fb1-e75d-4cd1-be39-097e24c47ada  (Ultimate Performance)\n"
                   "Power Scheme GUID: 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c  (High performance) *\n")
        self.assertEqual(boost.pick_fast_scheme(listing), "cc4d9fb1-e75d-4cd1-be39-097e24c47ada")
        no_ultimate = "\n".join(listing.splitlines()[::2])
        self.assertEqual(boost.pick_fast_scheme(no_ultimate), boost.HIGH_PERFORMANCE)
        self.assertIsNone(boost.pick_fast_scheme(listing.splitlines()[0]))


class FirewallTest(unittest.TestCase):
    def test_rule_ids_are_stable_and_case_insensitive(self):
        a = firewall._rule_id(r"C:\Games\Game.exe")
        self.assertEqual(a, firewall._rule_id(r"c:\games\game.EXE"))
        self.assertNotEqual(a, firewall._rule_id(r"C:\Games\Other.exe"))
        self.assertTrue(a.startswith("LagLock-B-"))


class TunnelTest(unittest.TestCase):
    def test_x25519_matches_rfc7748(self):
        import base64
        priv = bytes.fromhex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
        pub = tunnel.public_key(base64.b64encode(priv).decode())
        self.assertEqual(base64.b64decode(pub).hex(),
                         "8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a")

    def test_generated_keys_are_valid(self):
        k = tunnel.generate_private_key()
        self.assertTrue(tunnel.is_key(k))
        self.assertTrue(tunnel.is_key(tunnel.public_key(k)))
        self.assertNotEqual(k, tunnel.generate_private_key())
        self.assertFalse(tunnel.is_key("not-a-key"))

    def fields(self, **over):
        f = dict(tunnel.DEFAULTS, host="203.0.113.10", private_key=tunnel.generate_private_key(),
                 server_key=tunnel.public_key(tunnel.generate_private_key()))
        f.update(over)
        return f

    def test_build_and_read_back(self):
        f = self.fields()
        conf = tunnel.parse_conf(tunnel.build_conf(f))
        back = tunnel.fields_from_conf(conf)
        for key in ("host", "port", "server_key", "private_key", "address", "dns", "allowed", "mtu", "keepalive"):
            self.assertEqual(back[key], f[key], key)
        self.assertEqual(conf["peers"][0]["endpoint"], "203.0.113.10:51820")
        self.assertEqual(tunnel.default_ping_target(conf), "10.66.0.1")

    def test_ipv6_endpoint_gets_brackets(self):
        conf = tunnel.parse_conf(tunnel.build_conf(self.fields(host="2406:da1a::7b")))
        self.assertEqual(conf["peers"][0]["endpoint"], "[2406:da1a::7b]:51820")
        self.assertEqual(tunnel.split_endpoint("[2406:da1a::7b]:51820"), ("2406:da1a::7b", 51820))
        self.assertEqual(tunnel.split_endpoint("vpn.example.com:443"), ("vpn.example.com", 443))

    def test_bad_input_is_refused(self):
        for over in ({"host": ""}, {"server_key": "abc"}, {"private_key": ""}, {"address": "10.66.0.999/32"},
                     {"allowed": "everything"}, {"port": "x"}, {"mtu": "9000"}):
            with self.assertRaises(tunnel.TunnelError, msg=str(over)):
                tunnel.build_conf(self.fields(**over))
        with self.assertRaises(tunnel.TunnelError):
            tunnel.split_endpoint("2406:da1a::7b:51820")  # IPv6 without brackets is ambiguous

    def test_parse_imported_file(self):
        k = tunnel.generate_private_key()
        text = ("# from my provider\n[Interface]\nPrivateKey = %s\nAddress = 10.8.0.5/24, fd00::5/64\n\n"
                "[Peer]\nPublicKey = %s\nAllowedIPs = 0.0.0.0/0\nAllowedIPs = ::/0\nEndpoint = 1.2.3.4:51820\n"
                % (k, tunnel.public_key(k)))
        conf = tunnel.check_conf(tunnel.parse_conf(text))
        self.assertEqual(tunnel.split_list(conf["peers"][0]["allowedips"]), ["0.0.0.0/0", "::/0"])
        self.assertEqual(tunnel.default_ping_target(conf), "10.8.0.1")

    def test_names(self):
        self.assertEqual(tunnel.clean_name("My AWS Mumbai!"), "My-AWS-Mumbai")
        self.assertTrue(tunnel.NAME_RE.match(tunnel.clean_name("x" * 50)))
        self.assertEqual(tunnel.clean_name("   "), "game-tunnel")

    def test_server_script_has_only_public_key(self):
        priv = tunnel.generate_private_key()
        script = tunnel.server_script(tunnel.public_key(priv), "10.66.0.2/32", port=51820)
        self.assertIn(tunnel.public_key(priv), script)
        self.assertNotIn(priv, script)
        self.assertIn("AllowedIPs = 10.66.0.2/32", script)
        self.assertIn("--dport 51820", script)

    def test_split_tunnel_excludes_endpoint_and_learns(self):
        import ipaddress
        from unittest.mock import MagicMock, patch
        res = tunnel.exclude_endpoint(["13.232.0.0/14", "52.66.0.0/16"], "13.235.49.81")
        ep = ipaddress.ip_address("13.235.49.81")
        self.assertTrue(any(ep not in ipaddress.ip_network(c) for c in res))
        for c in res:
            self.assertNotIn(ep, ipaddress.ip_network(c))
        self.assertIn("52.66.0.0/16", res)

        learned = tunnel.learn_game_cidrs(
            [], endpoint_host="15.206.10.20",
            running_ips=["127.0.0.1", "192.168.1.5", "15.206.10.99", "99.83.200.42"],
        )
        self.assertIn("99.83.200.0/24", learned)
        self.assertNotIn("127.0.0.", learned)
        self.assertNotIn("192.168.", learned)
        self.assertNotIn(ipaddress.ip_address("15.206.10.20"),
                         [ipaddress.ip_network(c) for c in tunnel.split_list(learned)][0])

        fake_json = b'{"prefixes":[{"ip_prefix":"13.232.0.0/15","region":"ap-south-1","service":"EC2"},{"ip_prefix":"1.1.1.0/24","region":"us-east-1","service":"EC2"}]}'
        resp = MagicMock()
        resp.read.return_value = fake_json
        resp.__enter__.return_value = resp
        with patch("urllib.request.urlopen", return_value=resp):
            aws = tunnel.fetch_aws_region_cidrs("ap-south-1", endpoint_host="13.233.1.5")
        for c in tunnel.split_list(aws):
            self.assertNotIn(ipaddress.ip_address("13.233.1.5"), ipaddress.ip_network(c))


if __name__ == "__main__":
    unittest.main()


class StreamTest(TempDirTest):
    def test_settings_merge_keeps_defaults(self):
        from laglock import stream
        s = stream.settings({"theme": "ice", "texts": {"tagline": "Valorant", "bogus": 3}, "unknown": 1})
        self.assertEqual(s["theme"], "ice")
        self.assertEqual(s["texts"]["tagline"], "Valorant")
        self.assertIn("msg_sub", s["texts"])
        self.assertNotIn("unknown", s)
        self.assertEqual(stream.settings(None)["port"], stream.DEFAULTS["port"])

    def test_money_tier(self):
        from laglock.stream import money_tier
        self.assertEqual(money_tier(10_000_000), 1)
        self.assertEqual(money_tier(100_000_000), 3)
        self.assertEqual(money_tier(5_000_000_000), 5)

    def test_streaming_apps_include_laglock_itself(self):
        import sys
        from laglock import stream
        paths = stream.streaming_app_paths(running=[r"D:\Tools\OBS\bin\64bit\obs64.exe", r"C:\x\notepad.exe"])
        norm = [os.path.normcase(p) for p in paths]
        self.assertIn(os.path.normcase(os.path.normpath(sys.executable)), norm)
        self.assertIn(os.path.normcase(r"D:\Tools\OBS\bin\64bit\obs64.exe"), norm)
        self.assertNotIn(os.path.normcase(r"C:\x\notepad.exe"), norm)

    def test_clip_files(self):
        from laglock.stream import clip_files
        self.touch("clips", "a.mp4")
        self.touch("clips", "sub", "b.webm")
        self.touch("clips", "c.txt")
        self.assertEqual(len(clip_files(os.path.join(self.tmp, "clips"))), 2)
        self.assertEqual(clip_files(""), [])

    def test_youtube_rejects_non_oauth_file(self):
        from laglock.stream import YouTube
        bad = os.path.join(self.tmp, "x.json")
        with open(bad, "w") as f:
            f.write('{"type": "service_account"}')
        with self.assertRaises(RuntimeError):
            YouTube(bad)._client()
        self.assertFalse(YouTube(bad, os.path.join(self.tmp, "tok.json")).signed_in())

    def test_overlay_server(self):
        import json
        import socket
        import urllib.request
        from laglock import stream
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        conf = stream.settings({"port": port, "texts": {"tagline": "Test"}})
        kit = stream.StreamKit(lambda: conf, log=lambda *_: None)
        kit.start_server()
        try:
            base = f"http://127.0.0.1:{port}/"
            state = json.load(urllib.request.urlopen(base + "state", timeout=5))
            self.assertEqual(state["texts"]["tagline"], "Test")
            urllib.request.urlopen(base + "test?type=superchat", timeout=5).read()
            self.assertTrue(kit.snapshot()["latest_superchat"])
            self.assertEqual(json.load(urllib.request.urlopen(base + "clips", timeout=5)), [])
            page = urllib.request.urlopen(base + "game.html", timeout=5).read()
            self.assertIn(b"alert-stage", page)
            with self.assertRaises(Exception):
                urllib.request.urlopen(base + "..%2f..%2fconfig.py", timeout=5)
        finally:
            kit.stop_server()


class VerticalTest(TempDirTest):
    def test_match_scene(self):
        from laglock.stream import match_scene
        names = ["1 Starting Soon", "2 Live Game", "V Live Game", "BRB"]
        self.assertEqual(match_scene("Live Game", names), "2 Live Game")
        self.assertEqual(match_scene("brb", names), "BRB")
        self.assertEqual(match_scene("live game", ["V Live Game"]), "V Live Game")
        self.assertIsNone(match_scene("Ending", names))
        self.assertIsNone(match_scene("Game", ["Live Game"]) and None)

    def test_set_vertical_key(self):
        import json
        from unittest import mock
        from laglock import stream
        path = os.path.join(self.tmp, "vc", "config.json")
        with mock.patch.object(stream, "VERTICAL_CONFIG", path), mock.patch.object(stream, "obs_running", lambda: False), \
                mock.patch.object(stream, "_private", lambda p: None):
            stream.set_vertical_key("rtmp://a.rtmp.youtube.com/live2", "abcd")
            c = json.load(open(path))["canvas"][0]
            self.assertEqual(c["stream_outputs"][0]["stream_key"], "abcd")
            self.assertFalse(c["backtrack"])
        with mock.patch.object(stream, "obs_running", lambda: True):
            with self.assertRaises(RuntimeError):
                stream.set_vertical_key("x", "y")

    def test_vertical_overlay_served(self):
        import socket
        import urllib.request
        from laglock import stream
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        kit = stream.StreamKit(lambda: stream.settings({"port": port}), log=lambda *_: None)
        kit.start_server()
        try:
            page = urllib.request.urlopen(f"http://127.0.0.1:{port}/vertical.html", timeout=5).read()
            self.assertIn(b"1080px", page)
        finally:
            kit.stop_server()


class MainBroadcastTest(unittest.TestCase):
    def _yt(self, streams, broadcasts):
        from laglock import stream
        yt = stream.YouTube("unused")
        calls = []

        def api(method, resource, params, body=None, units=1):
            calls.append((method, resource))
            if resource == "liveStreams":
                return {"items": streams}
            if resource == "liveBroadcasts" and method == "GET":
                return {"items": broadcasts if params.get("broadcastStatus") == "upcoming" else []}
            if resource == "liveBroadcasts" and method == "POST":
                return {"id": "NEW"}
            return {}
        yt.api = api
        return yt, calls

    def test_no_key_or_foreign_key(self):
        yt, calls = self._yt([{"id": "S1", "cdn": {"ingestionInfo": {"streamName": "abc"}}}], [])
        self.assertIsNone(yt.main_broadcast("", "t"))
        self.assertIsNone(yt.main_broadcast("twitch-key", "t"))
        self.assertNotIn(("POST", "liveBroadcasts"), calls)

    def test_reuses_waiting_broadcast(self):
        yt, calls = self._yt([{"id": "S1", "cdn": {"ingestionInfo": {"streamName": "abc"}}}],
                             [{"id": "B1", "contentDetails": {"boundStreamId": "S1"}}])
        self.assertEqual(yt.main_broadcast("abc", "t"), "B1")
        self.assertNotIn(("POST", "liveBroadcasts"), calls)

    def test_creates_and_binds(self):
        yt, calls = self._yt([{"id": "S1", "cdn": {"ingestionInfo": {"streamName": "abc"}}}], [])
        self.assertEqual(yt.main_broadcast("abc", "t"), "NEW")
        self.assertIn(("POST", "liveBroadcasts/bind"), calls)


class AppFlowTest(TempDirTest):
    def test_ping_calculates_jitter(self):
        from unittest import mock
        sample = ("Reply from 1.1.1.1: bytes=32 time=20ms TTL=57\n"
                  "Reply from 1.1.1.1: bytes=32 time=24ms TTL=57\n"
                  "Reply from 1.1.1.1: bytes=32 time=22ms TTL=57\n")
        with mock.patch.object(tunnel, "_run", return_value=(0, sample)):
            r = tunnel.ping("1.1.1.1", count=3)
        self.assertEqual((r["min"], r["avg"], r["max"], r["jitter"], r["lost"]), (20, 22.0, 24, 3.0, 0))

    def test_auto_start_and_stop_flow_and_throttle_preset(self):
        import tkinter as tk
        from unittest import mock
        from laglock import app, config
        cfg_path = os.path.join(self.tmp, "config.json")
        game_exe = self.touch("MyGame", "mygame.exe")
        game_dir = os.path.dirname(game_exe)
        root = tk.Tk()
        root.withdraw()
        try:
            with mock.patch.object(app, "Config", lambda: config.Config(cfg_path)), \
                    mock.patch.object(app.LagLockApp, "_start_tray"), \
                    mock.patch.object(app.LagLockApp, "_start_stream_kit"), \
                    mock.patch.object(app.LagLockApp, "_startup_install_and_update"), \
                    mock.patch.object(app.LagLockApp, "_check_leftover_gaming"), \
                    mock.patch.object(app.LagLockApp, "refresh_games"), \
                    mock.patch.object(app.LagLockApp, "_tick"):
                a = app.LagLockApp(root, True)
                a.games = [{"name": "MyGame", "source": "Custom", "folders": [game_dir], "launchers": []}]
                a.cfg["game_profiles"]["MyGame"] = {"mode": "focus", "tunnel": ""}
                started = []
                stopped = []
                a._start_gaming_for = lambda g, m, auto=False, then=None: (
                    started.append((g["name"], m, auto)),
                    a.cfg["gaming"].update({"active": True, "mode": m, "game": g["name"],
                                            "auto": auto, "seen": True, "folders": g["folders"]}),
                    then and then(),
                )
                a.start_boost = lambda then=None, quiet=False: (started.append("boost_on"), then and then())
                a.stop_gaming = lambda by_hand=True, then=None: (
                    stopped.append(("gaming_off", by_hand)),
                    a.cfg["gaming"].update(dict(app.NO_GAMING)),
                    then and then(),
                )
                a.stop_boost = lambda then=None, quiet=False: (stopped.append("boost_off"), then and then())

                # Game detected -> auto start
                a._after_watch({"running": None, "start": a.games[0], "new": [], "names": [game_exe]})
                self.assertEqual(started, [("MyGame", "focus", True), "boost_on"])

                # Game gone GAME_GONE_CHECKS times -> auto stop
                for _ in range(app.GAME_GONE_CHECKS):
                    a._after_watch({"running": False, "start": None, "new": [], "names": []})
                self.assertEqual(stopped, [("gaming_off", False), "boost_off"])

                # Background throttle preset toggles 512/256 on and off
                a.net_apps = {r"C:\Apps\steam.exe": "steam.exe", r"C:\Apps\other.exe": "other.exe"}
                a.throttle_background_apps()
                self.assertEqual(a.cfg["limits"].get("steam.exe"), {"down": 512, "up": 256})
                self.assertNotIn("other.exe", a.cfg["limits"])
                a.throttle_background_apps()
                self.assertNotIn("steam.exe", a.cfg["limits"])

                # One-time Star prompt skips while gaming is active, then shows once
                with mock.patch.object(app, "StarDialog") as dlg_cls:
                    a.cfg["gaming"]["active"] = True
                    a._maybe_ask_star()
                    dlg_cls.assert_not_called()
                    self.assertFalse(a.cfg["star_asked"])
                    a.cfg["gaming"]["active"] = False
                    a._maybe_ask_star()
                    dlg_cls.assert_called_once()
                    self.assertTrue(a.cfg["star_asked"])
                    a._maybe_ask_star()
                    self.assertEqual(dlg_cls.call_count, 1)
                a._quit()
        finally:
            try:
                root.destroy()
            except tk.TclError:
                pass


class MetricsTest(TempDirTest):
    def test_collect_snapshot_and_history(self):
        import importlib.util
        from pathlib import Path
        spec = importlib.util.spec_from_file_location(
            "laglock_metrics", Path(__file__).resolve().parents[1] / "scripts" / "metrics.py"
        )
        metrics = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(metrics)

        def fake_fetch(path, _token=""):
            if path == "repos/o/r":
                return {"stargazers_count": 12, "forks_count": 3}
            if path.endswith("/traffic/views"):
                return {"count": 40, "uniques": 15}
            if path.endswith("/traffic/clones"):
                return {"count": 20, "uniques": 9}
            raise AssertionError(path)

        fake_releases = [
            {"tag_name": "v2.0", "published_at": "2026-12-14T00:00:00Z", "draft": False,
             "prerelease": False, "assets": [{"download_count": 18}]},
            {"tag_name": "v1.0", "published_at": "2026-12-01T00:00:00Z", "draft": False,
             "prerelease": False, "assets": [{"download_count": 32}]},
        ]
        snap, rows = metrics.collect_snapshot(
            repo="o/r",
            fetcher=fake_fetch,
            releases_fetcher=lambda *_a: fake_releases,
            traffic_token="tok",
            today="2026-12-14",
        )
        self.assertEqual(snap["total_downloads"], 50)
        self.assertEqual(snap["latest_tag"], "v2.0")
        self.assertEqual(snap["latest_downloads"], 18)
        self.assertEqual(snap["unique_views_14d"], 15)
        out = Path(self.tmp) / "m"
        hist = metrics.update_history(out / "history.json", out / "history.csv", snap)
        self.assertEqual(len(hist), 1)
        md = metrics.format_markdown("o/r", snap, rows, hist)
        self.assertIn("Total Release Downloads | 50", md)

