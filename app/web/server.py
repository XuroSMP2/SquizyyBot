"""Web-Panel: ein Passwort, Sitzungen im Speicher, CSRF-Schutz auf jedem Formular."""

import asyncio
import hmac
import secrets
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import discord
from aiohttp import web
from jinja2 import Environment, FileSystemLoader

from .. import db, settings, util
from ..cogs import birthdays, giveaways, minecraft, setup as setup_cog, tickets
from ..cogs.general import rules_embed

HERE = Path(__file__).parent
jinja = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=True)
jinja.filters["zeit"] = lambda ts: datetime.fromtimestamp(ts, birthdays.TZ).strftime("%d.%m.%Y %H:%M")

SESSION_HOURS = 12
PAGES = {"rollenverwaltung": "Rollen", "tickets_liste": "Ticket-Liste", "whitelist": "Whitelist",
         "geburtstage_liste": "Geburtstagsliste", "befehle": "Eigene Befehle", "senden": "Nachricht senden",
         "verlosungen": "Verlosungen"}

BOT = web.AppKey("bot", object)
PASSWORD = web.AppKey("password", str)
SESSIONS = web.AppKey("sessions", dict)
FAILS = web.AppKey("fails", dict)


def client_ip(request: web.Request) -> str:
    return request.headers.get("X-Real-IP") or request.remote or "?"


def redirect(path: str, message: str = "") -> web.HTTPSeeOther:
    response = web.HTTPSeeOther(path)
    if message:
        response.set_cookie("flash", message.encode().hex(), max_age=30, httponly=True, samesite="Strict")
    return response


def render(request: web.Request, template: str, **ctx) -> web.Response:
    try:
        flash = bytes.fromhex(request.cookies.get("flash", "")).decode()
    except ValueError:
        flash = ""
    bot = request.app[BOT]
    html = jinja.get_template(template).render(
        sections={k: v[0] for k, v in settings.SECTIONS.items()}, pages=PAGES, flash=flash,
        csrf=request.get("session", {}).get("csrf", ""), path=request.path,
        logged_in="session" in request, guild=bot.guild, **ctx)
    response = web.Response(text=html, content_type="text/html")
    if flash:
        response.del_cookie("flash")
    return response


@web.middleware
async def security(request: web.Request, handler):
    public = request.path in ("/login", "/health") or request.path.startswith("/static/")
    session = request.app[SESSIONS].get(request.cookies.get("session", ""))
    if session and session["expires"] > time.time():
        request["session"] = session
    elif not public:
        raise web.HTTPSeeOther("/login")
    if request.method == "POST" and request.path != "/login":
        token = str((await request.post()).get("csrf", ""))
        if not hmac.compare_digest(token.encode(), request["session"]["csrf"].encode()):
            raise web.HTTPForbidden(text="Ungültiges Formular. Seite neu laden.")
    response = await handler(request)
    response.headers.update({
        "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": "default-src 'self'; form-action 'self'; frame-ancestors 'none'",
        "Cache-Control": "no-store",
    })
    return response


async def health(request):
    return web.json_response({"ok": True, "discord": request.app[BOT].guild is not None})


async def login(request: web.Request):
    if request.method == "GET":
        return render(request, "login.html")
    ip, now = client_ip(request), time.time()
    fails = request.app[FAILS]
    fails[ip] = [t for t in fails[ip] if now - t < 900]
    if len(fails[ip]) >= 8:
        return redirect("/login", "Zu viele Versuche. Warte 15 Minuten.")
    password = str((await request.post()).get("password", ""))
    if not hmac.compare_digest(password.encode(), request.app[PASSWORD].encode()):
        fails[ip].append(now)
        await asyncio.sleep(1)
        return redirect("/login", "Falsches Passwort.")
    sessions = request.app[SESSIONS]
    for key in [k for k, s in sessions.items() if s["expires"] < now]:
        del sessions[key]
    sid = secrets.token_urlsafe(32)
    sessions[sid] = {"csrf": secrets.token_urlsafe(32), "expires": now + SESSION_HOURS * 3600}
    response = redirect("/")
    https = request.headers.get("X-Forwarded-Proto", request.scheme) == "https"
    response.set_cookie("session", sid, httponly=True, samesite="Strict", secure=https,
                        max_age=SESSION_HOURS * 3600)
    return response


async def logout(request):
    request.app[SESSIONS].pop(request.cookies.get("session", ""), None)
    response = redirect("/login")
    response.del_cookie("session")
    return response


def need_guild(request) -> discord.Guild:
    guild = request.app[BOT].guild
    if guild is None:
        raise redirect("/", "Der Bot ist noch nicht mit Discord verbunden.")
    return guild


def member_name(guild, user_id: int) -> str:
    member = guild.get_member(user_id) if guild else None
    return member.display_name if member else str(user_id)


async def dashboard(request):
    count = lambda sql: db.one(sql)[0]
    cards = {
        "Offene Tickets": count("SELECT COUNT(*) FROM tickets WHERE open=1"),
        "Whitelist-Anträge": count("SELECT COUNT(*) FROM whitelist WHERE status='offen'"),
        "Geburtstage": count("SELECT COUNT(*) FROM birthdays"),
        "Laufende Verlosungen": count("SELECT COUNT(*) FROM giveaways WHERE done=0"),
    }
    if guild := request.app[BOT].guild:
        cards = {"Mitglieder": guild.member_count, **cards}
    return render(request, "dashboard.html", cards=cards)


def options(guild, kind: str) -> list[tuple[int, str]]:
    if guild is None:
        return []
    if kind == "channel":
        return [(c.id, f"#{c.name}") for c in guild.text_channels]
    if kind == "voice":
        return [(c.id, f"🔊 {c.name}") for c in guild.voice_channels]
    if kind == "category":
        return [(c.id, c.name) for c in guild.categories]
    if kind in ("role", "roles"):
        return [(r.id, r.name) for r in reversed(guild.roles) if not r.is_default()]
    return []


async def section(request: web.Request):
    key = request.match_info["section"]
    if key not in settings.SECTIONS:
        raise web.HTTPNotFound()
    title, fields = settings.SECTIONS[key]
    if request.method == "POST":
        need_guild(request)  # ohne Verbindung wären die Auswahllisten leer
        form = await request.post()
        values = {}
        for name, label, kind, _ in fields:
            raw = str(form.get(name, ""))
            try:
                if kind == "bool":
                    values[name] = name in form
                elif kind == "roles":
                    values[name] = [int(v) for v in form.getall(name, [])]
                elif kind in ("int", "channel", "voice", "category", "role"):
                    values[name] = int(raw or 0)
                else:
                    values[name] = raw.replace("\r\n", "\n").strip()[:4000]
            except ValueError:
                return redirect(request.path, f"Ungültiger Wert bei „{label}“. Nichts gespeichert.")
        for name, value in values.items():
            settings.set(name, value)
        return redirect(request.path, "Gespeichert ✅")
    guild = request.app[BOT].guild
    rows = [{"name": n, "label": lb, "type": t, "value": settings.get(n), "options": options(guild, t)}
            for n, lb, t, _ in fields]
    actions = {"tickets": [("tickets", "Ticket-Panel posten")], "rollen": [("roles", "Rollen-Panel posten")],
               "minecraft": [("mc", "SMP-Info posten")], "allgemein": [("rules", "Regeln posten")],
               "geburtstage": [("birthdays", "Geburtstags-Panel posten")]}
    return render(request, "section.html", title=title, rows=rows, actions=actions.get(key, []))


async def action(request: web.Request):
    """Knöpfe, die etwas in Discord auslösen."""
    guild = need_guild(request)
    bot, name = request.app[BOT], request.match_info["name"]
    back = "/"
    try:
        if name == "setup":
            created = await setup_cog.run_setup(guild)
            await setup_cog.post_panels(bot)
            return redirect("/", f"Einrichtung fertig, {created} Kanäle/Kategorien neu.")
        if name == "tickets":
            back, ok = "/einstellungen/tickets", await bot.get_cog("Tickets").post_panel()
        elif name == "roles":
            back, ok = "/einstellungen/rollen", await bot.get_cog("Roles").post_panel()
        elif name == "mc":
            back, ok = "/einstellungen/minecraft", await bot.get_cog("Minecraft").post_info()
        elif name == "birthdays":
            back, ok = "/einstellungen/geburtstage", await birthdays.post_panel(guild)
        elif name == "rules":
            back, ok = "/einstellungen/allgemein", bool(
                await util.send(guild, "rules_channel", embed=rules_embed()))
        else:
            raise web.HTTPNotFound()
    except discord.HTTPException as error:
        return redirect(back, f"Discord hat abgelehnt: {error.text[:150]}")
    return redirect(back, "Gepostet ✅" if ok else "Kein Kanal eingestellt oder keine Schreibrechte.")


async def roles_page(request: web.Request):
    guild = need_guild(request)
    if request.method == "POST":
        form = await request.post()
        do = form.get("do")
        try:
            if do == "create":
                name = str(form.get("name", "")).strip()[:100]
                if not name:
                    return redirect(request.path, "Name fehlt.")
                color = discord.Color(int(str(form.get("color", "#99aab5")).lstrip("#"), 16))
                await guild.create_role(name=name, color=color, hoist="hoist" in form,
                                        permissions=discord.Permissions.none(), reason="Web-Panel")
                return redirect(request.path, f"Rolle „{name}“ erstellt.")
            role = guild.get_role(int(form.get("role") or 0))
            if role is None or not role.is_assignable():
                return redirect(request.path, "Diese Rolle kann ich nicht verwalten.")
            if do == "delete":
                if not util.safe_role(role):
                    return redirect(request.path, "Rollen mit Team-Rechten bitte direkt in Discord löschen.")
                await role.delete(reason="Web-Panel")
                return redirect(request.path, "Rolle gelöscht.")
            who = str(form.get("member", "")).strip()
            member = (guild.get_member(int(who)) if who.isdigit() else None) or guild.get_member_named(who)
            if member is None:
                return redirect(request.path, "Mitglied nicht gefunden (Benutzername oder ID).")
            if not util.safe_role(role):
                return redirect(request.path, "Rollen mit Team-Rechten bitte direkt in Discord vergeben.")
            if do == "remove":
                await member.remove_roles(role, reason="Web-Panel")
                return redirect(request.path, f"„{role.name}“ von {member.display_name} entfernt.")
            await member.add_roles(role, reason="Web-Panel")
            return redirect(request.path, f"„{role.name}“ an {member.display_name} vergeben.")
        except ValueError:
            return redirect(request.path, "Ungültige Eingabe.")
        except discord.HTTPException as error:
            return redirect(request.path, f"Discord hat abgelehnt: {error.text[:150]}")
    roles = [{"id": r.id, "name": r.name, "color": f"#{r.color.value:06x}", "members": len(r.members),
              "safe": util.safe_role(r)} for r in reversed(guild.roles) if not r.is_default()]
    return render(request, "rollenverwaltung.html", roles=roles)


async def tickets_page(request: web.Request):
    guild = need_guild(request)
    if request.method == "POST":
        ticket_id = int((await request.post()).get("id", 0))
        ok = await tickets.close_ticket(guild, ticket_id, "Web-Panel")
        return redirect(request.path, "Ticket geschlossen." if ok else "Konnte nicht geschlossen werden.")
    rows = [dict(r, user=member_name(guild, r["user_id"]))
            for r in db.all("SELECT * FROM tickets ORDER BY open DESC, id DESC LIMIT 100")]
    return render(request, "tickets_liste.html", rows=rows)


async def whitelist_page(request: web.Request):
    guild = need_guild(request)
    if request.method == "POST":
        form = await request.post()
        result = await minecraft.decide(guild, int(form.get("id", 0)), form.get("do") == "accept")
        return redirect(request.path, result)
    rows = [dict(r, user=member_name(guild, r["user_id"]))
            for r in db.all("SELECT * FROM whitelist ORDER BY status='offen' DESC, id DESC LIMIT 100")]
    return render(request, "whitelist.html", rows=rows)


async def birthdays_page(request: web.Request):
    guild = need_guild(request)
    if request.method == "POST":
        form = await request.post()
        if form.get("do") == "delete":
            db.run("DELETE FROM birthdays WHERE user_id=?", int(form["user"]))
            return redirect(request.path, "Gelöscht.")
        who = str(form.get("member", "")).strip()
        member = (guild.get_member(int(who)) if who.isdigit() else None) or guild.get_member_named(who)
        if member is None:
            return redirect(request.path, "Mitglied nicht gefunden.")
        try:
            year = int(form["year"]) if form.get("year") else None
            error = birthdays.save(member.id, int(form["day"]), int(form["month"]), year)
        except (ValueError, KeyError):
            error = "Ungültige Eingabe."
        return redirect(request.path, error or "Gespeichert ✅")
    rows = [dict(r, user=member_name(guild, r["user_id"]))
            for r in db.all("SELECT * FROM birthdays ORDER BY month, day")]
    return render(request, "geburtstage_liste.html", rows=rows)


async def commands_page(request: web.Request):
    if request.method == "POST":
        form = await request.post()
        name = str(form.get("name", "")).strip().lstrip("!").lower()
        if form.get("do") == "delete":
            db.run("DELETE FROM commands WHERE name=?", name)
            return redirect(request.path, "Gelöscht.")
        response = str(form.get("response", "")).strip()[:2000]
        if not name or len(name) > 30 or len(name.split()) != 1 or not response:
            return redirect(request.path, "Name (ein Wort) und Antwort angeben.")
        db.run("INSERT OR REPLACE INTO commands VALUES (?,?)", name, response)
        return redirect(request.path, f"!{name} gespeichert ✅")
    return render(request, "befehle.html", rows=db.all("SELECT * FROM commands ORDER BY name"))


def text_channel(guild, form):
    value = str(form.get("channel", ""))
    ch = guild.get_channel(int(value)) if value.isdigit() else None
    return ch if isinstance(ch, discord.TextChannel) else None


async def send_page(request: web.Request):
    guild = need_guild(request)
    if request.method == "POST":
        form = await request.post()
        ch = text_channel(guild, form)
        title, text = str(form.get("title", "")).strip(), str(form.get("text", "")).strip()
        if not ch or not text:
            return redirect(request.path, "Kanal und Text angeben.")
        try:
            if title:
                await ch.send(embed=util.embed(title, text))
            else:
                await ch.send(text[:2000])
        except discord.HTTPException as error:
            return redirect(request.path, f"Discord hat abgelehnt: {error.text[:150]}")
        return redirect(request.path, "Gesendet ✅")
    return render(request, "senden.html", channels=options(guild, "channel"))


async def giveaways_page(request: web.Request):
    guild = need_guild(request)
    if request.method == "POST":
        form = await request.post()
        ch, prize = text_channel(guild, form), str(form.get("prize", "")).strip()[:200]
        try:
            minutes, winners = int(form["minutes"]), int(form["winners"])
        except (ValueError, KeyError):
            minutes = winners = 0
        if not ch or not prize or not 1 <= minutes <= 43200 or not 1 <= winners <= 20:
            return redirect(request.path, "Bitte alle Felder gültig ausfüllen.")
        try:
            await giveaways.start(ch, prize, minutes, winners)
        except discord.HTTPException as error:
            return redirect(request.path, f"Discord hat abgelehnt: {error.text[:150]}")
        return redirect(request.path, "Verlosung gestartet 🎉")
    rows = db.all("SELECT g.*, (SELECT COUNT(*) FROM entries WHERE giveaway_id=g.id) AS n "
                  "FROM giveaways g ORDER BY id DESC LIMIT 50")
    return render(request, "verlosungen.html", rows=rows, channels=options(guild, "channel"))


def create_app(bot, password: str) -> web.Application:
    app = web.Application(middlewares=[security], client_max_size=256 * 1024)
    app[BOT], app[PASSWORD], app[SESSIONS], app[FAILS] = bot, password, {}, defaultdict(list)
    app.router.add_static("/static", HERE / "static")
    app.router.add_get("/health", health)
    app.router.add_route("*", "/login", login)
    app.router.add_post("/logout", logout)
    app.router.add_get("/", dashboard)
    app.router.add_route("*", "/einstellungen/{section}", section)
    app.router.add_post("/aktion/{name}", action)
    handlers = [roles_page, tickets_page, whitelist_page, birthdays_page, commands_page, send_page,
                giveaways_page]
    for name, handler in zip(PAGES, handlers):
        app.router.add_route("*", f"/{name}", handler)
    return app


async def start_web(bot, password: str, port: int) -> web.AppRunner:
    runner = web.AppRunner(create_app(bot, password))
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    util.log.info("Web-Panel läuft auf Port %s", port)
    return runner
