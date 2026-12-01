#!/usr/bin/env bash
set -u
set -a; . ./.env; set +a
C="$SNMP_COMMUNITY"
run() { printf '\n\033[1m$ %s\033[0m\n' "$*"; eval "$@"; }

run docker compose ps
run "docker compose logs zabbix-server | tail -20"
run "curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8081/"
run docker exec zabbix-server zabbix_get -s zabbix-agent -k agent.ping
run "docker exec zabbix-server zabbix_get -s zabbix-agent -k 'system.cpu.load[all,avg1]'"
run "docker exec zabbix-server zabbix_get -s zabbix-agent -k docker.containers.discovery | head -c 600; echo"
SNMP="docker run --rm --network lab3-mon lab3-net-device:1.0"
run "$SNMP snmpwalk -v2c -c $C net-device 1.3.6.1.2.1.1"
run "$SNMP snmpget -v2c -c $C net-device 1.3.6.1.2.1.1.5.0 1.3.6.1.2.1.1.3.0"
run "$SNMP snmpwalk -v2c -c $C net-device 1.3.6.1.2.1.2.2.1.2"
run "curl -s http://localhost:8080/; echo"
run "curl -s -u admin:\"\$GF_ADMIN_PASSWORD\" http://localhost:3000/api/health; echo"
