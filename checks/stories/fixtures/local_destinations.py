"""Observe outbound destinations in the isolated node's network namespace for US-46."""
import ipaddress
import json
import re
import subprocess
import sys


def endpoint(value):
    transport, host, port = value.split("/")
    address = ipaddress.ip_address(host)
    if address.is_global or address.is_multicast or address.is_unspecified:
        raise ValueError("a local-only service needs a concrete local address")
    if transport not in ("tcp", "udp") or not 0 < int(port) <= 65535:
        raise ValueError("expected tcp/IP/PORT or udp/IP/PORT")
    return transport, address, int(port)


def observe(action, table, endpoints):
    if not re.fullmatch(r"mplocal_[0-9a-f]{16}", table):
        raise ValueError("invalid observation table")
    if action == "stop":
        subprocess.run(["nft", "delete", "table", "inet", table], check=True)
        return
    if not endpoints or len(set(endpoints)) != len(endpoints):
        raise ValueError("supply the model endpoint first, then distinct supporting services")
    parsed = [endpoint(value) for value in endpoints]
    if action == "start":
        # Observe the original direction, including traffic through an existing connection.
        # Service responses on incoming API/SSH connections travel in the reply direction.
        rules = [f"create table inet {table}", f"add counter inet {table} unexpected",
                 f"add chain inet {table} output {{ type filter hook output priority 0; policy accept; }}",
                 f"add rule inet {table} output ct direction reply return"]
        for i, (protocol, address, port) in enumerate(parsed):
            family = "ip" if address.version == 4 else "ip6"
            rules.extend([f"add counter inet {table} seen{i}",
                          f"add rule inet {table} output {family} daddr {address} {protocol} dport {port} counter name seen{i} return"])
        for family, addr_type in [("ip", "ipv4_addr"), ("ip6", "ipv6_addr")]:
            rules.extend([f"add set inet {table} other_{family} {{ type {addr_type}; flags dynamic; size 4096; }}",
                          f"add rule inet {table} output meta nfproto {'ipv4' if family == 'ip' else 'ipv6'} counter name unexpected add @other_{family} {{ {family} daddr }}"])
        subprocess.run(["nft", "-f", "-"], input="\n".join(rules)+"\n", text=True, check=True)
        return
    if action != "check":
        raise ValueError("expected start, check or stop")
    rows = json.loads(subprocess.check_output(["nft", "-j", "list", "table", "inet", table]))["nftables"]
    counters = {r["counter"]["name"]: r["counter"]["packets"] for r in rows if "counter" in r}
    for i, service in enumerate(endpoints):
        print(f"{service}  {counters[f'seen{i}']} packets")
    if counters["unexpected"]:
        others = [str(v) for r in rows if "set" in r for v in r["set"].get("elem", [])]
        raise ValueError(f"{counters['unexpected']} unexpected outbound packets; destinations: {', '.join(others)}")
    if not counters["seen0"]:
        raise ValueError("no traffic observed to the declared local model endpoint")


if __name__ == "__main__":
    try:
        observe(sys.argv[1], sys.argv[2], sys.argv[3:])
    except (ValueError, subprocess.CalledProcessError, OSError, KeyError) as exc:
        sys.exit(str(exc))
