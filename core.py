import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

import boto3
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(HERE, "config.json")
CF = "https://api.cloudflare.com/client/v4"
EMPTY = {"telegram_token": "", "admin_ids": [], "cloudflare_token": "",
         "domains": {}, "accounts": {}, "servers": {}}
zones = {}


def load():
    conf = json.loads(json.dumps(EMPTY))
    if os.path.exists(CONF):
        with open(CONF) as f:
            conf.update(json.load(f))
    return conf


def save(conf):
    tmp = CONF + ".tmp"
    with open(tmp, "w") as f:
        json.dump(conf, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONF)


def skey(s):
    return f"{s['acc']}/{s['region']}/{s['name']}"


def host_owner(conf, host):
    return next((k for k, v in conf["servers"].items() if v == host), None)


def domain_of(conf, host):
    hits = [d for d in conf["domains"] if host == d or host.endswith("." + d)]
    return max(hits, key=len) if hits else None


def cf_call(conf, domain, method, path, **kw):
    token = conf["domains"][domain].get("token") or conf["cloudflare_token"]
    r = requests.request(method, CF + path, timeout=30,
                         headers={"Authorization": f"Bearer {token}"}, **kw)
    r.raise_for_status()
    return r.json()["result"]


def zone_id(conf, domain):
    if domain not in zones:
        res = cf_call(conf, domain, "GET", "/zones", params={"name": domain})
        zones[domain] = res[0]["id"]
    return zones[domain]


def get_record(conf, host):
    d = domain_of(conf, host)
    res = cf_call(conf, d, "GET", f"/zones/{zone_id(conf, d)}/dns_records",
                  params={"type": "A", "name": host})
    return res[0] if res else None


def current_dns(conf, host):
    try:
        rec = get_record(conf, host)
    except Exception:
        return "?"
    return rec["content"] if rec else "-"


def set_dns(conf, host, ip):
    d = domain_of(conf, host)
    base = f"/zones/{zone_id(conf, d)}/dns_records"
    rec = get_record(conf, host)
    if rec:
        cf_call(conf, d, "PATCH", f"{base}/{rec['id']}", json={"content": ip})
    else:
        cf_call(conf, d, "POST", base, json={"type": "A", "name": host,
                                             "content": ip, "ttl": 1, "proxied": False})


def lightsail(conf, acc, region):
    a = conf["accounts"][acc]
    return boto3.client("lightsail", region_name=region,
                        aws_access_key_id=a["access_key"],
                        aws_secret_access_key=a["secret_key"])


def load_servers(conf, acc):
    regions = conf["accounts"][acc].get("regions") or \
        boto3.session.Session().get_available_regions("lightsail")
    failed = []

    def one(region):
        try:
            items = lightsail(conf, acc, region).get_instances()["instances"]
        except Exception as e:
            failed.append(e)
            return []
        return [{"acc": acc, "region": region, "name": i["name"],
                 "ip": i.get("publicIpAddress", "-")} for i in items]

    with ThreadPoolExecutor(8) as ex:
        found = [s for part in ex.map(one, regions) for s in part]
    if len(failed) == len(regions):
        raise RuntimeError(f"اتصال به AWS ناموفق بود: {failed[0]}")

    for s in found:
        host = conf["servers"].get(skey(s), "")
        s["host"] = host
        s["dns"] = current_dns(conf, host) if host else "-"
    return sorted(found, key=lambda s: (s["region"], s["name"]))


def rotate(conf, s, host):
    if not domain_of(conf, host):
        raise RuntimeError(f"دامنه {host} در تنظیمات نیست")
    ls = lightsail(conf, s["acc"], s["region"])
    old = next((x for x in ls.get_static_ips()["staticIps"]
                if x.get("attachedTo") == s["name"]), None)
    new_name = f"{s['name']}-{int(time.time())}"

    if old:
        ls.detach_static_ip(staticIpName=old["name"])
    ls.allocate_static_ip(staticIpName=new_name)
    ls.attach_static_ip(staticIpName=new_name, instanceName=s["name"])
    ip = ls.get_static_ip(staticIpName=new_name)["staticIp"]["ipAddress"]
    try:
        set_dns(conf, host, ip)
    except Exception as e:
        raise RuntimeError(f"آی‌پی جدید {ip} وصل شد ولی DNS خطا داد: {e}")
    finally:
        if old:
            ls.release_static_ip(staticIpName=old["name"])
    return ip


def check_telegram(token):
    r = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=15)
    r.raise_for_status()
    return r.json()["result"]["username"]


def check_cloudflare(token):
    r = requests.get(CF + "/user/tokens/verify", timeout=15,
                     headers={"Authorization": f"Bearer {token}"})
    r.raise_for_status()
    return r.json()["result"]["status"]


def check_aws(key, secret):
    sts = boto3.client("sts", region_name="us-east-1",
                       aws_access_key_id=key, aws_secret_access_key=secret)
    return sts.get_caller_identity()["Account"]
