import asyncio
import html
import logging
import os
from functools import wraps

from telegram import InlineKeyboardButton as Btn
from telegram import InlineKeyboardMarkup as Markup
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          MessageHandler, filters)

from core import (HERE, current_dns, domain_of, host_owner, load, load_servers,
                  rotate, save, skey, zone_id)

logging.basicConfig(filename=os.path.join(HERE, "rotations.log"),
                    level=logging.INFO, format="%(asctime)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


def admin_only(fn):
    @wraps(fn)
    async def wrapper(update, ctx):
        user = update.effective_user
        if not user or user.id not in load()["admin_ids"]:
            return
        return await fn(update, ctx)
    return wrapper


def ask_host(s):
    return f"ساب‌دامنه کامل {s['name']} ({s['region']}) را بفرست، مثلا s1.example.com"


def account_rows(conf):
    return [[Btn(a, callback_data=f"a:{a}")] for a in conf["accounts"]]


async def render(q, d):
    lines, rows = [], []
    for i, s in enumerate(d["servers"]):
        warn = " ⚠️" if s["host"] and s["dns"] != s["ip"] else ""
        lines.append(f"{i + 1}. {s['region']} | {s['name']} | {s['ip']} | "
                     f"{s['host'] or '-'} | {s['dns']}{warn}")
        mark = "✅" if i in d["sel"] else "⬜"
        rows.append([Btn(f"{mark} {s['region']} / {s['name']}", callback_data=f"t:{i}")])
    rows.append([Btn("انتخاب همه", callback_data="all"),
                 Btn("پاک کردن انتخاب", callback_data="none")])
    rows.append([Btn("🔄 تعویض آی‌پی انتخاب‌شده‌ها", callback_data="go")])
    rows.append([Btn("بازخوانی", callback_data="r"), Btn("اکانت‌ها", callback_data="back")])
    body = html.escape("\n".join(lines)) if lines else "سروری پیدا نشد"
    await q.edit_message_text(f"اکانت {d['acc']}\n<pre>{body}</pre>",
                              parse_mode="HTML", reply_markup=Markup(rows))


async def confirm(msg, d, conf):
    chosen = [d["servers"][i] for i in sorted(d["sel"])]
    hosts = [conf["servers"][skey(s)] for s in chosen]
    current = await asyncio.gather(*(asyncio.to_thread(current_dns, conf, h) for h in hosts))
    lines, warned = [], False
    for s, host, cur in zip(chosen, hosts, current):
        bad = cur not in (s["ip"], "-")
        warned = warned or bad
        lines.append(f"{s['region']} | {s['name']} | {s['ip']} | {host} | dns {cur}"
                     + (" ⚠️" if bad else ""))
    text = "این‌ها عوض می‌شوند:\n<pre>" + html.escape("\n".join(lines)) + "</pre>"
    if warned:
        text += "\n⚠️ یعنی رکورد فعلی به این سرور اشاره نمی‌کند. مطمئن شو ساب‌دامنه درست است."
    rows = [[Btn("✅ شروع", callback_data="yes"), Btn("❌ لغو", callback_data="no")]]
    await msg.reply_text(text, parse_mode="HTML", reply_markup=Markup(rows))


@admin_only
async def start(update, ctx):
    ctx.user_data.clear()
    await update.effective_message.reply_text(
        "کدام اکانت؟", reply_markup=Markup(account_rows(load())))


@admin_only
async def on_button(update, ctx):
    q, d, conf = update.callback_query, ctx.user_data, load()
    kind, _, arg = q.data.partition(":")

    if kind not in ("a", "back") and "servers" not in d:
        await q.answer("جلسه منقضی شد، دوباره /menu بزن", show_alert=True)
        return
    if kind == "go" and not d["sel"]:
        await q.answer("اول سرور انتخاب کن", show_alert=True)
        return
    await q.answer()

    if kind == "back":
        d.clear()
        await q.edit_message_text("کدام اکانت؟", reply_markup=Markup(account_rows(conf)))
    elif kind in ("a", "r"):
        if kind == "a":
            d["acc"] = arg
        await q.edit_message_text("در حال اسکن ریجن‌ها...")
        try:
            d["servers"] = await asyncio.to_thread(load_servers, conf, d["acc"])
        except Exception as e:
            await q.edit_message_text(f"خطا: {e}")
            return
        d["sel"] = set()
        await render(q, d)
    elif kind == "t":
        d["sel"] ^= {int(arg)}
        await render(q, d)
    elif kind == "all":
        d["sel"] = set(range(len(d["servers"])))
        await render(q, d)
    elif kind == "none":
        d["sel"] = set()
        await render(q, d)
    elif kind == "go":
        chosen = [d["servers"][i] for i in sorted(d["sel"])]
        missing = [s for s in chosen if skey(s) not in conf["servers"]]
        if missing:
            d["queue"] = missing
            await q.message.reply_text(ask_host(missing[0]))
        else:
            await confirm(q.message, d, conf)
    elif kind == "no":
        d.pop("queue", None)
        await q.edit_message_text("لغو شد. /menu")
    elif kind == "yes":
        chosen = [d["servers"][i] for i in sorted(d["sel"])]
        await q.edit_message_text("در حال تعویض...")
        for s in chosen:
            try:
                host = conf["servers"][skey(s)]
                ip = await asyncio.to_thread(rotate, conf, s, host)
                text = f"✅ {s['name']} ({s['region']})\n{host} -> {ip}"
            except Exception as e:
                text = f"❌ {s['name']} ({s['region']}): {e}"
            logging.info(text.replace("\n", " "))
            await q.message.reply_text(text)
        d["sel"] = set()
        await q.message.reply_text("تمام شد. /menu")


@admin_only
async def on_text(update, ctx):
    d = ctx.user_data
    queue = d.get("queue")
    if not queue:
        return
    conf = load()
    host = update.message.text.strip().lower()
    if not domain_of(conf, host):
        await update.message.reply_text(
            "ساب‌دامنه باید زیرمجموعه یکی از این دامنه‌ها باشد: " + ", ".join(conf["domains"]))
        return
    owner = host_owner(conf, host)
    if owner:
        await update.message.reply_text(f"این ساب‌دامنه برای سرور دیگری ثبت شده است: {owner}")
        return
    conf["servers"][skey(queue.pop(0))] = host
    save(conf)
    if queue:
        await update.message.reply_text(ask_host(queue[0]))
    else:
        d.pop("queue")
        await confirm(update.message, d, conf)


@admin_only
async def info(update, ctx):
    conf = load()
    lines = ["اکانت‌ها: " + (", ".join(conf["accounts"]) or "-"), "دامنه‌ها:"]
    for d in conf["domains"]:
        n = sum(1 for h in conf["servers"].values() if domain_of(conf, h) == d)
        lines.append(f"{d} ({n} ساب‌دامنه مدیریت‌شده)")
    await update.effective_message.reply_text("\n".join(lines))


@admin_only
async def add_domain(update, ctx):
    msg = update.effective_message
    if not ctx.args:
        await msg.reply_text("این‌طور بفرست: /adddomain example.com")
        return
    name = ctx.args[0].lower()
    conf = load()
    if name in conf["domains"]:
        await msg.reply_text("این دامنه از قبل هست.")
        return
    conf["domains"][name] = {}
    try:
        await asyncio.to_thread(zone_id, conf, name)
    except Exception as e:
        await msg.reply_text(f"دامنه در Cloudflare پیدا نشد یا توکن دسترسی ندارد: {e}")
        return
    save(conf)
    await msg.reply_text(f"دامنه {name} اضافه شد.")


@admin_only
async def del_domain(update, ctx):
    msg = update.effective_message
    if not ctx.args:
        await msg.reply_text("این‌طور بفرست: /deldomain example.com")
        return
    name = ctx.args[0].lower()
    conf = load()
    if name not in conf["domains"]:
        await msg.reply_text("چنین دامنه‌ای ثبت نشده.")
        return
    used = [k for k, h in conf["servers"].items() if domain_of(conf, h) == name]
    if used:
        await msg.reply_text(f"{len(used)} سرور به این دامنه وصل هستند. اول از config.json حذفشان کن.")
        return
    del conf["domains"][name]
    save(conf)
    await msg.reply_text(f"دامنه {name} حذف شد.")


@admin_only
async def pull_update(update, ctx):
    msg = update.effective_message
    await msg.reply_text("در حال دریافت آخرین نسخه...")
    proc = await asyncio.create_subprocess_exec(
        "sh", os.path.join(HERE, "update.sh"),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    out = (await proc.communicate())[0].decode(errors="replace").strip()
    tail = html.escape(out[-1500:])
    if proc.returncode != 0:
        await msg.reply_text(f"آپدیت ناموفق بود:\n<pre>{tail}</pre>", parse_mode="HTML")
    elif out.endswith("UP-TO-DATE"):
        await msg.reply_text("نسخه جدیدی نیست.")
    else:
        await msg.reply_text(f"آپدیت شد، در حال راه‌اندازی مجدد...\n<pre>{tail}</pre>",
                             parse_mode="HTML")
        ctx.application.stop_running()


def main():
    app = Application.builder().token(load()["telegram_token"]).build()
    app.add_handler(CommandHandler(["start", "menu"], start))
    app.add_handler(CommandHandler("info", info))
    app.add_handler(CommandHandler("adddomain", add_domain))
    app.add_handler(CommandHandler("deldomain", del_domain))
    app.add_handler(CommandHandler("update", pull_update))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.run_polling()


if __name__ == "__main__":
    main()
