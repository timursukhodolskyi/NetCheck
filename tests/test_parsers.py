import unittest

from tests.helpers import fixture, fixture_json  # noqa: F401  (настраивает sys.path)
from netcheck import parsers


class PingParserTest(unittest.TestCase):
    def test_macos_ok(self):
        r = parsers.parse_ping_output(fixture("ping_macos_ok.txt"), count=4)
        self.assertEqual(r["ip"], "3.66.90.156")
        self.assertEqual(r["samples"], [33.412, 32.981, 35.204, 33.050])
        self.assertEqual(r["recv"], 4)
        self.assertEqual(r["summary"]["avg"], 33.662)
        self.assertIsNone(r["error"])

    def test_macos_loss_and_duplicates(self):
        r = parsers.parse_ping_output(fixture("ping_macos_loss.txt"), count=5)
        self.assertEqual(r["sent"], 5)
        self.assertEqual(r["recv"], 3)  # дубликат (DUP!) не считается вторым ответом
        self.assertEqual(r["samples"], [9.112, None, 10.404, None, 9.881])

    def test_macos_unknown_host(self):
        r = parsers.parse_ping_output(fixture("ping_macos_unknown.txt"), count=4)
        self.assertEqual(r["recv"], 0)
        self.assertIn("DNS", r["error"])

    def test_macos_no_reply(self):
        r = parsers.parse_ping_output(fixture("ping_macos_noreply.txt"), count=4)
        self.assertEqual(r["sent"], 4)
        self.assertEqual(r["samples"], [None, None, None, None])

    def test_linux_seq_starts_at_one(self):
        r = parsers.parse_ping_output(fixture("ping_linux_ok.txt"), count=4)
        self.assertEqual(r["ip"], "3.66.90.29")
        self.assertEqual(r["samples"], [32.2, 32.5, None, 32.4])

    def test_linux_unreachable(self):
        r = parsers.parse_ping_output(fixture("ping_linux_unreachable.txt"), count=2)
        self.assertEqual(r["recv"], 0)
        self.assertIn("Unreachable", r["error"])

    def test_busybox(self):
        r = parsers.parse_ping_output(fixture("ping_busybox.txt"), count=2)
        self.assertEqual(r["samples"], [12.345, 12.901])

    def test_line_events(self):
        self.assertEqual(parsers.parse_ping_line("Request timeout for icmp_seq 7"), ("timeout", 7))
        ev = parsers.parse_ping_line("64 bytes from 1.1.1.1: icmp_seq=3 ttl=57 time=9.5 ms")
        self.assertEqual(ev[:3], ("reply", 3, 9.5))
        self.assertEqual(parsers.parse_ping_line("PING 1.1.1.1 (1.1.1.1): 56 data bytes"), ("header", "1.1.1.1"))
        self.assertIsNone(parsers.parse_ping_line("--- 1.1.1.1 ping statistics ---"))


class TracerouteTest(unittest.TestCase):
    def test_macos(self):
        hops = parsers.parse_traceroute(fixture("traceroute_macos.txt"))
        self.assertEqual([h["hop"] for h in hops], [1, 2, 3, 4, 5, 6])
        self.assertEqual(hops[0]["ips"], ["192.168.1.1"])
        self.assertEqual(len(hops[0]["rtts"]), 3)
        self.assertEqual(hops[2]["timeouts"], 3)
        self.assertEqual(hops[2]["loss"], 100)
        self.assertEqual(hops[3]["ips"], ["195.24.150.17", "195.24.150.21"])
        self.assertEqual(len(hops[3]["rtts"]), 3)

    def test_linux_partial(self):
        hops = parsers.parse_traceroute(fixture("traceroute_linux.txt"))
        self.assertEqual(hops[1]["timeouts"], 1)
        self.assertEqual(hops[1]["rtts"], [1.12, 1.33])
        self.assertEqual(hops[-1]["ips"], ["1.1.1.1"])


class RouteDnsIfaceTest(unittest.TestCase):
    def test_route_get(self):
        self.assertEqual(parsers.parse_route_get(fixture("route_get_default_macos.txt")),
                         {"gateway": "192.168.1.1", "interface": "en0"})

    def test_ip_route(self):
        self.assertEqual(parsers.parse_ip_route(fixture("ip_route_linux.txt")),
                         {"gateway": "172.17.0.1", "interface": "eth0"})
        self.assertEqual(parsers.parse_ip_route("")["gateway"], None)

    def test_netstat(self):
        self.assertEqual(parsers.parse_netstat_rn(fixture("netstat_rn_macos.txt")),
                         {"gateway": "192.168.0.1", "interface": "en0"})

    def test_scutil_skips_mdns_and_scoped_domains(self):
        self.assertEqual(parsers.parse_scutil_dns(fixture("scutil_dns.txt")), ["192.168.1.1", "2a02:2378::1"])

    def test_hardware_ports(self):
        self.assertEqual(parsers.parse_hardware_ports(fixture("networksetup_ports.txt")),
                         {"en0": "Ethernet", "en1": "Wi-Fi", "bridge0": "Thunderbolt Bridge"})

    def test_ifconfig(self):
        r = parsers.parse_ifconfig(fixture("ifconfig_en0.txt"))
        self.assertEqual(r["mtu"], 1500)
        self.assertEqual(r["ipv4"], ["192.168.1.23"])
        self.assertEqual(r["ipv6"], ["2a02:2378:1234:5678:10b1:22ff:fe33:4455"])  # link-local fe80 отброшен
        self.assertEqual(r["status"], "active")


class WifiTest(unittest.TestCase):
    def test_channel_formats(self):
        self.assertEqual(parsers.parse_channel("149 (5GHz, 80MHz)"), (149, "5", 80))
        self.assertEqual(parsers.parse_channel("6 (2GHz, 20MHz)"), (6, "2.4", 20))
        self.assertEqual(parsers.parse_channel("37 (6GHz, 160MHz)"), (37, "6", 160))
        self.assertEqual(parsers.parse_channel(36), (36, "5", None))
        self.assertEqual(parsers.parse_channel("149,80"), (149, "5", 80))
        self.assertEqual(parsers.parse_channel("44 (5 GHz, 40 MHz)"), (44, "5", 40))
        self.assertEqual(parsers.parse_channel(None), (None, None, None))
        self.assertEqual(parsers.parse_channel("нет"), (None, None, None))

    def test_signal_noise(self):
        self.assertEqual(parsers.parse_signal_noise("-58 dBm / -92 dBm"), (-58, -92))
        self.assertEqual(parsers.parse_signal_noise("-71 dBm / 0 dBm"), (-71, None))  # «0» = неизвестно
        self.assertEqual(parsers.parse_signal_noise("-60 dBm"), (-60, None))
        self.assertEqual(parsers.parse_signal_noise(None), (None, None))

    def test_macos14_json_redacted(self):
        w = parsers.parse_airport_json(fixture("airport_macos14.json"))
        self.assertTrue(w["available"] and w["connected"])
        self.assertEqual(w["interface"], "en0")
        self.assertTrue(w["redacted"])
        self.assertEqual((w["channel"], w["band"], w["width"]), (149, "5", 80))
        self.assertEqual((w["rssi"], w["noise"], w["snr"]), (-58, -92, 34))
        self.assertEqual(w["tx_rate"], 866)
        self.assertEqual(w["security"], "wpa2 personal")
        self.assertEqual(len(w["neighbors"]), 4)
        self.assertIsNone(w["neighbors"][0]["snr"])

    def test_macos12_json_int_channel(self):
        w = parsers.parse_airport_json(fixture_json("airport_macos12.json"))
        self.assertEqual(w["ssid"], "HomeNet")
        self.assertFalse(w["redacted"])
        self.assertEqual((w["channel"], w["band"], w["width"]), (6, "2.4", 20))
        self.assertEqual(w["tx_rate"], 144)
        self.assertEqual(len(w["neighbors"]), 4)  # ключ spairport_airport_other_local_wireless_networks

    def test_wifi_off(self):
        w = parsers.parse_airport_json(fixture("airport_macos15_off.json"))
        self.assertTrue(w["available"])
        self.assertFalse(w["connected"])
        self.assertEqual(w["status"], "off")

    def test_partial_fields(self):
        w = parsers.parse_airport_json(fixture("airport_macos15_partial.json"))
        self.assertEqual((w["channel"], w["band"], w["width"]), (37, "6", 160))
        self.assertIsNone(w["rssi"])
        self.assertIsNone(w["tx_rate"])

    def test_garbage(self):
        self.assertEqual(parsers.parse_airport_json("{не json"), {"available": False, "error": "некорректный JSON от system_profiler"})
        self.assertEqual(parsers.parse_airport_json({}), {"available": False})
        self.assertEqual(parsers.parse_airport_json([]), {"available": False})

    def test_text_format(self):
        w = parsers.parse_airport_text(fixture("airport_text_macos13.txt"))
        self.assertTrue(w["connected"])
        self.assertEqual(w["ssid"], "HomeNet_5G")
        self.assertEqual((w["channel"], w["band"], w["width"]), (44, "5", 80))
        self.assertEqual((w["rssi"], w["noise"]), (-51, -94))
        self.assertEqual(w["tx_rate"], 1200)
        self.assertEqual([n["ssid"] for n in w["neighbors"]], ["Neighbor", "Cafe Free"])
        self.assertEqual(w["neighbors"][1]["band"], "2.4")


class NetworkQualityTest(unittest.TestCase):
    def test_macos12_minimal_json(self):
        r = parsers.parse_networkquality(fixture("nq_macos12.json"))
        self.assertEqual(r["format"], "json")
        self.assertAlmostEqual(r["dl_mbps"], 181.37, places=2)
        self.assertAlmostEqual(r["ul_mbps"], 26.85, places=2)
        self.assertEqual(r["rpm"], 1203)
        self.assertIsNone(r["base_rtt_ms"])
        self.assertAlmostEqual(r["loaded_latency_ms"], 49.9, places=1)  # из RPM

    def test_macos13_full_json(self):
        r = parsers.parse_networkquality(fixture("nq_macos13.json"))
        self.assertEqual(r["base_rtt_ms"], 20.5)
        self.assertEqual(r["idle_latency_ms"], 21.5)
        self.assertEqual(r["loaded_latency_ms"], 85.0)  # медиана foreign+self
        self.assertEqual(r["rpm"], 541)
        self.assertEqual(r["endpoint"], "fra1-edge-bx-002.aaplimg.com")
        self.assertEqual(r["interface"], "en0")

    def test_macos14_sequential(self):
        r = parsers.parse_networkquality(fixture("nq_macos14_sequential.json"))
        self.assertEqual((r["dl_rpm"], r["ul_rpm"]), (421, 804))
        self.assertEqual(r["dl_loaded_latency_ms"], 147.5)
        self.assertEqual(r["ul_loaded_latency_ms"], 67.5)

    def test_text_formats(self):
        r = parsers.parse_networkquality(fixture("nq_text_macos12.txt"))
        self.assertEqual((r["format"], r["dl_mbps"], r["ul_mbps"], r["rpm"], r["rating"]), ("text", 251.38, 23.51, 723, "Medium"))
        self.assertEqual(r["dl_flows"], 12)
        r = parsers.parse_networkquality(fixture("nq_text_macos15.txt"))
        self.assertEqual(r["dl_mbps"], 1214.0)  # Gbps → Мбит/с
        self.assertEqual(r["loaded_latency_ms"], 126.8)
        self.assertEqual(r["idle_latency_ms"], 19.9)

    def test_error_and_noise(self):
        r = parsers.parse_networkquality(fixture("nq_error.txt"))
        self.assertIsNone(r["dl_mbps"])
        self.assertIn("offline", r["error"])
        r = parsers.parse_networkquality(fixture("nq_json_with_warning.txt"))
        self.assertEqual((r["dl_mbps"], r["rpm"]), (51.2, 300))
        self.assertEqual(parsers.parse_networkquality("")["error"], "пустой вывод")


class MiscTest(unittest.TestCase):
    def test_cf_trace(self):
        kv = parsers.parse_kv_lines(fixture("cf_trace.txt"))
        self.assertEqual((kv["ip"], kv["colo"], kv["loc"]), ("91.200.80.17", "KBP", "UA"))

    def test_server_timing(self):
        st = parsers.parse_server_timing(fixture("cf_server_timing.txt"))
        self.assertEqual(st["rtt"], 9822.0)
        self.assertEqual(st["min_rtt"], 9769.0)
        self.assertEqual(st["cfSpeedEdge_dur"], 3.0)
        self.assertEqual(st["proto"], "TCP")

    def test_sw_vers(self):
        self.assertEqual(parsers.parse_sw_vers(fixture("sw_vers.txt"))["ProductVersion"], "15.1")


if __name__ == "__main__":
    unittest.main()
