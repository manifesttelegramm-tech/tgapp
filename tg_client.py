"""Свой клиент для Telegram с веб-интерфейсом (настоящий API Telegram).
Нужен только Python и telethon.

Android (Termux):  pkg install python  →  pip install telethon  →  python tg_client.py  →  http://localhost:8080
api_id и api_hash: https://my.telegram.org → API development tools
Файл session.session даёт доступ к аккаунту — никому его не передавайте.
"""
import asyncio, json, os
from telethon import TelegramClient, events
from telethon.errors import SessionPasswordNeededError, PhoneNumberUnoccupiedError

DIR = os.environ.get("TG_HOME", ".")
streams, auth = set(), {}


def CFG():
    return os.path.join(DIR, "api.json")


def nm(e):
    if e is None:
        return ""
    return getattr(e, "title", None) or " ".join(
        x for x in (getattr(e, "first_name", None), getattr(e, "last_name", None)) if x) or "?"


def hm(d):
    return d.astimezone().strftime("%H:%M")


def push(data):
    for q in streams:
        q.put_nowait(data)


async def main():
    client = None

    async def start(aid, ah):
        nonlocal client
        client = TelegramClient(os.path.join(DIR, "session"), int(aid), ah)
        await client.connect()
        client.add_event_handler(on_msg, events.NewMessage)
        client.add_event_handler(on_user, events.UserUpdate)

    async def on_msg(ev):
        m = ev.message
        push({"type": "new", "chat": ev.chat_id, "out": m.out, "who": nm(await ev.get_sender()),
              "text": m.raw_text or "[медиа]", "date": hm(m.date)})

    async def on_user(ev):
        push({"type": "user", "id": ev.user_id, "online": bool(ev.online), "typing": bool(ev.typing)})

    async def handle(m):
        t = m["type"]
        if t == "api":
            await start(m["id"], m["hash"])
            json.dump({"id": m["id"], "hash": m["hash"]}, open(CFG(), "w"))
            return {"type": "need_phone"}
        if t == "state":
            if client is None and os.path.exists(CFG()):
                c = json.load(open(CFG()))
                await start(c["id"], c["hash"])
            if client is None:
                return {"type": "need_api"}
            return {"type": "ok" if await client.is_user_authorized() else "need_phone"}
        if t == "phone":
            auth["phone"] = m["phone"].strip()
            auth["hash"] = (await client.send_code_request(auth["phone"])).phone_code_hash
            return {"type": "need_code"}
        if t in ("code", "password"):
            try:
                if t == "code":
                    await client.sign_in(auth["phone"], m["code"].strip(), phone_code_hash=auth["hash"])
                else:
                    await client.sign_in(password=m["password"])
                return {"type": "ok"}
            except SessionPasswordNeededError:
                return {"type": "need_password"}
            except PhoneNumberUnoccupiedError:
                return {"type": "error", "text": "Этот номер не зарегистрирован в Telegram. "
                        "Сначала создайте аккаунт в официальном приложении."}
        if t == "dialogs":
            items = []
            async for d in client.iter_dialogs(limit=60):
                last = (d.message.message or "[медиа]") if d.message else ""
                items.append({"id": d.id, "name": d.name, "unread": d.unread_count, "last": last[:60]})
            return {"type": "dialogs", "items": items}
        if t == "open":
            items = []
            async for x in client.iter_messages(m["id"], limit=60):
                items.append({"out": x.out, "who": nm(x.sender), "text": x.message or "[медиа]", "date": hm(x.date)})
            await client.send_read_acknowledge(m["id"])
            return {"type": "history", "id": m["id"], "items": items[::-1]}
        if t == "read":
            await client.send_read_acknowledge(m["id"])
        elif t == "send":
            await client.send_message(m["id"], m["text"])
        return {"type": "none"}

    async def reply(w, ctype, body):
        w.write(("HTTP/1.1 200 OK\r\nContent-Type: %s\r\nContent-Length: %d\r\nConnection: close\r\n\r\n"
                 % (ctype, len(body))).encode() + body)
        await w.drain()

    async def serve(r, w):
        q = None
        try:
            head = (await r.readuntil(b"\r\n\r\n")).decode().split("\r\n")
            path = head[0].split()[1]
            h = {l.split(":", 1)[0].lower(): l.split(":", 1)[1].strip() for l in head[1:] if ":" in l}
            body = await r.readexactly(int(h.get("content-length", 0)))
            if h.get("host", "").split(":")[0] not in ("localhost", "127.0.0.1"):
                return
            if path == "/":
                await reply(w, "text/html; charset=utf-8", PAGE.encode())
            elif path == "/api" and h.get("x-client") == "1":
                try:
                    out = await handle(json.loads(body))
                except Exception as e:
                    out = {"type": "error", "text": str(e)}
                await reply(w, "application/json", json.dumps(out).encode())
            elif path == "/events":
                w.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-cache\r\n\r\n")
                q = asyncio.Queue()
                streams.add(q)
                while True:
                    try:
                        data = "data: " + json.dumps(await asyncio.wait_for(q.get(), 20)) + "\n\n"
                    except asyncio.TimeoutError:
                        data = ": ping\n\n"
                    w.write(data.encode())
                    await w.drain()
        except Exception:
            pass
        finally:
            if q:
                streams.discard(q)
            w.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 8080)
    print("Откройте в браузере http://localhost:8080")
    await asyncio.Future()


PAGE = r"""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Клиент для Telegram</title>
<style>
:root{--bg:#eceef3;--panel:#fff;--ink:#1b1d24;--mute:#767b89;--line:#e1e4ea;--acc:#5b45e0;--in:#f1f2f6}
@media(prefers-color-scheme:dark){:root{--bg:#14151a;--panel:#1d1f27;--ink:#eceef4;--mute:#8d93a3;--line:#2c2f3a;--acc:#6f5bf0;--in:#2a2d39}}
*{box-sizing:border-box}[hidden]{display:none!important}html,body{height:100%;margin:0}
body{font:15px/1.4 system-ui,"Segoe UI",sans-serif;background:var(--bg);color:var(--ink)}
:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
button,input{font:inherit;color:inherit}
input{width:100%;padding:11px 12px;border:1px solid var(--line);border-radius:10px;background:var(--panel)}
button{border:0;border-radius:10px;padding:11px 16px;background:var(--acc);color:#fff;cursor:pointer}
#login{max-width:340px;margin:12vh auto;padding:28px;background:var(--panel);border-radius:14px}
#login h1{font-size:20px;margin:0 0 6px}#login p{color:var(--mute);margin:0 0 16px}#login button{width:100%;margin-top:12px}
#app{display:grid;grid-template-columns:320px 1fr;height:100%}
.side{background:var(--panel);border-right:1px solid var(--line);overflow:auto}
.row{padding:12px 16px;border-bottom:1px solid var(--line);cursor:pointer;display:grid;grid-template-columns:1fr auto;gap:2px 8px}
.row:hover,.row.on{background:var(--in)}.row b{font-weight:600}
.row span{grid-column:1;color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.row i{grid-row:1/3;grid-column:2;align-self:center;font-style:normal;background:var(--acc);color:#fff;border-radius:99px;padding:1px 8px;font-size:13px}
.chat{display:flex;flex-direction:column;min-width:0;height:100%}
.top{padding:12px 16px;background:var(--panel);border-bottom:1px solid var(--line);display:flex;gap:12px;align-items:center}
.top div{display:flex;flex-direction:column}.top small{color:var(--mute)}#back{display:none;padding:6px 10px;background:var(--in);color:var(--ink)}
#msgs{flex:1;overflow:auto;padding:16px;display:flex;flex-direction:column;gap:6px}
.msg{max-width:75%;padding:8px 12px;border-radius:14px 14px 14px 4px;background:var(--panel);white-space:pre-wrap;overflow-wrap:anywhere}
.msg.out{align-self:flex-end;background:var(--acc);color:#fff;border-radius:14px 14px 4px 14px}
.msg small{display:block;color:var(--mute)}.msg.out small{color:#ddd8ff}.msg em{display:block;font-size:12px;text-align:right;font-style:normal;opacity:.7}
.bar{display:flex;gap:8px;padding:12px;background:var(--panel);border-top:1px solid var(--line)}
.empty{margin:auto;color:var(--mute)}
@media(max-width:700px){#app{grid-template-columns:1fr}.chat{display:none}#app.open .chat{display:flex}#app.open .side{display:none}#back{display:block}}
</style>
<div id="login"><h1>Вход в Telegram</h1><p id="hint"></p><input id="field" autocomplete="off"><button id="go"></button></div>
<div id="app" hidden>
 <div class="side" id="list"></div>
 <div class="chat"><div class="top"><button id="back">Назад</button><div><b id="title">Выберите чат</b><small id="status"></small></div></div>
  <div id="msgs"><div class="empty">Выберите чат слева</div></div>
  <div class="bar"><input id="text" placeholder="Сообщение" autocomplete="off"><button id="send">Отправить</button></div></div>
</div>
<script>
const $=id=>document.getElementById(id);
let step="phone",cur=null,curName="";
const send=async o=>{try{const r=await fetch("/api",{method:"POST",headers:{"X-Client":"1"},body:JSON.stringify(o)});const m=await r.json();H[m.type]&&H[m.type](m)}catch(e){alert("Нет связи с клиентом. Он запущен?")}};
const ask=(s,hint,ph,btn,type)=>{step=s;$("login").hidden=false;$("app").hidden=true;$("hint").textContent=hint;
 const f=$("field");f.value="";f.placeholder=ph;f.type=type||"text";$("go").textContent=btn;f.focus()};
const el=(tag,cls,txt)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(txt!==undefined)e.textContent=txt;return e};
const bubble=x=>{const b=el("div","msg"+(x.out?" out":""));if(!x.out&&x.who&&x.who!==curName)b.append(el("small","",x.who));
 b.append(document.createTextNode(x.text),el("em","",x.date));return b};
const down=()=>{$("msgs").scrollTop=1e9};
const H={
 need_api:()=>ask("apiid","Данные приложения с my.telegram.org. Сначала api_id","12345678","Дальше"),
 need_phone:()=>ask("phone","Введите номер телефона с кодом страны","+7 900 000 00 00","Получить код"),
 need_code:()=>ask("code","Код придёт в Telegram или по SMS","Код из сообщения","Войти"),
 need_password:()=>ask("password","Включён облачный пароль","Пароль","Войти","password"),
 ok:()=>{$("login").hidden=true;$("app").hidden=false;send({type:"dialogs"})},
 error:m=>alert(m.text),
 dialogs:m=>$("list").replaceChildren(...m.items.map(d=>{const r=el("div","row"+(d.id===cur?" on":""));
  r.append(el("b","",d.name),el("span","",d.last));if(d.unread)r.append(el("i","",d.unread));
  r.onclick=()=>{cur=d.id;curName=d.name;$("title").textContent=d.name;$("status").textContent="";$("app").classList.add("open");send({type:"open",id:d.id})};return r})),
 history:m=>{if(m.id!==cur)return;$("msgs").replaceChildren(...m.items.map(bubble));down();send({type:"dialogs"})},
 new:m=>{if(m.chat===cur){$("msgs").append(bubble(m));down();if(!m.out)send({type:"read",id:cur})}send({type:"dialogs"})},
 user:m=>{if(m.id===cur)$("status").textContent=m.typing?"печатает…":m.online?"в сети":""}
};
new EventSource("/events").onmessage=e=>{const m=JSON.parse(e.data);H[m.type]&&H[m.type](m)};
send({type:"state"});
let tmp="";
$("go").onclick=()=>{const v=$("field").value.trim();if(!v)return;
 if(step=="apiid"){tmp=v;return ask("apihash","Теперь api_hash","32 символа","Сохранить")}
 send(step=="apihash"?{type:"api",id:tmp,hash:v}:step=="phone"?{type:"phone",phone:v}:step=="code"?{type:"code",code:v}:{type:"password",password:v})};
$("field").onkeydown=e=>{if(e.key=="Enter")$("go").click()};
$("send").onclick=()=>{const t=$("text").value.trim();if(t&&cur!==null){send({type:"send",id:cur,text:t});$("text").value=""}};
$("text").onkeydown=e=>{if(e.key=="Enter")$("send").click()};
$("back").onclick=()=>$("app").classList.remove("open");
</script></html>"""

def run(home="."):
    global DIR
    DIR = home
    asyncio.run(main())


if __name__ == "__main__":
    run(os.environ.get("TG_HOME", "."))
