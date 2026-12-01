# ЛР3. Моніторинг мережевої інфраструктури: Zabbix + SNMP + Grafana

Зовнішня система моніторингу для проєкту ЛР1 (`lab1`: proxy => app => db, мережа `lab1-net`).

## Склад

| Сервіс        | Образ                                                       | Мережа / порт                 | Призначення                              |
| ------------- | ----------------------------------------------------------- | ----------------------------- | ---------------------------------------- |
| zabbix-db     | postgres:17.12-alpine                                       | lab3-mon 172.29.0.5           | БД Zabbix, на хост не публікується       |
| zabbix-server | zabbix/zabbix-server-pgsql:alpine-7.0.32                    | lab3-mon 172.29.0.10          | опитування, тригери, веб-сценарії        |
| zabbix-web    | zabbix/zabbix-web-nginx-pgsql:alpine-7.0.32                 | 127.0.0.1:8081 => 8080        | веб-інтерфейс і API                      |
| zabbix-agent  | zabbix/zabbix-agent2:alpine-7.0.32                          | host, слухає 172.29.0.1:10050 | метрики хоста, плагін Docker             |
| docker-ro     | haproxy:3.4.9-alpine                                        | без мережі (unix-сокети)      | read-only доступ до Docker Engine API    |
| net-device    | lab3-net-device:1.0 (alpine 3.24.4 + net-snmp)              | lab3-mon 172.29.0.20, 161/udp | імітація мережевого пристрою             |
| grafana       | grafana/grafana:13.0.12 + alexanderzobnin-zabbix-app 6.10.2 | 127.0.0.1:3000                | дашборд                                  |
| zabbix-init   | python:3.13.18-alpine                                       | lab3-mon 172.29.0.40          | одноразове налаштування Zabbix через API |

## Запуск

```bash
cp .env.example .env          # задати паролі, community і DOCKER_GID
getent group docker | cut -d: -f3   # -> DOCKER_GID
docker compose up -d --build
docker compose logs -f zabbix-init  # дочекатися "налаштування завершено"
./scripts/checks.sh                 # контрольний перелік перевірок
```

- Zabbix: http://localhost:8081 (Admin / пароль з `.env`)
- Grafana: http://localhost:3000 (admin / пароль з `.env`), дашборд _LR3 => ЛР3 - стан інфраструктури ЛР1_

## Керування макросом (додаткове завдання)

```bash
docker compose run --rm zabbix-init python /app/provision.py set-macro lab1-app '{$LR3.APP.RPS.MAX}' 0.02
docker compose run --rm zabbix-init python /app/provision.py del-macro lab1-app '{$LR3.APP.RPS.MAX}'
docker compose run --rm zabbix-init python /app/provision.py export
```

## Структура

```
lab3/
├── docker-compose.yml
├── .env.example                 # змінні без секретів; .env - у .gitignore
├── agent/lab3-docker.conf       # Plugins.Docker.Endpoint -> read-only сокет
├── docker-ro/haproxy.cfg        # фільтр Docker API: лише GET до потрібних ендпоінтів
├── net-device/                  # Dockerfile, entrypoint.sh, snmpd.conf.tpl
├── provision/provision.py       # налаштування Zabbix через JSON-RPC API
├── provision/templates/lr3_app_by_http.yaml   # власний шаблон
├── grafana/provisioning/        # datasource, app-плагін, провайдер дашбордів
├── grafana/dashboards/lr3-overview.json
├── exports/                     # експорт шаблону та вузлів Zabbix (YAML)
└── scripts/checks.sh
```

Скидання стенда з нуля: `docker compose down -v && docker compose up -d --build`.
