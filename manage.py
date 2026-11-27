import getpass
import re
import sys

import core


def ask(label, default="", secret=False):
    hint = " [Enter = keep]" if default else ""
    reader = getpass.getpass if secret else input
    return reader(f"{label}{hint}: ").strip() or default


def yes(label):
    return input(f"{label} [y/N] ").strip().lower() == "y"


def attempt(fn, *args):
    try:
        return fn(*args)
    except Exception as e:
        print("  failed:", re.sub(r"https?://\S+", "<url>", str(e)) or type(e).__name__)
        return None


def ask_checked(label, check, default="", secret=True):
    while True:
        value = ask(label, default, secret)
        if not value:
            print("  required")
            continue
        result = attempt(check, value)
        if result is not None:
            print("  ok:", result)
            return value
        if yes("  keep it anyway?"):
            return value


def add_domain(conf, name):
    conf["domains"].setdefault(name, {})
    if attempt(core.zone_id, conf, name) is None:
        print("  zone not found with this token, check the token's zone access")
    core.save(conf)


def add_account(conf, name):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        print("  use letters, digits, - and _ only")
        return
    old = conf["accounts"].get(name, {})
    while True:
        key = ask("  Access key id", old.get("access_key", ""))
        secret = ask("  Secret access key", old.get("secret_key", ""), secret=True)
        account_id = attempt(core.check_aws, key, secret)
        if account_id is not None:
            print("  ok: aws account", account_id)
            break
        if yes("  keep it anyway?"):
            break
    regions = ask("  Regions, comma separated (Enter = scan all)", ",".join(old.get("regions", [])))
    entry = {"access_key": key, "secret_key": secret}
    if regions:
        entry["regions"] = [r.strip() for r in regions.split(",") if r.strip()]
    conf["accounts"][name] = entry
    core.save(conf)


def cmd_setup():
    conf = core.load()
    print("Telegram bot (create one with @BotFather)")
    conf["telegram_token"] = ask_checked("Bot token", core.check_telegram, conf["telegram_token"])
    while True:
        raw = ask("Your numeric Telegram id, comma separated (ask @userinfobot)",
                  ",".join(map(str, conf["admin_ids"])))
        try:
            conf["admin_ids"] = [int(x) for x in raw.split(",") if x.strip()]
            if conf["admin_ids"]:
                break
        except ValueError:
            pass
        print("  enter numbers only")
    print("\nCloudflare")
    conf["cloudflare_token"] = ask_checked("API token", core.check_cloudflare, conf["cloudflare_token"])
    core.save(conf)

    print("\nDomains (empty line to finish)")
    while True:
        name = ask("Domain, e.g. example.com").lower()
        if not name:
            break
        add_domain(conf, name)

    print("\nAWS accounts (empty line to finish)")
    while True:
        name = ask("Account name, e.g. acc1")
        if not name:
            break
        add_account(conf, name)
    print("\nsetup finished")


def cmd_add_account():
    conf = core.load()
    add_account(conf, ask("Account name"))


def cmd_remove_account():
    conf = core.load()
    name = ask("Account to remove")
    if name not in conf["accounts"]:
        print("not found")
        return
    if not yes(f"remove {name} and its saved subdomain mappings?"):
        return
    del conf["accounts"][name]
    for k in [k for k in conf["servers"] if k.startswith(name + "/")]:
        del conf["servers"][k]
    core.save(conf)


def cmd_add_domain():
    conf = core.load()
    add_domain(conf, ask("Domain").lower())


def cmd_remove_domain():
    conf = core.load()
    name = ask("Domain to remove").lower()
    if name not in conf["domains"]:
        print("not found")
        return
    used = [k for k, h in conf["servers"].items() if core.domain_of(conf, h) == name]
    if not yes(f"remove {name} and {len(used)} server mapping(s)?"):
        return
    for k in used:
        del conf["servers"][k]
    del conf["domains"][name]
    core.save(conf)


def cmd_list():
    conf = core.load()
    print("accounts:", ", ".join(conf["accounts"]) or "-")
    print("domains:", ", ".join(conf["domains"]) or "-")
    print("managed servers:")
    for k, host in sorted(conf["servers"].items()):
        print(f"  {k} -> {host}")


COMMANDS = {
    "setup": cmd_setup,
    "add-account": cmd_add_account,
    "remove-account": cmd_remove_account,
    "add-domain": cmd_add_domain,
    "remove-domain": cmd_remove_domain,
    "list": cmd_list,
}


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd not in COMMANDS:
        print("usage: lsbot [" + " | ".join(COMMANDS) + " | update | logs | restart | status]")
        return
    COMMANDS[cmd]()


if __name__ == "__main__":
    main()
