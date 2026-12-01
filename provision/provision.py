#!/usr/bin/env python3
import datetime
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request
try:
    from zoneinfo import ZoneInfo
    _KYIV = ZoneInfo("Europe/Kyiv")
except Exception:
    _KYIV = datetime.timezone(datetime.timedelta(hours=2))

API_URL = os.environ.get("ZBX_API_URL", "http://zabbix-web:8080/api_jsonrpc.php")
ADMIN_USER = "Admin"
DEFAULT_ADMIN_PASSWORD = "zabbix"
ADMIN_PASSWORD = os.environ.get("ZBX_ADMIN_PASSWORD", "")
GRAFANA_USER = "grafana-ro"
GRAFANA_PASSWORD = os.environ.get("ZBX_GRAFANA_PASSWORD", "")
SNMP_COMMUNITY = os.environ.get("SNMP_COMMUNITY", "")
LR1_URL = os.environ.get("LR1_URL", "http://lab1-host:8080/")
LR1_CONTAINERS = os.environ.get("LR1_CONTAINERS", "proxy|app|db")
LR1_DB = os.environ.get("LR1_DB_CONTAINER", "db")
TZ = "Europe/Kyiv"
HERE = pathlib.Path(__file__).resolve().parent
EXPORT_DIR = pathlib.Path("/exports")

HG_LR1 = "LR1 project"
HG_NET = "LR3 network devices"
H_HOST, H_APP, H_NET = "lab1-host", "lab1-app", "net-device"
CUSTOM_TEMPLATE = "LR3 App by HTTP"
WEB_SCENARIO, WEB_STEP = "lr1-app", "home"

ITEM_AGENT, ITEM_DEPENDENT = 0, 18
VT_CHAR, VT_UNSIGNED, VT_TEXT = 1, 3, 4
PP_BOOL_TO_DEC, PP_JSONPATH = 6, 12
SEV_WARNING, SEV_AVERAGE, SEV_HIGH = 2, 3, 4
PERM_READ = 2
TASK_CHECK_NOW = 6


class ApiError(Exception):
    def __init__(self, method, error):
        self.method, self.error = method, error
        super().__init__(f"{method}: {error.get('message')} {error.get('data')}")


class Zabbix:
    def __init__(self, url):
        self.url, self.token, self.req_id = url, None, 0

    def call(self, method, params=None):
        self.req_id += 1
        body = json.dumps({"jsonrpc": "2.0", "method": method,
                           "params": {} if params is None else params,
                           "id": self.req_id}).encode()
        headers = {"Content-Type": "application/json-rpc"}
        if self.token and method not in ("apiinfo.version", "user.login"):
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.url, data=body, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.load(resp)
        if "error" in data:
            raise ApiError(method, data["error"])
        return data["result"]


def log(msg):
    print(f"[{datetime.datetime.now():%H:%M:%S}] {msg}", flush=True)


def connect(timeout=600):
    """Чекає, поки API та БД будуть готові, входить як Admin; при першому запуску змінює пароль."""
    if len(ADMIN_PASSWORD) < 8:
        sys.exit("ZBX_ADMIN_PASSWORD має містити щонайменше 8 символів")
    z = Zabbix(API_URL)
    deadline = time.monotonic() + timeout
    while True:
        try:
            log(f"Zabbix API {z.call('apiinfo.version')} доступний")
            z.token = z.call("user.login", {"username": ADMIN_USER, "password": ADMIN_PASSWORD})
            log("вхід як Admin (пароль уже змінено)")
            return z
        except ApiError as exc:
            if "Incorrect user name or password" not in str(exc):
                pass
            else:
                try:
                    z.token = z.call("user.login", {"username": ADMIN_USER,
                                                    "password": DEFAULT_ADMIN_PASSWORD})
                except ApiError:
                    sys.exit("не вдається увійти як Admin ні з паролем з .env, ні з типовим")
                z.call("user.update", {"userid": "1", "current_passwd": DEFAULT_ADMIN_PASSWORD,
                                       "passwd": ADMIN_PASSWORD})
                log("типовий пароль Admin змінено")
                z.token = None
                continue
        except (urllib.error.URLError, ConnectionError, TimeoutError, json.JSONDecodeError):
            pass
        if time.monotonic() > deadline:
            sys.exit("Zabbix API не став доступним вчасно")
        time.sleep(5)


def hostgroup(z, name):
    found = z.call("hostgroup.get", {"filter": {"name": [name]}, "output": ["groupid"]})
    if found:
        return found[0]["groupid"]
    log(f"створено групу вузлів {name}")
    return z.call("hostgroup.create", {"name": name})["groupids"][0]


def template_id(z, name):
    found = z.call("template.get", {"filter": {"host": [name]}, "output": ["templateid"]})
    if not found:
        raise SystemExit(f"шаблон '{name}' не знайдено")
    return found[0]["templateid"]


def host_get(z, host):
    found = z.call("host.get", {"filter": {"host": [host]}, "output": ["hostid", "host"],
                                "selectParentTemplates": ["templateid"],
                                "selectMacros": ["hostmacroid", "macro", "type"],
                                "selectInterfaces": ["interfaceid", "type"]})
    return found[0] if found else None


def merge_macros(existing, wanted):
    """Макроси, яких немає у wanted (напр. ручні перевизначення), зберігаються."""
    out, by_name = [], {m["macro"]: m for m in existing}
    for macro, (value, mtype) in wanted.items():
        if macro in by_name:
            out.append({"hostmacroid": by_name.pop(macro)["hostmacroid"], "value": value, "type": mtype})
        else:
            out.append({"macro": macro, "value": value, "type": mtype})
    out += [{"hostmacroid": m["hostmacroid"]} for m in by_name.values()]
    return out


def upsert_host(z, host, name, groups, templates, macros=None, interfaces=None, tags=None):
    macros = macros or {}
    cur = host_get(z, host)
    params = {"name": name, "groups": [{"groupid": g} for g in groups], "tags": tags or []}
    if cur is None:
        params.update(host=host, interfaces=interfaces or [],
                      templates=[{"templateid": t} for t in templates],
                      macros=[{"macro": k, "value": v, "type": t} for k, (v, t) in macros.items()])
        hostid = z.call("host.create", params)["hostids"][0]
        log(f"створено вузол {host}")
    else:
        hostid = cur["hostid"]
        linked = {t["templateid"] for t in cur["parentTemplates"]}
        params.update(hostid=hostid,
                      templates=[{"templateid": t} for t in sorted(linked | set(templates))],
                      macros=merge_macros(cur["macros"], macros))
        z.call("host.update", params)
        log(f"оновлено вузол {host}")
    return hostid


def upsert_item(z, hostid, key, params):
    found = z.call("item.get", {"hostids": hostid, "filter": {"key_": key}, "output": ["itemid"]})
    if found:
        z.call("item.update", {"itemid": found[0]["itemid"], **params})
        return found[0]["itemid"]
    return z.call("item.create", {"hostid": hostid, "key_": key, **params})["itemids"][0]


def upsert_trigger(z, hostid, description, params):
    found = z.call("trigger.get", {"hostids": hostid, "filter": {"description": description},
                                   "output": ["triggerid"]})
    if found:
        z.call("trigger.update", {"triggerid": found[0]["triggerid"], **params})
    else:
        z.call("trigger.create", {"description": description, **params})
    log(f"тригер: {description}")


def pp(ptype, param=""):
    return {"type": ptype, "params": param, "error_handler": 0, "error_handler_params": ""}


def import_custom_template(z):
    source = (HERE / "templates" / "lr3_app_by_http.yaml").read_text(encoding="utf-8")
    rules = {
        "template_groups": {"createMissing": True, "updateExisting": True},
        "templates": {"createMissing": True, "updateExisting": True},
        "items": {"createMissing": True, "updateExisting": True, "deleteMissing": True},
        "triggers": {"createMissing": True, "updateExisting": True, "deleteMissing": True},
    }
    z.call("configuration.import", {"format": "yaml", "rules": rules, "source": source})
    log(f"імпортовано шаблон {CUSTOM_TEMPLATE}")


def setup_hosts(z):
    g_lr1, g_net = hostgroup(z, HG_LR1), hostgroup(z, HG_NET)

    lab1_host = upsert_host(
        z, H_HOST, "lab1-host (Arch Linux, ЛР1)", [g_lr1],
        [template_id(z, "Linux by Zabbix agent"), template_id(z, "Docker by Zabbix agent 2")],
        macros={
            "{$VFS.FS.FSNAME.MATCHES}": ("^/hostfs(/home)?$", 0),
            "{$DOCKER.LLD.FILTER.CONTAINER.MATCHES}": (f"^/({LR1_CONTAINERS})$", 0),
        },
        interfaces=[{"type": 1, "main": 1, "useip": 0, "ip": "", "dns": "zabbix-agent", "port": "10050"}],
        tags=[{"tag": "project", "value": "lr1"}])

    net_device = upsert_host(
        z, H_NET, "net-device (snmpd)", [g_net], [template_id(z, "Linux by SNMP")],
        macros={"{$SNMP_COMMUNITY}": (SNMP_COMMUNITY, 1)},
        interfaces=[{"type": 2, "main": 1, "useip": 0, "ip": "", "dns": "net-device", "port": "161",
                     "details": {"version": 2, "bulk": 1, "community": "{$SNMP_COMMUNITY}"}}],
        tags=[{"tag": "project", "value": "lr3"}])

    lab1_app = upsert_host(
        z, H_APP, "lab1-app (proxy -> app -> db)", [g_lr1], [template_id(z, CUSTOM_TEMPLATE)],
        tags=[{"tag": "project", "value": "lr1"}])
    return g_lr1, g_net, lab1_host, net_device, lab1_app


def setup_db_items(z, hostid):
    """Власні елементи стану контейнера БД (поза LLD, яке бачить лише запущені контейнери)."""
    iface = z.call("hostinterface.get", {"hostids": hostid, "filter": {"type": 1},
                                         "output": ["interfaceid"]})[0]["interfaceid"]
    master = upsert_item(z, hostid, f"docker.container_info[{LR1_DB},full]", {
        "name": "LR1 db container: get info", "type": ITEM_AGENT, "interfaceid": iface,
        "value_type": VT_TEXT, "delay": "30s", "history": "1h", "trends": "0",
        "tags": [{"tag": "component", "value": "lr1-db"}]})
    upsert_item(z, hostid, "lr1.db.running", {
        "name": "LR1 db container: running", "type": ITEM_DEPENDENT, "master_itemid": master,
        "value_type": VT_UNSIGNED, "delay": "0",
        "preprocessing": [pp(PP_JSONPATH, "$.State.Running"), pp(PP_BOOL_TO_DEC)],
        "tags": [{"tag": "component", "value": "lr1-db"}]})
    upsert_item(z, hostid, "lr1.db.status", {
        "name": "LR1 db container: status", "type": ITEM_DEPENDENT, "master_itemid": master,
        "value_type": VT_CHAR, "delay": "0", "trends": "0",
        "preprocessing": [pp(PP_JSONPATH, "$.State.Status")],
        "tags": [{"tag": "component", "value": "lr1-db"}]})
    log("елементи стану контейнера БД")


def setup_web_scenario(z, hostid):
    params = {
        "delay": "30s", "retries": 1, "agent": "Zabbix",
        "steps": [{"name": WEB_STEP, "no": 1, "url": LR1_URL, "status_codes": "200",
                   "required": '"hits"', "timeout": "5s", "follow_redirects": 1}],
        "tags": [{"tag": "service", "value": "lr1-app"}],
    }
    found = z.call("httptest.get", {"hostids": hostid, "filter": {"name": WEB_SCENARIO},
                                    "output": ["httptestid"], "selectSteps": ["httpstepid", "name"]})
    if found:
        step_ids = {s["name"]: s["httpstepid"] for s in found[0]["steps"]}
        for step in params["steps"]:
            if step["name"] in step_ids:
                step["httpstepid"] = step_ids[step["name"]]
        z.call("httptest.update", {"httptestid": found[0]["httptestid"], **params})
    else:
        z.call("httptest.create", {"name": WEB_SCENARIO, "hostid": hostid, **params})
    log(f"веб-сценарій {WEB_SCENARIO} -> {LR1_URL}")


def setup_triggers(z, lab1_host, net_device, lab1_app):
    upsert_trigger(z, lab1_app, "LR1 app is unavailable via proxy (HTTP {ITEM.LASTVALUE1})", {
        "expression": f"last(/{H_APP}/web.test.rspcode[{WEB_SCENARIO},{WEB_STEP}])<>200"
                      f" or last(/{H_APP}/web.test.fail[{WEB_SCENARIO}])<>0",
        "priority": SEV_HIGH,
        "comments": "Код відповіді кроку не 200 або крок веб-сценарію завершився помилкою.",
        "tags": [{"tag": "service", "value": "lr1-app"}, {"tag": "scope", "value": "availability"}]})
    upsert_trigger(z, lab1_host, f"LR1 db container '{LR1_DB}' is stopped or missing", {
        "expression": f"last(/{H_HOST}/lr1.db.running)=0 or nodata(/{H_HOST}/lr1.db.running,2m)=1",
        "priority": SEV_AVERAGE,
        "comments": "State.Running=false або 2 хв немає даних (контейнер видалено).",
        "tags": [{"tag": "service", "value": "lr1-app"}, {"tag": "component", "value": "lr1-db"}]})
    upsert_trigger(z, net_device, "net-device: no SNMP data for 2m", {
        "expression": f"nodata(/{H_NET}/system.net.uptime[sysUpTime.0],2m)=1",
        "priority": SEV_AVERAGE,
        "comments": "sysUpTime опитується кожні 30 с; 2 хв без значень - пристрій недоступний.",
        "tags": [{"tag": "service", "value": "net-device"}, {"tag": "scope", "value": "availability"}]})


def setup_grafana_user(z, groups):
    found = z.call("usergroup.get", {"filter": {"name": "Grafana read-only"}, "output": ["usrgrpid"]})
    rights = [{"id": g, "permission": PERM_READ} for g in groups]
    if found:
        ugid = found[0]["usrgrpid"]
        z.call("usergroup.update", {"usrgrpid": ugid, "hostgroup_rights": rights})
    else:
        ugid = z.call("usergroup.create", {"name": "Grafana read-only",
                                           "hostgroup_rights": rights})["usrgrpids"][0]
    user = z.call("user.get", {"filter": {"username": GRAFANA_USER}, "output": ["userid"]})
    params = {"roleid": "1", "usrgrps": [{"usrgrpid": ugid}]}
    if user:
        z.call("user.update", {"userid": user[0]["userid"], **params})
    else:
        if len(GRAFANA_PASSWORD) < 8:
            sys.exit("ZBX_GRAFANA_PASSWORD має містити щонайменше 8 символів")
        z.call("user.create", {"username": GRAFANA_USER, "name": "Grafana", "surname": "read-only",
                               "passwd": GRAFANA_PASSWORD, **params})
    log(f"користувач {GRAFANA_USER}: тип User, права Read на групи {groups}")


def setup_service_sla(z):
    service = {"algorithm": 1, "sortorder": 0,
               "problem_tags": [{"tag": "service", "operator": 0, "value": "lr1-app"}],
               "tags": [{"tag": "sla", "value": "lr1-app"}],
               "description": "Застосунок ЛР1 (proxy -> app -> db). Статус - з проблем із тегом service=lr1-app."}
    found = z.call("service.get", {"filter": {"name": "LR1 application"}, "output": ["serviceid"]})
    if found:
        z.call("service.update", {"serviceid": found[0]["serviceid"], **service})
    else:
        z.call("service.create", {"name": "LR1 application", **service})
    midnight = datetime.datetime.now(_KYIV).replace(hour=0, minute=0, second=0, microsecond=0)
    sla = {"period": 0, "slo": "99.5", "timezone": TZ, "status": 1,
           "service_tags": [{"tag": "sla", "operator": 0, "value": "lr1-app"}],
           "description": "Добова доступність застосунку ЛР1, SLO 99.5 %."}
    found = z.call("sla.get", {"filter": {"name": "LR1 app availability"}, "output": ["slaid"]})
    if found:
        z.call("sla.update", {"slaid": found[0]["slaid"], **sla})
    else:
        z.call("sla.create", {"name": "LR1 app availability",
                              "effective_date": int(midnight.timestamp()), **sla})
    log("сервіс LR1 application і SLA (добовий період, SLO 99.5 %)")


def check_now(z, hostids):
    """Примусово запускає правила виявлення, щоб не чекати 15 хв / 1 год."""
    rules = z.call("discoveryrule.get", {"hostids": hostids, "output": ["itemid", "type", "name"]})
    tasks = [{"type": TASK_CHECK_NOW, "request": {"itemid": r["itemid"]}}
             for r in rules if r["type"] not in ("18",)]
    if tasks:
        z.call("task.create", tasks)
    log(f"check now для {len(tasks)} правил виявлення")


def export(z):
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    tpl = z.call("configuration.export", {"format": "yaml",
                                          "options": {"templates": [template_id(z, CUSTOM_TEMPLATE)]}})
    hosts = [host_get(z, h)["hostid"] for h in (H_HOST, H_APP, H_NET)]
    hst = z.call("configuration.export", {"format": "yaml", "options": {"hosts": hosts}})
    for name, data in (("template_lr3_app_by_http.yaml", tpl), ("hosts_lr3.yaml", hst)):
        path = EXPORT_DIR / name
        path.write_text(data, encoding="utf-8")
        path.chmod(0o644)
        log(f"експорт -> exports/{name}")


def apply(z):
    import_custom_template(z)
    g_lr1, g_net, lab1_host, net_device, lab1_app = setup_hosts(z)
    setup_db_items(z, lab1_host)
    setup_web_scenario(z, lab1_app)
    setup_triggers(z, lab1_host, net_device, lab1_app)
    setup_grafana_user(z, [g_lr1, g_net])
    setup_service_sla(z)
    log("очікування синхронізації кешу конфігурації сервера (15 с)")
    time.sleep(15)
    check_now(z, [lab1_host, net_device])
    export(z)
    log("налаштування завершено")


def set_macro(z, host, macro, value=None):
    cur = host_get(z, host)
    if cur is None:
        sys.exit(f"вузол {host} не знайдено")
    existing = [m for m in cur["macros"] if m["macro"] == macro]
    if value is None:
        if existing:
            z.call("usermacro.delete", [existing[0]["hostmacroid"]])
        log(f"{host}: макрос {macro} видалено (діє значення з шаблону)")
    elif existing:
        z.call("usermacro.update", {"hostmacroid": existing[0]["hostmacroid"], "value": value})
        log(f"{host}: {macro} = {value}")
    else:
        z.call("usermacro.create", {"hostid": cur["hostid"], "macro": macro, "value": value})
        log(f"{host}: {macro} = {value}")


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "apply"
    z = connect()
    if cmd == "apply":
        apply(z)
    elif cmd == "set-macro" and len(argv) == 5:
        set_macro(z, argv[2], argv[3], argv[4])
    elif cmd == "del-macro" and len(argv) == 4:
        set_macro(z, argv[2], argv[3])
    elif cmd == "export":
        export(z)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
