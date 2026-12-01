FROM alpine:3.24.4

RUN apk add --no-cache net-snmp net-snmp-tools

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 0755 /usr/local/bin/entrypoint.sh

EXPOSE 161/udp
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["snmpd", "-f", "-Lo", "-C", "-c", "/run/snmpd.conf"]
